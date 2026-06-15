"""AI-assisted import data validation service."""

import time
import json
import re
from collections import Counter
from typing import List, Dict, Any

from fastapi import HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.models import TableConfig, FieldConfig, DatasourceConfig
from app.ai.ai_engine import AIEngine
from app.i18n import t
from app.services.ai_data_validate_history import sample_historical_data
from app.services.ai_data_validate_rules import (
    run_cross_field_checks,
    run_duplicate_checks,
    run_format_checks,
    run_outlier_checks,
)


# ── Schemas ──

class DataValidateRequest(BaseModel):
    table_id: int
    import_data: List[Dict[str, Any]]
    checks: List[str] = ["outlier", "format", "duplicate", "cross_field"]


# ── Default validation config ──

DEFAULT_VALIDATE_CONFIG = {
    "outlier_range": "p5_p95",      # p1_p99 / p5_p95 / p10_p90
    "outlier_stddev_factor": 3,     # flag values beyond N standard deviations
    "history_sample_size": 1000,
    "warning_behavior": "warn",     # warn / block
    "skip_fields": [],
}


def _get_validate_config(db: Session) -> dict:
    """Read AI validation config from ai_config feature_flags or system_settings."""
    from app.models import SystemSetting
    config = DEFAULT_VALIDATE_CONFIG.copy()

    # Try reading from system_setting
    for key in ("outlier_range", "outlier_stddev_factor", "history_sample_size", "warning_behavior", "skip_fields"):
        full_key = f"ai_validate_{key}"
        row = db.query(SystemSetting).filter(SystemSetting.setting_key == full_key).first()
        if row:
            if key in ("history_sample_size", "outlier_stddev_factor"):
                try:
                    config[key] = int(row.setting_value) if key == "history_sample_size" else float(row.setting_value)
                except ValueError:
                    pass
            elif key == "skip_fields":
                try:
                    config[key] = json.loads(row.setting_value)
                except (json.JSONDecodeError, TypeError):
                    config[key] = [s.strip() for s in row.setting_value.split(",") if s.strip()]
            else:
                config[key] = row.setting_value

    return config


async def _llm_enhance(engine: AIEngine, warnings: List[dict], import_data: List[Dict],
                       historical_summary: dict) -> List[dict]:
    """Optional LLM enhancement: send stats to LLM for deeper analysis."""
    client = engine.get_llm_client()
    if not client:
        return warnings

    try:
        # Build concise summary for LLM
        summary = json.dumps({
            "import_row_count": len(import_data),
            "historical_stats": historical_summary,
            "rule_warnings_count": len(warnings),
            "rule_warning_types": dict(Counter(w["check_type"] for w in warnings)),
        }, ensure_ascii=False)

        prompt = f"""你是一个数据质量分析助手。以下是导入数据的统计摘要和已检测到的规则警告。
请分析是否有其他潜在的数据质量问题需要关注。

数据摘要：
{summary}

已有规则警告前3条：
{json.dumps(warnings[:3], ensure_ascii=False)}

请返回JSON数组，每个元素包含：check_type, message, severity("warning"/"info")
如果没有额外发现，返回空数组 []。只返回JSON，不要其他文字。"""

        resp = await client.chat([
            {"role": "system", "content": "你是数据质量分析助手。只返回JSON数组，不要其他文字。"},
            {"role": "user", "content": prompt},
        ], timeout=15.0)

        content = resp.get("content", "").strip()
        json_match = re.search(r'\[.*\]', content, re.DOTALL)
        if json_match:
            extra = json.loads(json_match.group())
            for item in extra:
                if item.get("message"):
                    warnings.append({
                        "row": 0,
                        "column": item.get("column", "整体"),
                        "value": None,
                        "check_type": item.get("check_type", "ai_insight"),
                        "message": f"[AI] {item['message']}",
                        "detail": item.get("detail"),
                        "severity": item.get("severity", "info"),
                    })
    except Exception:
        pass  # LLM failure: degrade gracefully

    return warnings


async def run_ai_data_validation(body: DataValidateRequest, db: Session) -> dict:
    """AI-powered data validation for import data."""
    start = time.time()

    # 1. Check AI feature enabled
    engine = AIEngine(db)
    if not engine.is_enabled or not engine.is_feature_enabled("data_validate"):
        raise HTTPException(400, t("ai.validate_not_enabled"))

    # 2. Get table config & datasource
    tc = db.query(TableConfig).filter(
        TableConfig.id == body.table_id, TableConfig.is_deleted == 0
    ).first()
    if not tc:
        raise HTTPException(404, t("ai_validate.table_not_found"))

    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == tc.datasource_id, DatasourceConfig.is_deleted == 0
    ).first()
    if not ds:
        raise HTTPException(404, t("ai_validate.datasource_not_found"))

    # 3. Get field configs
    fields = (
        db.query(FieldConfig)
        .filter(FieldConfig.table_config_id == tc.id, FieldConfig.is_deleted == 0)
        .order_by(FieldConfig.field_order_no)
        .all()
    )

    # 4. Get validation config
    validate_config = _get_validate_config(db)
    skip_fields = set(validate_config.get("skip_fields", []))

    # 5. Sample historical data
    sample_size = validate_config.get("history_sample_size", 1000)
    historical_data = sample_historical_data(ds, tc, fields, sample_size)

    if not historical_data:
        return {
            "success": True,
            "data": {
                "warnings": [],
                "stats": {
                    "rows_checked": len(body.import_data),
                    "warnings_count": 0,
                    "check_elapsed_ms": int((time.time() - start) * 1000),
                    "historical_rows": 0,
                },
                "message": t("ai.no_history_data"),
            },
        }

    # 6. Run requested checks
    all_warnings = []
    checks = set(body.checks)

    if "outlier" in checks:
        all_warnings.extend(run_outlier_checks(body.import_data, historical_data, fields, validate_config, skip_fields))

    if "format" in checks:
        all_warnings.extend(run_format_checks(body.import_data, historical_data, fields, skip_fields))

    if "duplicate" in checks:
        all_warnings.extend(run_duplicate_checks(body.import_data, historical_data, fields, skip_fields))

    if "cross_field" in checks:
        all_warnings.extend(run_cross_field_checks(body.import_data, fields, skip_fields))

    # 7. Optional LLM enhancement
    if engine.engine_mode == "cloud" and engine.is_feature_enabled("data_validate"):
        historical_summary = {
            "total_rows": len(historical_data),
            "fields": len(fields),
        }
        all_warnings = await _llm_enhance(engine, all_warnings, body.import_data, historical_summary)

    elapsed = int((time.time() - start) * 1000)

    error_items = [w for w in all_warnings if w.get("severity") == "error"]
    warning_items = [w for w in all_warnings if w.get("severity") != "error"]

    return {
        "success": True,
        "data": {
            "warnings": all_warnings,
            "stats": {
                "rows_checked": len(body.import_data),
                "total_issues": len(all_warnings),
                "error_count": len(error_items),
                "warning_count": len(warning_items),
                "warnings_count": len(all_warnings),  # backward compat
                "check_elapsed_ms": elapsed,
                "historical_rows": len(historical_data),
            },
            "has_errors": len(error_items) > 0,
            "warning_behavior": validate_config.get("warning_behavior", "warn"),
        },
    }
