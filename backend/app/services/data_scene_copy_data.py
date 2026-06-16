"""Read and edit editable data-scene copy tables."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.models import (
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    FieldConfig,
    SystemOperationLog,
    TableConfig,
    _now_bjt,
)
from app.services.data_scene_dates import calc_date_rule_value, json_value, parse_date_like
from app.services.data_scene_db_context import connect_scene_datasource, item_db_context
from app.services.db_ops import cast_to_text, exec_sql, qualified_table, quote_col
from app.i18n import t


class DataSceneCopyDataError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def get_scene_copy_rows(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    item: DataSceneSnapshotItem,
    table_config: TableConfig,
    keyword: Optional[str],
    page: int,
    page_size: int,
) -> dict:
    fields = _get_fields(db, table_config.id)
    visible_fields = [field for field in fields if field.is_displayed or field.is_primary_key]
    if not visible_fields:
        visible_fields = fields
    pk_fields = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]

    context = item_db_context(datasource, item, table_config)
    try:
        conn = connect_scene_datasource(datasource, context)
    except Exception as exc:
        raise DataSceneCopyDataError(t("data_scene.connect_scene_copy_failed", exc=exc)) from exc
    try:
        cur = conn.cursor()
        scene_qt = qualified_table(datasource.db_type, item.scene_table_name, context.schema)
        select_names = [field.field_name for field in visible_fields]
        select_sql = ", ".join(quote_col(datasource.db_type, name) for name in select_names)
        where_sql = ""
        params: list[Any] = []
        if keyword:
            like = f"%{keyword}%"
            where_parts = []
            for field in visible_fields[:20]:
                where_parts.append(f"{cast_to_text(datasource.db_type, quote_col(datasource.db_type, field.field_name))} LIKE %s")
                params.append(like)
            where_sql = " WHERE " + " OR ".join(where_parts)

        exec_sql(cur, datasource.db_type, f"SELECT COUNT(*) FROM {scene_qt}{where_sql}", params)
        total = int(cur.fetchone()[0] or 0)

        order_cols = pk_fields or select_names[:1]
        order_sql = ", ".join(quote_col(datasource.db_type, col) for col in order_cols)
        exec_sql(cur, datasource.db_type, f"SELECT {select_sql} FROM {scene_qt}{where_sql} ORDER BY {order_sql}", params)
        all_rows = cur.fetchall()
        start = (page - 1) * page_size
        page_rows = all_rows[start:start + page_size]

        rows = []
        for raw in page_rows:
            data = {}
            for name, value in zip(select_names, raw):
                data[name] = value.isoformat() if isinstance(value, (datetime, date)) else value
            rows.append({
                "pk_values": {pk: data.get(pk) for pk in pk_fields},
                "data": data,
            })

        return {
            "scene_id": scene.id,
            "item_id": item.id,
            "table_config_id": table_config.id,
            "table_name": table_config.table_name,
            "table_alias": table_config.table_alias,
            "pk_fields": pk_fields,
            "columns": [{
                "field_name": field.field_name,
                "field_alias": field.field_alias or field.field_name,
                "db_data_type": field.db_data_type,
                "is_primary_key": field.is_primary_key,
                "is_system_field": field.is_system_field,
                "is_editable": 0 if field.field_name in pk_fields else 1,
            } for field in visible_fields],
            "total": total,
            "rows": rows,
        }
    finally:
        conn.close()


def update_scene_copy_rows(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    item: DataSceneSnapshotItem,
    table_config: TableConfig,
    changes: Sequence[Any],
    operator_user: str,
) -> int:
    fields = _get_fields(db, table_config.id)
    field_names = {field.field_name for field in fields}
    pk_fields = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]
    editable_names = field_names - set(pk_fields)

    if not changes:
        raise DataSceneCopyDataError(t("data_scene.no_copy_data_changes_to_save"), status_code=400)
    if not pk_fields:
        raise DataSceneCopyDataError(t("data_scene.managed_table_no_pk_cannot_edit_copy"), status_code=400)

    context = item_db_context(datasource, item, table_config)
    try:
        conn = connect_scene_datasource(datasource, context)
    except Exception as exc:
        raise DataSceneCopyDataError(t("data_scene.connect_scene_copy_failed", exc=exc)) from exc
    updated = 0
    try:
        cur = conn.cursor()
        scene_qt = qualified_table(datasource.db_type, item.scene_table_name, context.schema)
        for change in changes:
            updates = {key: value for key, value in change.updates.items() if key in editable_names}
            if not updates:
                continue
            where_parts = []
            where_params = []
            for pk in pk_fields:
                if pk not in change.pk_values:
                    raise DataSceneCopyDataError(t("data_scene.missing_primary_key_field", pk=pk), status_code=400)
                where_parts.append(f"{cast_to_text(datasource.db_type, quote_col(datasource.db_type, pk))} = %s")
                where_params.append(str(change.pk_values.get(pk) or ""))
            set_parts = [f"{quote_col(datasource.db_type, name)} = %s" for name in updates.keys()]
            params = list(updates.values()) + where_params
            exec_sql(cur, datasource.db_type, f"UPDATE {scene_qt} SET {', '.join(set_parts)} WHERE {' AND '.join(where_parts)}", params)
            if getattr(cur, "rowcount", None) == 0:
                raise DataSceneCopyDataError(t("data_scene.copy_data_row_to_update_not_found"), status_code=400)
            updated += 1
        conn.commit()
    except DataSceneCopyDataError:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise DataSceneCopyDataError(t("data_scene.save_scene_copy_failed", exc=exc)) from exc
    finally:
        conn.close()

    if updated == 0:
        raise DataSceneCopyDataError(t("data_scene.no_editable_field_changes_to_save"), status_code=400)

    db.add(SystemOperationLog(
        project_id=scene.project_id,
        operation_type="编辑场景副本",
        operation_module="场景版本管理",
        target_id=scene.id,
        target_name=scene.scene_name,
        operation_status="success",
        operation_message=f"编辑场景 {scene.scene_no} 的副本表 {item.source_table_name}，保存 {updated} 行",
        operator_user=operator_user,
    ))
    db.commit()
    return updated


def bulk_adjust_scene_copy_date_field(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    item: DataSceneSnapshotItem,
    table_config: TableConfig,
    field_name: str,
    rule_type: str,
    baseline_date: Optional[str],
    apply_date: Optional[str],
    offset_days: int,
    preserve_time: int,
    operator_user: str,
) -> dict:
    fields = _get_fields(db, table_config.id)
    field_map = {field.field_name: field for field in fields}
    target_field = field_map.get(field_name)
    if not target_field:
        raise DataSceneCopyDataError(t("data_scene.batch_adjust_field_not_exist"), status_code=400)
    if rule_type not in ("shift_by_apply_date", "set_apply_date"):
        raise DataSceneCopyDataError(t("data_scene.batch_adjust_rule_not_supported"), status_code=400)

    pk_fields = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]
    if not pk_fields:
        raise DataSceneCopyDataError(t("data_scene.managed_table_no_pk_cannot_batch_adjust_copy"), status_code=400)
    if field_name in pk_fields:
        raise DataSceneCopyDataError(t("data_scene.pk_field_not_allowed_batch_adjust"), status_code=400)

    baseline_dt = parse_date_like(baseline_date) or parse_date_like(scene.baseline_date) or _now_bjt()
    apply_dt = parse_date_like(apply_date) or _now_bjt()
    context = item_db_context(datasource, item, table_config)
    try:
        conn = connect_scene_datasource(datasource, context)
    except Exception as exc:
        raise DataSceneCopyDataError(t("data_scene.connect_scene_copy_failed", exc=exc)) from exc
    total = 0
    updated = 0
    skipped = 0

    try:
        cur = conn.cursor()
        scene_qt = qualified_table(datasource.db_type, item.scene_table_name, context.schema)
        select_cols = pk_fields + [field_name]
        select_sql = ", ".join(quote_col(datasource.db_type, name) for name in select_cols)
        cur.execute(f"SELECT {select_sql} FROM {scene_qt}")
        rows = cur.fetchall()
        total = len(rows)

        for raw in rows:
            values = list(raw)
            pk_values = values[:len(pk_fields)]
            original = values[-1]
            new_value = calc_date_rule_value(
                original,
                target_field.db_data_type,
                rule_type,
                offset_days,
                bool(preserve_time),
                baseline_dt,
                apply_dt,
            )
            if new_value is None or json_value(new_value) == json_value(original):
                skipped += 1
                continue

            where_parts = []
            where_params = []
            for pk_field, pk_value in zip(pk_fields, pk_values):
                where_parts.append(f"{cast_to_text(datasource.db_type, quote_col(datasource.db_type, pk_field))} = %s")
                where_params.append(str(pk_value) if pk_value is not None else "")
            exec_sql(
                cur,
                datasource.db_type,
                f"UPDATE {scene_qt} SET {quote_col(datasource.db_type, field_name)} = %s WHERE {' AND '.join(where_parts)}",
                [new_value] + where_params,
            )
            if getattr(cur, "rowcount", None) == 0:
                skipped += 1
                continue
            updated += 1
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if isinstance(exc, DataSceneCopyDataError):
            raise
        raise DataSceneCopyDataError(t("data_scene.batch_adjust_scene_copy_failed", exc=exc)) from exc
    finally:
        conn.close()

    db.add(SystemOperationLog(
        project_id=scene.project_id,
        operation_type="批量调整场景副本字段",
        operation_module="场景版本管理",
        target_id=scene.id,
        target_name=scene.scene_name,
        operation_status="success",
        operation_message=(
            f"场景 {scene.scene_no} 的副本表 {item.source_table_name} 批量调整字段 {field_name}，"
            f"匹配 {total} 行，更新 {updated} 行，跳过 {skipped} 行"
        ),
        operator_user=operator_user,
    ))
    db.commit()
    return {
        "total_row_count": total,
        "updated_row_count": updated,
        "skipped_row_count": skipped,
        "field_name": field_name,
        "rule_type": rule_type,
        "apply_date": apply_dt.date().isoformat(),
        "baseline_date": baseline_dt.date().isoformat(),
    }


def _get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()
