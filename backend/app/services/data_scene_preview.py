"""Preview data scene restores before applying them to source tables."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from app.models import (
    DataSceneDateRule,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    FieldConfig,
    TableConfig,
    _now_bjt,
)
from app.services.data_scene_dates import calc_date_rule_value, json_value, parse_date_like
from app.services.data_scene_db_context import (
    connect_scene_datasource,
    item_db_context,
    require_single_context,
)
from app.services.db_ops import count_rows, qualified_table, quote_col, sample_select_sql
from app.i18n import t


class DataScenePreviewError(RuntimeError):
    pass


def preview_data_scene_restore(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    items: List[DataSceneSnapshotItem],
    source_type: str,
    apply_date: Optional[str],
) -> dict:
    if not items:
        raise DataScenePreviewError(t("data_scene.no_scene_tables_to_preview_restore"))

    rules_by_item: dict[int, list[DataSceneDateRule]] = {}
    if source_type == "scene":
        rules = db.query(DataSceneDateRule).filter(
            DataSceneDateRule.scene_id == scene.id,
            DataSceneDateRule.enabled == 1,
            DataSceneDateRule.rule_type != "keep",
        ).all()
        for rule in rules:
            rules_by_item.setdefault(rule.scene_item_id, []).append(rule)

    baseline_dt = parse_date_like(scene.baseline_date) or _now_bjt()
    apply_dt = parse_date_like(apply_date) or _now_bjt()
    preview_items = []
    warnings: list[str] = []
    blocking_warnings: list[str] = []
    total_source_rows = 0
    total_restore_rows = 0
    total_enabled_rules = 0
    conn = None

    try:
        table_configs = {
            table.id: table
            for table in db.query(TableConfig).filter(
                TableConfig.id.in_([item.table_config_id for item in items]),
                TableConfig.is_deleted == 0,
            ).all()
        }
        context = require_single_context(
            (item_db_context(datasource, item, table_configs.get(item.table_config_id)) for item in items),
            "预演场景恢复",
        )
        conn = connect_scene_datasource(datasource, context)
        cur = conn.cursor()
        for item in items:
            item_warnings: list[str] = []
            item_blocking: list[str] = []
            source_count = 0
            restore_count = 0
            date_rule_samples = []

            table_config = table_configs.get(item.table_config_id)

            if not table_config:
                message = f"{item.source_table_name}: 纳管表配置不存在"
                item_blocking.append(message)
                blocking_warnings.append(message)
                preview_items.append({
                    "item_id": item.id,
                    "table_config_id": item.table_config_id,
                    "table_name": item.source_table_name,
                    "table_alias": None,
                    "source_row_count": source_count,
                    "restore_row_count": restore_count,
                    "structure_status": "missing_config",
                    "copy_status": item.copy_status,
                    "date_rule_count": 0,
                    "enabled_date_rule_count": 0,
                    "date_rule_samples": [],
                    "warnings": item_warnings,
                    "blocking_warnings": item_blocking,
                })
                continue

            structure_status = "same"
            if item.structure_hash and table_config.structure_version_hash and item.structure_hash != table_config.structure_version_hash:
                structure_status = "changed"
                message = f"{table_config.table_alias or table_config.table_name}: 表结构已变化"
                item_blocking.append(message)
                blocking_warnings.append(message)

            source_qt = qualified_table(datasource.db_type, table_config.table_name, context.schema)
            restore_table = item.scene_table_name if source_type == "scene" else item.snapshot_table_name
            restore_qt = qualified_table(datasource.db_type, restore_table, context.schema)

            try:
                source_count = count_rows(cur, source_qt)
                total_source_rows += source_count
            except Exception as exc:
                message = f"{table_config.table_alias or table_config.table_name}: 读取真实表行数失败: {exc}"
                item_blocking.append(message)
                blocking_warnings.append(message)

            try:
                restore_count = count_rows(cur, restore_qt)
                total_restore_rows += restore_count
            except Exception as exc:
                message = f"{table_config.table_alias or table_config.table_name}: 读取恢复来源行数失败: {exc}"
                item_blocking.append(message)
                blocking_warnings.append(message)

            item_rules = rules_by_item.get(item.id, []) if source_type == "scene" else []
            total_enabled_rules += len(item_rules)
            if item_rules:
                fields = _get_fields(db, table_config.id)
                field_map = {field.field_name: field for field in fields}
                valid_rules = [rule for rule in item_rules if rule.field_name in field_map]
                if len(valid_rules) != len(item_rules):
                    message = f"{table_config.table_alias or table_config.table_name}: 存在日期规则字段已不在当前配置中"
                    item_warnings.append(message)
                    warnings.append(message)

                pk_fields = [p.strip() for p in (table_config.primary_key_fields or "").split(",") if p.strip()]
                if not pk_fields:
                    message = f"{table_config.table_alias or table_config.table_name}: 未配置主键，恢复可执行但日期规则无法批量应用"
                    item_warnings.append(message)
                    warnings.append(message)

                if valid_rules and pk_fields:
                    try:
                        sample_rules = valid_rules[:8]
                        col_sql = ", ".join(quote_col(datasource.db_type, rule.field_name) for rule in sample_rules)
                        cur.execute(sample_select_sql(datasource.db_type, col_sql, restore_qt, 3))
                        for raw in cur.fetchall():
                            for rule, original in zip(sample_rules, raw):
                                field = field_map.get(rule.field_name)
                                if not field:
                                    continue
                                new_value = calc_date_rule_value(
                                    original,
                                    field.db_data_type,
                                    rule.rule_type,
                                    rule.offset_days,
                                    bool(rule.preserve_time),
                                    baseline_dt,
                                    apply_dt,
                                )
                                if new_value is None:
                                    continue
                                date_rule_samples.append({
                                    "field_name": rule.field_name,
                                    "field_alias": rule.field_alias or rule.field_name,
                                    "rule_type": rule.rule_type,
                                    "offset_days": rule.offset_days,
                                    "old_value": json_value(original),
                                    "new_value": json_value(new_value),
                                })
                                if len(date_rule_samples) >= 8:
                                    break
                            if len(date_rule_samples) >= 8:
                                break
                    except Exception as exc:
                        message = f"{table_config.table_alias or table_config.table_name}: 生成日期规则样例失败: {exc}"
                        item_warnings.append(message)
                        warnings.append(message)

            preview_items.append({
                "item_id": item.id,
                "table_config_id": item.table_config_id,
                "table_name": table_config.table_name,
                "table_alias": table_config.table_alias,
                "source_row_count": source_count,
                "restore_row_count": restore_count,
                "structure_status": structure_status,
                "copy_status": item.copy_status,
                "date_rule_count": len(item_rules),
                "enabled_date_rule_count": len(item_rules),
                "date_rule_samples": date_rule_samples,
                "warnings": item_warnings,
                "blocking_warnings": item_blocking,
            })
    except Exception as exc:
        raise DataScenePreviewError(t("data_scene.preview_scene_restore_failed", exc=exc)) from exc
    finally:
        if conn:
            conn.close()

    return {
        "scene_id": scene.id,
        "scene_no": scene.scene_no,
        "scene_name": scene.scene_name,
        "source_type": source_type,
        "baseline_date": scene.baseline_date,
        "apply_date": apply_dt.date().isoformat(),
        "table_count": len(preview_items),
        "total_source_rows": total_source_rows,
        "total_restore_rows": total_restore_rows,
        "enabled_date_rule_count": total_enabled_rules,
        "can_restore": len(blocking_warnings) == 0,
        "requires_force": any(item["structure_status"] == "changed" for item in preview_items),
        "warnings": warnings,
        "blocking_warnings": blocking_warnings,
        "items": preview_items,
    }


def _get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()
