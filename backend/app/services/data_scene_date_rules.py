"""Manage date adjustment rules for data scene restores."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy.orm import Session

from app.models import (
    DataSceneDateRule,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    FieldConfig,
    SystemOperationLog,
    TableConfig,
)


def list_scene_date_rules(db: Session, scene_id: int) -> dict:
    rows = db.query(DataSceneDateRule).filter(
        DataSceneDateRule.scene_id == scene_id
    ).order_by(DataSceneDateRule.scene_item_id.asc(), DataSceneDateRule.id.asc()).all()
    return {"items": [{
        "id": row.id,
        "scene_id": row.scene_id,
        "scene_item_id": row.scene_item_id,
        "table_config_id": row.table_config_id,
        "field_name": row.field_name,
        "field_alias": row.field_alias,
        "rule_type": row.rule_type,
        "offset_days": row.offset_days,
        "preserve_time": row.preserve_time,
        "enabled": row.enabled,
        "remark": row.remark,
    } for row in rows]}


def suggest_scene_date_rules(db: Session, scene_id: int) -> dict:
    items = db.query(DataSceneSnapshotItem).filter(
        DataSceneSnapshotItem.scene_id == scene_id,
        DataSceneSnapshotItem.copy_status == "success",
    ).order_by(DataSceneSnapshotItem.id.asc()).all()
    suggestions = []
    for item in items:
        table_config = db.query(TableConfig).filter(TableConfig.id == item.table_config_id).first()
        if not table_config:
            continue
        for field in _get_fields(db, table_config.id):
            if not _is_date_field(field):
                continue
            audit_like = _is_audit_date_field(field)
            suggestions.append({
                "scene_item_id": item.id,
                "table_config_id": table_config.id,
                "table_name": table_config.table_name,
                "table_alias": table_config.table_alias,
                "field_name": field.field_name,
                "field_alias": field.field_alias or field.field_name,
                "db_data_type": field.db_data_type,
                "rule_type": "shift_by_apply_date",
                "offset_days": 0,
                "preserve_time": 1,
                "enabled": 0 if audit_like else 1,
                "remark": "疑似审计时间，默认不启用" if audit_like else "按启用日与基准日差值平移",
            })
    return {"items": suggestions}


def save_scene_date_rules(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    rules: Sequence[object],
    operator_user: str,
) -> dict:
    valid_items = {
        item.id: item.table_config_id
        for item in db.query(DataSceneSnapshotItem.id, DataSceneSnapshotItem.table_config_id)
        .filter(DataSceneSnapshotItem.scene_id == scene.id)
        .all()
    }
    db.query(DataSceneDateRule).filter(DataSceneDateRule.scene_id == scene.id).delete()

    saved = 0
    for rule in rules:
        if valid_items.get(rule.scene_item_id) != rule.table_config_id:
            continue
        field = db.query(FieldConfig).filter(
            FieldConfig.table_config_id == rule.table_config_id,
            FieldConfig.field_name == rule.field_name,
            FieldConfig.is_deleted == 0,
        ).first()
        db.add(DataSceneDateRule(
            scene_id=scene.id,
            table_config_id=rule.table_config_id,
            scene_item_id=rule.scene_item_id,
            field_name=rule.field_name,
            field_alias=(field.field_alias or field.field_name) if field else rule.field_name,
            rule_type=rule.rule_type if rule.rule_type in ("shift_by_apply_date", "set_apply_date", "keep") else "shift_by_apply_date",
            offset_days=rule.offset_days,
            preserve_time=1 if rule.preserve_time else 0,
            enabled=1 if rule.enabled else 0,
            remark=rule.remark,
        ))
        saved += 1

    _log_operation(
        db,
        "保存日期规则",
        scene.id,
        scene.scene_name,
        "success",
        f"场景 {scene.scene_no} 保存 {saved} 条日期规则",
        operator_user,
        project_id=scene.project_id,
    )
    db.commit()
    return {"saved": saved}


def _get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()


def _is_date_field(field: FieldConfig) -> bool:
    dtype = (field.db_data_type or "").lower()
    name = (field.field_name or "").lower()
    return (
        any(part in dtype for part in ("date", "time", "timestamp", "datetime"))
        or any(part in name for part in ("date", "time", "day", "month", "year", "日期", "时间"))
    )


def _is_audit_date_field(field: FieldConfig) -> bool:
    name = (field.field_name or "").lower()
    return any(part in name for part in (
        "created", "create_", "updated", "update_", "modified", "gmt_create",
        "gmt_modified", "create_time", "update_time",
    ))


def _log_operation(
    db: Session,
    operation_type: str,
    target_id: int,
    target_name: str,
    status: str,
    message: str,
    operator: str,
    project_id: Optional[int] = None,
) -> None:
    db.add(SystemOperationLog(
        project_id=project_id or 1,
        operation_type=operation_type,
        operation_module="场景版本管理",
        target_id=target_id,
        target_name=target_name,
        operation_status=status,
        operation_message=message,
        operator_user=operator,
    ))
