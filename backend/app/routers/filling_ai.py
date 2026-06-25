"""填报智能辅助 — 在台账行上做规则推断补值。

与旧 ai_smart_fill(连物理表、按 TableConfig/FieldConfig 取数)不同:本路由不碰任何物理表,
直接在前端传来的台账行(已锁定历史行 + 草稿行)上推断,契合填报「对已填的几行推断规律、
补其余空白单元格」的场景。引擎算法(detect_patterns_for_field / generate_fill_suggestions)
是 UI 无关的纯函数,此处仅做填报模型(field_key)的入参适配 + AI 总开关门禁。

原则:AI 只给建议,前端把建议填进草稿行供人工核对后再提交,绝不直接写库。
"""

import json
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.utils.auth import get_current_user
from app.ai.ai_config import get_ai_config
from app.ai.smart_fill_engine import detect_patterns_for_field, generate_fill_suggestions
from app.services.ai_data_validate import _get_validate_config
from app.services.ai_data_validate_rules import (
    run_outlier_checks, run_format_checks, run_duplicate_checks, run_cross_field_checks,
)

router = APIRouter(prefix="/api/filling/ai", tags=["Filling AI"])


class _ValField:
    """轻量字段对象,鸭子类型适配校验规则(只用到 4 个属性),避免依赖 FieldConfig ORM。"""
    __slots__ = ("field_name", "field_alias", "db_data_type", "is_primary_key")

    def __init__(self, key: str, label: Optional[str], type_: Optional[str], is_pk: bool):
        self.field_name = key
        self.field_alias = label or key
        self.db_data_type = type_ or "varchar"
        self.is_primary_key = is_pk


class FieldDef(BaseModel):
    key: str
    label: Optional[str] = None
    type: Optional[str] = None
    is_pk: bool = False
    is_readonly: bool = False


class SmartFillRequest(BaseModel):
    fields: list[FieldDef]
    rows: list[dict]  # 每行 {field_key: value};空白用 "" 或缺省
    target_keys: Optional[list[str]] = None  # 仅推断这些列;缺省=所有可填列


class ValidateRow(BaseModel):
    idx: int  # 台账行下标,告警按此回标到单元格
    data: dict


class ValidateRequest(BaseModel):
    fields: list[FieldDef]
    submit_rows: list[ValidateRow]  # 待提交的草稿/改动行
    history_rows: list[dict] = []   # 基线(已有台账行),供离群/格式/重复参照
    checks: Optional[list[str]] = None  # 缺省=全部四类


class SuggestFieldRequest(BaseModel):
    name: str  # 字段标识/物理列名,用于规则推断中文名与枚举候选
    project_id: Optional[int] = None  # 项目专属字段别名/术语优先于通用规则
    folder_id: Optional[int] = None


class PredictRequest(BaseModel):
    fields: list[FieldDef]
    history_rows: list[dict]  # 台账历史(按时间排列),作为预测上下文
    project_id: Optional[int] = None  # 注入项目背景与记忆,避免跨域臆测
    folder_id: Optional[int] = None


def _project_context_text(db: Session, project_id: Optional[int], folder_id: Optional[int], user) -> str:
    """取项目背景画像 + 已确认记忆,拼成可注入 prompt 的文本块;失败则空(不阻断 AI)。"""
    try:
        from app.services.project_memory import build_project_memory_context
        ctx = build_project_memory_context(db, project_id=project_id, folder_id=folder_id, limit=80, user=user)
        txt = (ctx or {}).get("context_text") or ""
        return f"【项目背景与记忆(请据此理解字段/表的业务含义)】\n{txt}" if txt.strip() else ""
    except Exception:
        return ""


def _extract_json_object(text: str) -> Optional[dict]:
    """从模型回复里抠出第一个完整 JSON 对象(平衡括号扫描,支持嵌套;修旧 {[^{}]+} 正则缺陷)。"""
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                    return obj if isinstance(obj, dict) else None
                except Exception:
                    return None
    return None


@router.post("/smart-fill")
def smart_fill(
    body: SmartFillRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """对台账行做规则推断,返回空白单元格的建议值(不写库)。row_index 对齐入参 rows 顺序。"""
    cfg = get_ai_config(db)
    if not cfg.get("ai_enabled"):
        return {"enabled": False, "engine_mode": cfg.get("engine_mode"), "suggestions": [], "filled": 0, "note": "AI 已关闭"}

    # 引擎入参适配:field_name = 填报的 field_key。
    fields_list = [{"field_name": f.key, "field_alias": f.label or f.key} for f in body.fields]
    data = body.rows

    # 默认目标:所有非主键、非只读列(主键自增/只读列不推断)。
    fillable = [f.key for f in body.fields if not f.is_pk and not f.is_readonly]
    targets = [k for k in (body.target_keys or fillable) if k in fillable]

    def _blank(v) -> bool:
        return not str(v if v is not None else "").strip()

    suggestions: list[dict] = []
    for key in targets:
        has_blank = any(_blank(r.get(key)) for r in data)
        filled_n = sum(1 for r in data if not _blank(r.get(key)))
        # 至少 2 个已填样本才足以推断规律,否则跳过(避免单样本臆测)。
        if not has_blank or filled_n < 2:
            continue
        patterns = detect_patterns_for_field(key, data, fields_list)
        # 按置信度依次尝试,取第一个真能产出建议的规律。
        # (关联填充常居首位,但当源列在空白行里也为空时无法填充 —— 此时应回退到递增/众数等。)
        chosen, field_sugg = None, []
        for p in patterns:
            s = generate_fill_suggestions(key, p, data, fields_list)
            if s:
                chosen, field_sugg = p, s
                break
        if not chosen:
            continue
        for s in field_sugg:
            suggestions.append({
                "row_index": s["row_index"],
                "field_key": key,
                "value": s["suggested_value"],
                "confidence": round(float(s.get("confidence", 0)), 2),
                "source": f"rule:{chosen.get('type', '')}",
            })

    return {
        "enabled": True,
        "engine_mode": cfg.get("engine_mode"),
        "suggestions": suggestions,
        "filled": len(suggestions),
    }


@router.post("/validate")
def validate(
    body: ValidateRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """对待提交台账行做智能校验(离群/格式/重复/跨字段),返回告警(不阻断,前端决定)。

    基线 = 前端传来的已有台账行(history_rows);告警 row 字段对齐 submit_rows 的 idx。
    复用 ai_data_validate_rules 的纯规则函数,字段用 _ValField 鸭子类型适配,不连物理表。
    """
    cfg = get_ai_config(db)
    behavior = "warn"
    if not cfg.get("ai_enabled"):
        return {"enabled": False, "engine_mode": cfg.get("engine_mode"), "warnings": [], "behavior": behavior,
                "stats": {"rows": 0, "warnings": 0, "historical_rows": 0}}

    fields = [_ValField(f.key, f.label, f.type, f.is_pk) for f in body.fields]
    import_data = []
    for r in body.submit_rows:
        d = dict(r.data)
        d["_row_num"] = r.idx  # 告警按此回标到台账行
        import_data.append(d)

    vcfg = _get_validate_config(db)
    behavior = vcfg.get("warning_behavior", "warn")
    skip = set(vcfg.get("skip_fields", []) or [])
    checks = set(body.checks or ["outlier", "format", "duplicate", "cross_field"])
    history = body.history_rows or []

    warnings: list[dict] = []
    if history:  # 离群/格式/重复需基线;无历史则跳过这三类
        if "outlier" in checks:
            warnings += run_outlier_checks(import_data, history, fields, vcfg, skip)
        if "format" in checks:
            warnings += run_format_checks(import_data, history, fields, skip)
        if "duplicate" in checks:
            warnings += run_duplicate_checks(import_data, history, fields, skip)
    if "cross_field" in checks:  # 跨字段规则不需基线
        warnings += run_cross_field_checks(import_data, fields, skip)

    return {
        "enabled": True,
        "engine_mode": cfg.get("engine_mode"),
        "warnings": warnings,
        "behavior": behavior,
        "stats": {"rows": len(import_data), "warnings": len(warnings), "historical_rows": len(history)},
    }


@router.post("/suggest-field")
def suggest_field(
    body: SuggestFieldRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """按字段标识推断中文名 + 枚举候选(表单设计器加字段时用)。

    项目专属记忆(字段别名/业务术语/枚举字典)优先于通用规则 —— 这样不同项目里
    同名字段能识别成各自的业务含义,避免跨域猜错。无 LLM。
    """
    cfg = get_ai_config(db)
    flags = cfg.get("feature_flags") or {}
    if not cfg.get("ai_enabled") or flags.get("field_suggest") is False:
        return {"enabled": False, "label": None, "enum": None, "source": None}

    from app.services.project_memory import find_project_memory_match
    from app.ai.rules_engine import suggest_semantic_name, suggest_enum

    # 1) 中文名:项目字段别名 → 项目业务术语 → 通用规则
    label, source = None, "rule"
    for mt in ("field_alias", "business_term"):
        m = find_project_memory_match(db, project_id=body.project_id, folder_id=body.folder_id, memory_type=mt, key=body.name)
        if m and m.get("value"):
            label, source = m["value"], "project_memory"
            break
    if not label:
        label = suggest_semantic_name(body.name)

    # 2) 枚举:项目枚举字典(value 支持 JSON 数组或 顿号/逗号分隔)→ 通用规则
    enum_vals = None
    me = find_project_memory_match(db, project_id=body.project_id, folder_id=body.folder_id, memory_type="enum_dict", key=body.name, include_value=True)
    if me and me.get("value"):
        raw = me["value"]
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                enum_vals = [str(x) for x in parsed if str(x).strip()]
        except Exception:
            enum_vals = [s.strip() for s in raw.replace("、", ",").split(",") if s.strip()]
    if not enum_vals:
        enum_vals = suggest_enum(body.name)

    return {"enabled": True, "label": label, "enum": enum_vals, "source": source}


@router.post("/predict")
async def predict(
    body: PredictRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    """按台账历史预测「下一期」一行数据(需联网/本地模型)。读平台台账、输出 field_key,不写库。

    复用旧 ai-predict 的 LLM 调用范式,但取数源改为前端传来的台账历史(非物理表),
    输出键对齐 field_key,并修掉旧实现 {[^{}]+} 正则无法解析嵌套 JSON 的缺陷。
    不可预测时返回 note(不抛错),前端据此提示。
    """
    cfg = get_ai_config(db)
    mode = cfg.get("engine_mode")
    base = {"enabled": True, "engine_mode": mode, "predicted": {}}
    if not cfg.get("ai_enabled"):
        return {**base, "enabled": False, "note": "AI 已关闭"}
    if mode == "builtin":
        return {**base, "note": "离线规则模式不支持 AI 预测,请在「智能配置」切换联网 API 或本地模型"}

    from app.models import AIConfig
    from app.utils.crypto import decrypt_password
    row = db.query(AIConfig).first()
    if not row:
        return {**base, "note": "请先在「智能配置」配置模型"}
    if mode == "local":
        api_url, model_name, api_protocol, enc = row.local_api_url, row.local_model_name, (row.local_api_protocol or "openai"), row.local_api_key_encrypted
    else:
        api_url, model_name, api_protocol, enc = row.cloud_api_url, row.cloud_model_name, (row.cloud_api_protocol or "openai"), row.cloud_api_key_encrypted
    api_key = ""
    if enc:
        try:
            api_key = decrypt_password(enc)
        except Exception:
            api_key = ""
    if not api_url or not model_name:
        return {**base, "note": "模型未配置完整(缺 API 地址或模型名)"}

    history = body.history_rows or []
    if len(history) < 2:
        return {**base, "note": "历史数据太少,无法预测"}

    fillable = [f for f in body.fields if not f.is_pk and not f.is_readonly]
    keys = [f.key for f in fillable]
    label_map = {f.key: (f.label or f.key) for f in fillable}
    if not keys:
        return {**base, "note": "没有可预测的字段"}
    data_lines = [{k: str(r.get(k, "") or "") for k in keys} for r in history[-20:]]

    ctx = _project_context_text(db, body.project_id, body.folder_id, user)
    prompt = (
        (f"{ctx}\n\n" if ctx else "")
        + f"你是数据分析专家。以下是某填报台账的历史数据(按时间排列),共 {len(history)} 行。\n"
        f"字段(key=中文名):{', '.join(f'{k}({label_map[k]})' for k in keys)}\n\n"
        f"历史数据(JSON 数组):\n{json.dumps(data_lines, ensure_ascii=False, indent=1)}\n\n"
        "请根据数据变化趋势,预测「下一期」的一行数据。返回一个 JSON 对象,"
        "key 用上面的英文字段 key,value 为预测值。数值字段给合理数值;"
        "文本字段沿用最近一期;时间/日期字段推算下一期。只返回 JSON 对象,不要其他内容。"
    )

    import httpx
    headers = {"Content-Type": "application/json"}
    if api_protocol == "claude":
        headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
        payload = {"model": model_name, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]}
        url = api_url.rstrip("/")
        if not url.endswith("/messages"):
            url += "/v1/messages"
    else:
        headers["Authorization"] = f"Bearer {api_key}"
        payload = {"model": model_name, "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": 2000}
        url = api_url.rstrip("/")
        if not url.endswith("/chat/completions"):
            if not url.endswith("/v1"):
                url += "/v1"
            url += "/chat/completions"

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code != 200:
                return {**base, "note": f"模型调用失败(HTTP {resp.status_code})"}
            result = resp.json()
    except Exception as exc:
        return {**base, "note": f"模型调用异常:{str(exc)[:120]}"}

    if api_protocol == "claude":
        ai_text = (result.get("content") or [{}])[0].get("text", "")
    else:
        ai_text = (result.get("choices") or [{}])[0].get("message", {}).get("content", "")

    obj = _extract_json_object(ai_text or "")
    if not isinstance(obj, dict):
        return {**base, "note": "模型返回无法解析为 JSON"}
    predicted = {k: str(v) for k, v in obj.items() if k in keys and v is not None}
    return {"enabled": True, "engine_mode": mode, "predicted": predicted}
