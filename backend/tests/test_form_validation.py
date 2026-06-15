"""P1 field-rule engine: required/unique/enum/range/format/cross_field + defaults/reuse."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.form_validation import (
    apply_defaults,
    fields_from_defs,
    rules_from_validations,
    validate_row,
)

FIELDS = [
    {"field_key": "biz_code", "label": "业务编码", "is_required": 1, "enum_values": []},
    {"field_key": "status", "label": "状态", "enum_values": ["A", "B"]},
    {"field_key": "amount", "label": "金额"},
    {"field_key": "start", "label": "开始"},
    {"field_key": "end", "label": "结束"},
]


def _keys(entries):
    return {(e["field_key"], e["rule_type"]) for e in entries}


def test_field_required_flag_blocks_empty():
    res = validate_row(FIELDS, [], {"biz_code": "  "})
    assert res["valid"] is False
    assert ("biz_code", "required") in _keys(res["errors"])
    # present value passes
    assert validate_row(FIELDS, [], {"biz_code": "X"})["valid"] is True


def test_enum_range_format_rules():
    rules = [
        {"rule_type": "enum", "field_key": "status", "config": {"values": ["A", "B"]}},
        {"rule_type": "range", "field_key": "amount", "config": {"min": 0, "max": 100}},
        {"rule_type": "format", "field_key": "biz_code", "config": {"pattern": r"[A-Z]{3}\d+"}},
    ]
    bad = validate_row(FIELDS, rules, {"biz_code": "bad", "status": "Z", "amount": "999"})
    assert bad["valid"] is False
    assert _keys(bad["errors"]) >= {("status", "enum"), ("amount", "range"), ("biz_code", "format")}

    good = validate_row(FIELDS, rules, {"biz_code": "ABC42", "status": "A", "amount": "50"})
    assert good["valid"] is True


def test_range_non_number_is_error():
    rules = [{"rule_type": "range", "field_key": "amount", "config": {"min": 0}}]
    res = validate_row(FIELDS, rules, {"biz_code": "X", "amount": "abc"})
    assert ("amount", "range") in _keys(res["errors"])


def test_invalid_regex_is_reported_not_crash():
    rules = [{"rule_type": "format", "field_key": "biz_code", "config": {"pattern": "(["}}]
    res = validate_row(FIELDS, rules, {"biz_code": "x"})
    assert ("biz_code", "format") in _keys(res["errors"])


def test_unique_with_and_without_checker():
    rules = [{"rule_type": "unique", "field_key": "biz_code"}]
    # no checker -> warning, not a blocking error, and never silently passed
    res = validate_row(FIELDS, rules, {"biz_code": "X"})
    assert res["valid"] is True
    assert ("biz_code", "unique") in _keys(res["warnings"])
    # checker says exists -> blocking error
    res2 = validate_row(FIELDS, rules, {"biz_code": "X"}, unique_checker=lambda k, v: True)
    assert res2["valid"] is False and ("biz_code", "unique") in _keys(res2["errors"])
    # checker says not exists -> clean
    res3 = validate_row(FIELDS, rules, {"biz_code": "X"}, unique_checker=lambda k, v: False)
    assert res3["valid"] is True


def test_cross_field_compare_and_required_if():
    compare = [{"rule_type": "cross_field", "field_key": "end",
                "config": {"type": "compare", "left": "end", "op": ">=", "right": "start"}}]
    assert validate_row(FIELDS, compare, {"biz_code": "X", "start": "5", "end": "3"})["valid"] is False
    assert validate_row(FIELDS, compare, {"biz_code": "X", "start": "5", "end": "9"})["valid"] is True

    req_if = [{"rule_type": "cross_field", "field_key": "amount",
               "config": {"type": "required_if", "field": "status", "equals": "B", "then": "amount"}}]
    assert validate_row(FIELDS, req_if, {"biz_code": "X", "status": "B"})["valid"] is False
    assert validate_row(FIELDS, req_if, {"biz_code": "X", "status": "A"})["valid"] is True


def test_warning_severity_does_not_block():
    rules = [{"rule_type": "enum", "field_key": "status", "config": {"values": ["A"]}, "severity": "warning"}]
    res = validate_row(FIELDS, rules, {"biz_code": "X", "status": "Z"})
    assert res["valid"] is True
    assert ("status", "enum") in _keys(res["warnings"])


def test_apply_defaults_reuse_last_precedence_and_no_overwrite():
    fields = [
        {"field_key": "region", "default_value": "默认区"},
        {"field_key": "owner", "default_value": "无", "default_reuse_last": 1},
        {"field_key": "code"},
    ]
    out = apply_defaults(fields, {"code": "C1"}, last_data={"owner": "张三", "region": "上次区"})
    assert out["region"] == "默认区"      # static default (no reuse flag -> ignores last_data)
    assert out["owner"] == "张三"          # reuse-last wins over static default
    assert out["code"] == "C1"             # present value untouched


def test_orm_adapters_normalize_defs_and_validations():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import FormFieldDef, FormFieldValidation

    db = sessionmaker(bind=create_engine("sqlite://"))()
    try:
        Base.metadata.create_all(db.get_bind())
        f = FormFieldDef(project_id=1, version_id=1, field_key="amount", label="金额",
                         field_type="number", db_mapping_field="amount", is_required=1,
                         enum_values_json='["x"]', default_reuse_last=1)
        db.add(f)
        db.flush()
        v_field = FormFieldValidation(project_id=1, version_id=1, field_def_id=f.id,
                                      rule_type="range", rule_config_json='{"min": 0}')
        v_cross = FormFieldValidation(project_id=1, version_id=1, field_def_id=None,
                                      rule_type="cross_field", rule_config_json='{"type": "compare"}')
        db.add_all([v_field, v_cross])
        db.commit()

        fields = fields_from_defs([f])
        assert fields[0]["db_mapping_field"] == "amount"
        assert fields[0]["is_required"] is True and fields[0]["enum_values"] == ["x"]

        rules = rules_from_validations([v_field, v_cross], {f.id: f})
        by_type = {r["rule_type"]: r for r in rules}
        assert by_type["range"]["field_key"] == "amount"        # mapped to its field
        assert by_type["cross_field"]["field_key"] is None      # form-level rule
    finally:
        db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")
