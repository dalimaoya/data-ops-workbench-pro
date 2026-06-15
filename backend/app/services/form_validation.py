"""P1 form-design field validation engine.

Pure, dependency-light evaluation of field rules for a single submission row,
plus default-value / last-fill reuse. Used by designer-mode forms
(form_field_def + form_field_validation); legacy schema-mode forms keep their
existing form_fill validation path untouched, so their behavior is unchanged.

Rule types (8.5: every field maps a physical column):
  required | unique | enum | range | format | cross_field

required/enum/range/format/cross_field are evaluated purely from the row.
`unique` needs a datastore lookup, so pass a `unique_checker(field_key, value)`
that returns True when the value already exists; without it, unique is skipped
(and reported as such), never silently passed.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Optional


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _to_number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _label(fields_by_key: dict[str, dict], key: Optional[str]) -> str:
    if key and key in fields_by_key:
        return fields_by_key[key].get("label") or key
    return key or "字段"


def apply_defaults(fields: list[dict], data: dict, last_data: Optional[dict] = None) -> dict:
    """Return a copy of `data` with empty fields filled from last-fill reuse or default_value.

    Reuse-last takes precedence over a static default when both are configured.
    """
    result = dict(data)
    for field in fields:
        key = field["field_key"]
        if not _is_empty(result.get(key)):
            continue
        if field.get("default_reuse_last") and last_data and not _is_empty(last_data.get(key)):
            result[key] = last_data[key]
        elif not _is_empty(field.get("default_value")):
            result[key] = field["default_value"]
    return result


_COMPARATORS: dict[str, Callable[[Any, Any], bool]] = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
}


def _eval_cross_field(cfg: dict, data: dict) -> Optional[str]:
    """Return an error string when a cross-field rule is violated, else None.

    Supported shapes:
      {"type": "compare", "left": "<key>", "op": ">=", "right": "<key>"}     # field-vs-field
      {"type": "compare", "left": "<key>", "op": ">=", "rightValue": 0}      # field-vs-literal
      {"type": "required_if", "field": "<key>", "equals": <v>, "then": "<key>"}
    """
    kind = cfg.get("type")
    if kind == "compare":
        op = cfg.get("op")
        comparator = _COMPARATORS.get(op)
        if comparator is None:
            return f"跨字段比较运算符非法: {op}"
        left = data.get(cfg.get("left"))
        if "right" in cfg:
            right = data.get(cfg.get("right"))
        else:
            right = cfg.get("rightValue")
        if _is_empty(left) or _is_empty(right):
            return None  # incomplete data is caught by required rules, not here
        ln, rn = _to_number(left), _to_number(right)
        a, b = (ln, rn) if ln is not None and rn is not None else (str(left), str(right))
        return None if comparator(a, b) else f"{cfg.get('left')} {op} {cfg.get('right', cfg.get('rightValue'))} 不成立"
    if kind == "required_if":
        trigger = data.get(cfg.get("field"))
        if str(trigger) == str(cfg.get("equals")):
            target = cfg.get("then")
            if _is_empty(data.get(target)):
                return f"当 {cfg.get('field')}={cfg.get('equals')} 时 {target} 必填"
        return None
    return f"未知跨字段规则类型: {kind}"


def validate_row(
    fields: list[dict],
    rules: list[dict],
    data: dict,
    *,
    unique_checker: Optional[Callable[[str, Any], bool]] = None,
) -> dict:
    """Validate one row against field defs + rules.

    Returns {"valid": bool, "errors": [...], "warnings": [...]} where each entry
    is {"field_key", "rule_type", "message", "severity"}. `valid` is True iff
    there are no error-severity entries (warnings never block).
    """
    fields_by_key = {f["field_key"]: f for f in fields}
    errors: list[dict] = []
    warnings: list[dict] = []

    def add(field_key: Optional[str], rule_type: str, message: str, severity: str) -> None:
        entry = {"field_key": field_key, "rule_type": rule_type, "message": message, "severity": severity}
        (warnings if severity == "warning" else errors).append(entry)

    # Field-level required flag (independent of an explicit required rule).
    for field in fields:
        key = field["field_key"]
        if field.get("is_required") and _is_empty(data.get(key)):
            add(key, "required", f"{_label(fields_by_key, key)}不能为空", "error")

    for rule in rules:
        rtype = rule.get("rule_type")
        key = rule.get("field_key")
        cfg = rule.get("config") or {}
        severity = rule.get("severity") or "error"
        custom = rule.get("error_message")
        value = data.get(key) if key else None

        if rtype == "required":
            if _is_empty(value):
                add(key, rtype, custom or f"{_label(fields_by_key, key)}不能为空", severity)
        elif rtype == "enum":
            allowed = cfg.get("values") or fields_by_key.get(key, {}).get("enum_values") or []
            if not _is_empty(value) and value not in allowed:
                add(key, rtype, custom or f"{_label(fields_by_key, key)}取值不在允许范围", severity)
        elif rtype == "range":
            if not _is_empty(value):
                num = _to_number(value)
                if num is None:
                    add(key, rtype, custom or f"{_label(fields_by_key, key)}必须是数字", severity)
                else:
                    lo, hi = cfg.get("min"), cfg.get("max")
                    if (lo is not None and num < lo) or (hi is not None and num > hi):
                        add(key, rtype, custom or f"{_label(fields_by_key, key)}超出范围 [{lo}, {hi}]", severity)
        elif rtype == "format":
            pattern = cfg.get("pattern")
            if not _is_empty(value) and pattern:
                try:
                    if re.fullmatch(pattern, str(value)) is None:
                        add(key, rtype, custom or f"{_label(fields_by_key, key)}格式不正确", severity)
                except re.error:
                    add(key, rtype, custom or f"{_label(fields_by_key, key)}校验规则正则非法", "error")
        elif rtype == "unique":
            if not _is_empty(value):
                if unique_checker is None:
                    add(key, rtype, custom or f"{_label(fields_by_key, key)}唯一性未校验(缺少数据源检查)", "warning")
                elif unique_checker(key, value):
                    add(key, rtype, custom or f"{_label(fields_by_key, key)}已存在", severity)
        elif rtype == "cross_field":
            violation = _eval_cross_field(cfg, data)
            if violation:
                add(key, rtype, custom or violation, severity)

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


# ── Adapters from the ORM (form_field_def / form_field_validation) ──

def fields_from_defs(field_defs: list) -> list[dict]:
    """Normalize FormFieldDef ORM rows into the engine's field dicts."""
    out = []
    for d in field_defs:
        out.append({
            "field_key": d.field_key,
            "label": d.label,
            "field_type": d.field_type,
            "db_mapping_field": d.db_mapping_field,
            "default_value": d.default_value,
            "default_reuse_last": bool(d.default_reuse_last),
            "enum_values": json.loads(d.enum_values_json) if d.enum_values_json else [],
            "is_required": bool(d.is_required),
        })
    return out


def rules_from_validations(validations: list, field_def_by_id: dict) -> list[dict]:
    """Normalize FormFieldValidation ORM rows into the engine's rule dicts.

    A NULL field_def_id is a form-level (cross-field) rule, so its field_key is None.
    """
    out = []
    for v in validations:
        field_def = field_def_by_id.get(v.field_def_id) if v.field_def_id else None
        try:
            config = json.loads(v.rule_config_json) if v.rule_config_json else {}
        except (ValueError, TypeError):
            config = {}
        out.append({
            "rule_type": v.rule_type,
            "field_key": field_def.field_key if field_def else None,
            "config": config,
            "error_message": v.error_message,
            "severity": v.severity,
        })
    return out
