"""Execute data-scene restores into managed source tables."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    DataSceneApplyJob,
    DataSceneDateRule,
    DataSceneSnapshot,
    DataSceneSnapshotItem,
    DatasourceConfig,
    FieldConfig,
    SystemOperationLog,
    TableBackupVersion,
    TableConfig,
    _now_bjt,
)
from app.services.db_ops import (
    cast_to_text,
    count_rows,
    create_copy_table,
    delete_all,
    drop_table_if_exists,
    exec_sql,
    qualified_table,
    quote_col,
)
from app.services.data_scene_db_context import (
    connect_scene_datasource,
    item_db_context,
    require_single_context,
)
from app.services.data_scene_dates import calc_date_rule_value, parse_date_like
from app.services.table_backup import generate_batch_no
from app.services.writeback_recording import record_writeback_activity
from app.i18n import t


class DataSceneRestoreError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class DataSceneRestoreResult:
    apply_batch_no: str
    scene_no: str
    source_type: str
    status: str
    restored_table_count: int
    restored_row_count: int
    writeback_batches: list[str]
    pre_backups: list[dict]
    started_at: object
    finished_at: object | None
    warnings: list[str]

    def to_response(self) -> dict:
        return {
            "success": True,
            "apply_batch_no": self.apply_batch_no,
            "scene_no": self.scene_no,
            "source_type": self.source_type,
            "status": self.status,
            "restored_table_count": self.restored_table_count,
            "restored_row_count": self.restored_row_count,
            "writeback_batches": self.writeback_batches,
            "pre_backups": self.pre_backups,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "warnings": self.warnings,
        }


def execute_data_scene_restore(
    db: Session,
    *,
    scene: DataSceneSnapshot,
    datasource: DatasourceConfig,
    items: list[DataSceneSnapshotItem],
    table_map: dict[int, TableConfig],
    source_type: str,
    apply_date: Optional[str],
    operator_user: str,
) -> DataSceneRestoreResult:
    started_at = _now_bjt()
    job = DataSceneApplyJob(
        project_id=scene.project_id,
        scene_id=scene.id,
        apply_batch_no=generate_batch_no("SCN_APPLY"),
        apply_type="restore_scene",
        source_type=source_type,
        status="running",
        operator_user=operator_user,
        started_at=started_at,
    )
    db.add(job)
    db.flush()

    conn = None
    try:
        context = require_single_context(
            (item_db_context(datasource, item, table_map.get(item.id)) for item in items),
            "恢复场景版本",
        )
        conn = connect_scene_datasource(datasource, context)
    except Exception as exc:
        job.status = "failed"
        job.table_count = 0
        job.total_row_count = 0
        job.pre_backup_json = "[]"
        job.error_detail_json = json.dumps([str(exc)], ensure_ascii=False)
        job.finished_at = _now_bjt()
        _log_operation(
            db,
            "恢复场景版本",
            scene.id,
            scene.scene_name,
            "failed",
            f"场景 {scene.scene_no} 恢复失败: {str(exc)[:800]}",
            operator_user,
            project_id=scene.project_id,
        )
        db.commit()
        raise DataSceneRestoreError(t("data_scene.restore_scene_version_failed", exc=exc)) from exc
    restored_tables = 0
    restored_rows = 0
    pre_backups: list[dict] = []
    pre_backup_records: list[dict] = []
    writeback_records: list[dict] = []
    errors: list[str] = []
    business_committed = False

    try:
        cur = conn.cursor()
        for idx, item in enumerate(items, 1):
            table_config = table_map.get(item.id)
            if not table_config:
                continue
            source_qt = qualified_table(datasource.db_type, table_config.table_name, context.schema)
            restore_table = item.scene_table_name if source_type == "scene" else item.snapshot_table_name
            restore_qt = qualified_table(datasource.db_type, restore_table, context.schema)
            table_wb_batch = f"{job.apply_batch_no}_{idx:02d}"

            pre_table = _copy_table_name("dops_pre", scene.id, table_config.table_name, idx)
            pre_backup_no = generate_batch_no("BK")
            try:
                drop_table_if_exists(cur, datasource.db_type, pre_table, context.schema)
                create_copy_table(cur, datasource.db_type, source_qt, pre_table, context.schema)
                pre_qt = qualified_table(datasource.db_type, pre_table, context.schema)
                pre_count = count_rows(cur, pre_qt)
                pre_backups.append({
                    "table_config_id": table_config.id,
                    "table_name": table_config.table_name,
                    "backup_version_no": pre_backup_no,
                    "backup_table_name": pre_table,
                    "record_count": pre_count,
                })
                pre_backup_records.append({
                    "backup_version_no": pre_backup_no,
                    "table_config_id": table_config.id,
                    "datasource_id": table_config.datasource_id,
                    "backup_table_name": pre_table,
                    "source_table_name": table_config.table_name,
                    "source_db_name": context.database,
                    "source_schema_name": context.schema,
                    "related_writeback_batch_no": table_wb_batch,
                    "record_count": pre_count,
                })

                delete_all(cur, source_qt)
                cur.execute(f"INSERT INTO {source_qt} SELECT * FROM {restore_qt}")
                date_adjusted_rows = 0
                if source_type == "scene":
                    date_adjusted_rows = _apply_date_rules_to_source(
                        db,
                        cur,
                        datasource.db_type,
                        source_qt,
                        table_config,
                        scene,
                        item,
                        apply_date,
                    )
                restored_count = count_rows(cur, source_qt)
                writeback_records.append({
                    "table_config": table_config,
                    "writeback_batch_no": table_wb_batch,
                    "backup_version_no": pre_backup_no,
                    "pre_count": pre_count,
                    "restored_count": restored_count,
                    "date_adjusted_rows": date_adjusted_rows,
                })
                restored_tables += 1
                restored_rows += restored_count
            except Exception as exc:
                errors.append(f"{table_config.table_name}: {exc}")
                raise

        conn.commit()
        business_committed = True
        restore_finished_at = _now_bjt()
        for backup in pre_backup_records:
            db.add(TableBackupVersion(
                project_id=scene.project_id,
                backup_version_no=backup["backup_version_no"],
                table_config_id=backup["table_config_id"],
                datasource_id=backup["datasource_id"],
                backup_table_name=backup["backup_table_name"],
                source_table_name=backup["source_table_name"],
                source_db_name=backup["source_db_name"],
                source_schema_name=backup["source_schema_name"],
                trigger_type="triggered_by_scene_restore",
                related_writeback_batch_no=backup["related_writeback_batch_no"],
                record_count=backup["record_count"],
                storage_status="valid",
                can_rollback=1,
                backup_started_at=started_at,
                backup_finished_at=restore_finished_at,
                operator_user=operator_user,
                remark=f"场景版本恢复前自动备份，场景: {scene.scene_no}",
            ))
        for record in writeback_records:
            record_tc = record["table_config"]
            restored_count = record["restored_count"]
            pre_count = record["pre_count"]
            date_adjusted_rows = record["date_adjusted_rows"]
            record_writeback_activity(
                db,
                record_tc,
                writeback_batch_no=record["writeback_batch_no"],
                backup_version_no=record["backup_version_no"],
                total_row_count=restored_count,
                success_row_count=restored_count,
                failed_row_count=0,
                inserted_row_count=restored_count,
                updated_row_count=date_adjusted_rows,
                deleted_row_count=pre_count,
                status="success",
                message=(
                    f"场景 {scene.scene_no} 恢复表 {record_tc.table_name}，"
                    f"恢复 {restored_count} 行，日期规则调整 {date_adjusted_rows} 行，替换前 {pre_count} 行"
                ),
                operator_user=operator_user,
                started_at=started_at,
                finished_at=restore_finished_at,
                operation_module="场景版本管理",
                operation_type="恢复场景版本",
                operation_message=(
                    f"场景恢复 {job.apply_batch_no}，表 {record_tc.table_name}，"
                    f"恢复 {restored_count} 行，日期规则调整 {date_adjusted_rows} 行，"
                    f"恢复前备份 {record['backup_version_no']}"
                ),
                notification_title="场景恢复完成",
                notification_message=(
                    f"场景「{scene.scene_name}」已恢复表「{record_tc.table_alias or record_tc.table_name}」，"
                    f"恢复 {restored_count} 行，日期规则调整 {date_adjusted_rows} 行"
                ),
                notification_url=f"/log-center?tab=writeback&writeback_batch_no={record['writeback_batch_no']}",
            )
    except Exception as exc:
        if not errors:
            if business_committed:
                errors.append(f"真实表已恢复，但平台备份/回写日志记录失败: {exc}")
            else:
                errors.append(f"恢复日志记录失败: {exc}")
        if not business_committed:
            conn.rollback()
            _cleanup_pre_backup_tables(conn, datasource.db_type, pre_backup_records)
    finally:
        if conn:
            conn.close()

    if errors:
        job.table_count = restored_tables if business_committed else 0
        job.total_row_count = restored_rows if business_committed else 0
        job.pre_backup_json = json.dumps(pre_backups, ensure_ascii=False) if business_committed else "[]"
    else:
        job.table_count = restored_tables
        job.total_row_count = restored_rows
        job.pre_backup_json = json.dumps(pre_backups, ensure_ascii=False)
    job.finished_at = _now_bjt()

    if errors:
        job.status = "partial" if business_committed else "failed"
        job.error_detail_json = json.dumps(errors, ensure_ascii=False)
        if business_committed:
            scene.status = "restored"
            scene.updated_at = _now_bjt()
        _log_operation(
            db,
            "恢复场景版本",
            scene.id,
            scene.scene_name,
            "partial" if business_committed else "failed",
            (
                f"场景 {scene.scene_no} 已恢复真实表，但平台留痕不完整: {'; '.join(errors)[:800]}"
                if business_committed
                else f"场景 {scene.scene_no} 恢复失败: {'; '.join(errors)[:800]}"
            ),
            operator_user,
            project_id=scene.project_id,
        )
        db.commit()
        if business_committed:
            return DataSceneRestoreResult(
                apply_batch_no=job.apply_batch_no,
                scene_no=scene.scene_no,
                source_type=source_type,
                status=job.status,
                restored_table_count=restored_tables,
                restored_row_count=restored_rows,
                writeback_batches=[record["writeback_batch_no"] for record in writeback_records],
                pre_backups=pre_backups,
                started_at=started_at,
                finished_at=job.finished_at,
                warnings=errors,
            )
        raise DataSceneRestoreError("；".join(errors))

    job.status = "success"
    scene.status = "restored"
    scene.updated_at = _now_bjt()
    _log_operation(
        db,
        "恢复场景版本",
        scene.id,
        scene.scene_name,
        "success",
        f"场景 {scene.scene_no} 已恢复到真实表，{restored_tables} 张表，{restored_rows} 行",
        operator_user,
        project_id=scene.project_id,
    )
    db.commit()

    return DataSceneRestoreResult(
        apply_batch_no=job.apply_batch_no,
        scene_no=scene.scene_no,
        source_type=source_type,
        status=job.status,
        restored_table_count=restored_tables,
        restored_row_count=restored_rows,
        writeback_batches=[record["writeback_batch_no"] for record in writeback_records],
        pre_backups=pre_backups,
        started_at=started_at,
        finished_at=job.finished_at,
        warnings=[],
    )


def build_restore_table_map(
    db: Session,
    *,
    items: list[DataSceneSnapshotItem],
) -> tuple[dict[int, TableConfig], list[str]]:
    table_map: dict[int, TableConfig] = {}
    mismatches = []
    for item in items:
        table_config = db.query(TableConfig).filter(
            TableConfig.id == item.table_config_id,
            TableConfig.is_deleted == 0,
        ).first()
        if not table_config:
            mismatches.append(f"{item.source_table_name}: 纳管表配置不存在")
            continue
        table_map[item.id] = table_config
        if item.structure_hash and table_config.structure_version_hash and item.structure_hash != table_config.structure_version_hash:
            mismatches.append(f"{table_config.table_alias or table_config.table_name}: 表结构已变化")
    return table_map, mismatches


def _copy_table_name(prefix: str, scene_id: int, table_name: str, idx: int) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_]+", "_", table_name).strip("_") or "table"
    suffix = cleaned[:36]
    rand = uuid.uuid4().hex[:4]
    return f"{prefix}_{scene_id}_{idx}_{suffix}_{rand}"


def _cleanup_pre_backup_tables(conn, db_type: str, backup_records: list[dict]) -> None:
    if not backup_records:
        return
    try:
        cur = conn.cursor()
        for backup in backup_records:
            drop_table_if_exists(cur, db_type, backup["backup_table_name"], backup["source_schema_name"])
        conn.commit()
    except Exception:
        conn.rollback()


def _get_fields(db: Session, table_config_id: int) -> list[FieldConfig]:
    return db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config_id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()


def _apply_date_rules_to_source(
    db: Session,
    cur,
    db_type: str,
    source_qt: str,
    table_config: TableConfig,
    scene: DataSceneSnapshot,
    item: DataSceneSnapshotItem,
    apply_date_text: Optional[str],
) -> int:
    rules = db.query(DataSceneDateRule).filter(
        DataSceneDateRule.scene_id == scene.id,
        DataSceneDateRule.scene_item_id == item.id,
        DataSceneDateRule.enabled == 1,
        DataSceneDateRule.rule_type != "keep",
    ).all()
    if not rules:
        return 0

    fields = _get_fields(db, table_config.id)
    field_map = {field.field_name: field for field in fields}
    pk_fields = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]
    if not pk_fields:
        return 0

    baseline = parse_date_like(scene.baseline_date) or _now_bjt()
    apply_dt = parse_date_like(apply_date_text) or _now_bjt()
    valid_rules = [rule for rule in rules if rule.field_name in field_map]
    rule_fields = [rule.field_name for rule in valid_rules]
    if not rule_fields:
        return 0

    select_cols = pk_fields + rule_fields
    col_sql = ", ".join(quote_col(db_type, col) for col in select_cols)
    cur.execute(f"SELECT {col_sql} FROM {source_qt}")
    rows = cur.fetchall()

    changed = 0
    for row in rows:
        row_values = list(row)
        pk_values = row_values[:len(pk_fields)]
        field_values = row_values[len(pk_fields):]
        updates = []
        params = []

        for rule, original in zip(valid_rules, field_values):
            field = field_map.get(rule.field_name)
            if not field:
                continue
            new_value = calc_date_rule_value(
                original,
                field.db_data_type,
                rule.rule_type,
                rule.offset_days,
                bool(rule.preserve_time),
                baseline,
                apply_dt,
            )
            if new_value is None:
                continue
            updates.append(f"{quote_col(db_type, rule.field_name)} = %s")
            params.append(new_value)

        if not updates:
            continue

        where_parts = []
        where_params = []
        for pk_field, pk_value in zip(pk_fields, pk_values):
            where_parts.append(f"{cast_to_text(db_type, quote_col(db_type, pk_field))} = %s")
            where_params.append(str(pk_value) if pk_value is not None else "")
        exec_sql(cur, db_type, f"UPDATE {source_qt} SET {', '.join(updates)} WHERE {' AND '.join(where_parts)}", params + where_params)
        changed += 1

    return changed


def _log_operation(
    db: Session,
    operation_type: str,
    target_id: Optional[int],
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
