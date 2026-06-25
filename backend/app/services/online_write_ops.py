"""Execute online write operations for managed tables."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import DatasourceConfig, FieldConfig, TableConfig, _now_bjt
from app.services.db_ops import (
    cast_to_text,
    count_rows,
    delete_all,
    exec_sql,
    placeholder,
    qualified_table,
    quote_col,
)
from app.services.table_backup import cleanup_unrecorded_table_backup, create_table_backup, generate_batch_no
from app.services.writeback_recording import record_writeback_activity
from app.utils.remote_db import _connect, ssh_config_from_ds


class OnlineWriteError(RuntimeError):
    pass


@dataclass
class OnlineInsertResult:
    writeback_batch_no: str
    backup_version_no: str
    pk_key: str
    backup_table: str
    backup_record_count: int

    def to_response(self) -> dict:
        return {
            "writeback_batch_no": self.writeback_batch_no,
            "backup_version_no": self.backup_version_no,
            "status": "success",
            "pk_key": self.pk_key,
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
        }


@dataclass
class OnlineDeleteResult:
    status: str
    deleted: int
    failed: int
    writeback_batch_no: str
    backup_version_no: str
    backup_table: str
    backup_record_count: int
    failed_details: list[dict] = field(default_factory=list)

    def to_response(self) -> dict:
        return {
            "status": self.status,
            "deleted": self.deleted,
            "failed": self.failed,
            "writeback_batch_no": self.writeback_batch_no,
            "backup_version_no": self.backup_version_no,
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
            "failed_details": self.failed_details[:50],
        }


@dataclass
class ClearTableResult:
    deleted_count: int
    writeback_batch_no: str
    backup_version_no: str
    backup_table: str
    backup_record_count: int

    def to_response(self) -> dict:
        return {
            "deleted_count": self.deleted_count,
            "writeback_batch_no": self.writeback_batch_no,
            "backup_version_no": self.backup_version_no,
            "status": "success",
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
        }


@dataclass
class BatchInsertResult:
    writeback_batch_no: str
    backup_version_no: str
    status: str
    total: int
    success: int
    failed: int
    backup_table: str
    backup_record_count: int
    failed_details: list[dict] = field(default_factory=list)

    def to_response(self) -> dict:
        return {
            "writeback_batch_no": self.writeback_batch_no,
            "backup_version_no": self.backup_version_no,
            "status": self.status,
            "total": self.total,
            "success": self.success,
            "failed": self.failed,
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
            "failed_details": self.failed_details[:50],
        }


@dataclass
class OnlineUpdateResult:
    writeback_batch_no: str
    backup_version_no: str
    status: str
    total: int
    success: int
    failed: int
    updated: int
    backup_table: str
    backup_record_count: int
    change_count: int
    failed_details: list[dict] = field(default_factory=list)

    def to_response(self) -> dict:
        return {
            "writeback_batch_no": self.writeback_batch_no,
            "backup_version_no": self.backup_version_no,
            "status": self.status,
            "total": self.total,
            "success": self.success,
            "failed": self.failed,
            "updated": self.updated,
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
            "change_count": self.change_count,
            "failed_details": self.failed_details[:50],
        }


def execute_inline_update(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    changes: list[dict],
    primary_key_fields: list[str],
    operator_user: str,
    user_role: str,
) -> OnlineUpdateResult:
    wb_batch = generate_batch_no("INL")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        ph = placeholder(datasource.db_type)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            qt,
            "triggered_by_inline_update",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )

        field_name_map = {field.field_name: field for field in fields}
        success_count = 0
        fail_count = 0
        failed_details: list[dict] = []
        change_logs: list[dict] = []

        for change in changes:
            pk_values = change.get("pk_values") or {}
            updates = change.get("updates") or {}
            valid_updates = _filter_editable_updates(updates, field_name_map, user_role)
            if not valid_updates:
                continue

            where_sql, where_params, pk_key = _build_pk_where_from_values(
                datasource.db_type,
                primary_key_fields,
                pk_values,
                ph,
            )
            old_col_names = list(valid_updates.keys())
            old_cols_sql = ", ".join(quote_col(datasource.db_type, col) for col in old_col_names)
            try:
                exec_sql(cur, datasource.db_type, f"SELECT {old_cols_sql} FROM {qt} WHERE {where_sql}", where_params)
                old_row = cur.fetchone()
            except Exception:
                old_row = None
            if old_row is None:
                fail_count += 1
                failed_details.append({"pk_key": pk_key, "error": "row not found before update"})
                continue

            set_parts = []
            set_params = []
            for field_name, new_value in valid_updates.items():
                set_parts.append(f"{quote_col(datasource.db_type, field_name)} = {ph}")
                set_params.append(new_value)

            try:
                exec_sql(
                    cur,
                    datasource.db_type,
                    f"UPDATE {qt} SET {', '.join(set_parts)} WHERE {where_sql}",
                    set_params + where_params,
                )
                success_count += 1
                change_logs.extend(_build_update_change_logs(old_col_names, old_row, valid_updates, pk_key))
            except Exception as exc:
                fail_count += 1
                failed_details.append({"pk_key": pk_key, "error": str(exc)})

        conn.commit()
        business_committed = True
        finished_at = _now_bjt()
        status = "success" if fail_count == 0 else ("failed" if success_count == 0 else "partial")
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=len(changes),
            success_row_count=success_count,
            failed_row_count=fail_count,
            updated_row_count=success_count,
            status=status,
            message=f"在线编辑更新 {success_count} 行，失败 {fail_count} 行",
            failed_details=failed_details,
            change_logs=change_logs,
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="在线编辑",
            operation_message=f"在线编辑 {wb_batch}，更新 {success_count}，失败 {fail_count}，备份 {bk_batch}",
            notification_title="在线编辑完成",
            notification_message=f"在线编辑【{table_config.table_alias or table_config.table_name}】完成，更新 {success_count} 行" + (f"，失败 {fail_count} 行" if fail_count else ""),
        )
        db.commit()
        return OnlineUpdateResult(
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            status=status,
            total=len(changes),
            success=success_count,
            failed=fail_count,
            updated=success_count,
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
            change_count=len(change_logs),
            failed_details=failed_details,
        )
    except OnlineWriteError:
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise OnlineWriteError(t("data_maintenance.online_edit_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def execute_inline_insert(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    row_data: dict,
    primary_key_fields: list[str],
    operator_user: str,
) -> OnlineInsertResult:
    wb_batch = generate_batch_no("INS")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            qt,
            "triggered_by_inline_insert",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )

        insert_col_names = [field.field_name for field in fields if field.include_in_export]
        values = [_clean_insert_value(row_data.get(field_name)) for field_name in insert_col_names]
        pk_key = "|".join(row_data.get(pk_field, "") for pk_field in primary_key_fields)
        insert_sql = _build_insert_sql(datasource.db_type, qt, insert_col_names)

        try:
            exec_sql(cur, datasource.db_type, insert_sql, values)
            conn.commit()
            business_committed = True
        except Exception as exc:
            conn.rollback()
            raise OnlineWriteError(t("data_maintenance.insert_row_failed", error=str(exc))) from exc

        finished_at = _now_bjt()
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=1,
            success_row_count=1,
            failed_row_count=0,
            inserted_row_count=1,
            status="success",
            message="在线新增 1 行",
            change_logs=_build_insert_change_logs(insert_col_names, values, pk_key),
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="在线新增行",
            operation_message=f"在线新增行 {wb_batch}，备份 {bk_batch}",
            notification_title="新增行完成",
            notification_message=f"在线新增【{table_config.table_alias or table_config.table_name}】1 行数据",
        )
        db.commit()
        return OnlineInsertResult(
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            pk_key=pk_key,
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
        )
    except OnlineWriteError:
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise OnlineWriteError(t("data_maintenance.insert_row_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def execute_delete_rows(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    pk_values: list[str],
    primary_key_fields: list[str],
    operator_user: str,
) -> OnlineDeleteResult:
    wb_batch = generate_batch_no("DEL")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        ph = placeholder(datasource.db_type)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            qt,
            "triggered_by_delete",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )

        all_field_names = [field.field_name for field in fields if field.include_in_export]
        cols_sql = ", ".join(quote_col(datasource.db_type, field_name) for field_name in all_field_names)
        success_count = 0
        fail_count = 0
        failed_details: list[dict] = []
        change_logs: list[dict] = []

        for pk_value in pk_values:
            where_sql, where_params = _build_pk_where(datasource.db_type, primary_key_fields, pk_value, ph)
            try:
                exec_sql(cur, datasource.db_type, f"SELECT {cols_sql} FROM {qt} WHERE {where_sql}", where_params)
                row_before = cur.fetchone()
                if row_before is None:
                    fail_count += 1
                    failed_details.append({"pk_key": pk_value, "error": "row not found before delete"})
                    continue
                exec_sql(cur, datasource.db_type, f"DELETE FROM {qt} WHERE {where_sql}", where_params)
                success_count += 1
                change_logs.extend(_build_delete_change_logs(all_field_names, row_before, pk_value))
            except Exception as exc:
                fail_count += 1
                failed_details.append({"pk_key": pk_value, "error": str(exc)})

        conn.commit()
        business_committed = True
        finished_at = _now_bjt()
        status = "success" if fail_count == 0 else ("failed" if success_count == 0 else "partial")
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=len(pk_values),
            success_row_count=success_count,
            failed_row_count=fail_count,
            deleted_row_count=success_count,
            status=status,
            message=f"删除 {success_count} 行，失败 {fail_count} 行",
            failed_details=failed_details,
            change_logs=change_logs,
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="删除数据行",
            operation_message=f"删除 {success_count} 行，失败 {fail_count}，备份 {bk_batch}",
            notification_title="删除行完成",
            notification_message=f"删除【{table_config.table_alias or table_config.table_name}】{success_count} 行数据" + (f"，失败 {fail_count} 行" if fail_count else ""),
        )
        db.commit()
        return OnlineDeleteResult(
            status=status,
            deleted=success_count,
            failed=fail_count,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
            failed_details=failed_details,
        )
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise OnlineWriteError(t("data_maintenance.delete_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def execute_clear_table(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    datasource_password: str,
    operator_user: str,
) -> ClearTableResult:
    wb_batch = generate_batch_no("CLR")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            qt,
            "triggered_by_clear",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )

        deleted_count = count_rows(cur, qt)
        delete_all(cur, qt)
        conn.commit()
        business_committed = True
        finished_at = _now_bjt()
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=deleted_count,
            success_row_count=deleted_count,
            failed_row_count=0,
            deleted_row_count=deleted_count,
            status="success",
            message=f"清空表 {table_config.table_name}，删除 {deleted_count} 行，备份表 {backup.table_name}",
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="清空表",
            operation_message=f"清空表 {table_config.table_name}，删除 {deleted_count} 行，备份表 {backup.table_name}",
            notification_title="清空表完成",
            notification_message=f"清空【{table_config.table_alias or table_config.table_name}】完成，删除 {deleted_count} 行",
        )
        db.commit()
        return ClearTableResult(
            deleted_count=deleted_count,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
        )
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise OnlineWriteError(t("online_write_ops.truncate_table_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def execute_batch_insert(
    db: Session,
    *,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    rows: list[dict],
    primary_key_fields: list[str],
    operator_user: str,
) -> BatchInsertResult:
    wb_batch = generate_batch_no("BINS")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False
    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            qt,
            "triggered_by_batch_insert",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )

        insert_col_names = [field.field_name for field in fields if field.include_in_export]
        insert_sql = _build_insert_sql(datasource.db_type, qt, insert_col_names)
        success_count = 0
        fail_count = 0
        failed_details: list[dict] = []
        change_logs: list[dict] = []

        for row_idx, row_data in enumerate(rows):
            values = [_clean_insert_value(row_data.get(field_name)) for field_name in insert_col_names]
            pk_key = "|".join(str(row_data.get(pk_field, "") or "") for pk_field in primary_key_fields)
            try:
                exec_sql(cur, datasource.db_type, insert_sql, values)
                success_count += 1
                change_logs.extend(_build_insert_change_logs(insert_col_names, values, pk_key))
            except Exception as exc:
                fail_count += 1
                failed_details.append({"row_num": row_idx + 1, "pk_key": pk_key, "error": str(exc)})

        conn.commit()
        business_committed = True
        finished_at = _now_bjt()
        status = "success" if fail_count == 0 else ("failed" if success_count == 0 else "partial")
        record_writeback_activity(
            db,
            table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=len(rows),
            success_row_count=success_count,
            failed_row_count=fail_count,
            inserted_row_count=success_count,
            status=status,
            message="批量新增 %d 行，失败 %d 行" % (success_count, fail_count),
            failed_details=failed_details,
            change_logs=change_logs,
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            operation_type="批量新增行",
            operation_message="批量新增 %s，成功 %d，失败 %d，备份 %s" % (wb_batch, success_count, fail_count, bk_batch),
            notification_title="批量新增完成",
            notification_message=f"批量新增【{table_config.table_alias or table_config.table_name}】{success_count} 行" + (f"，失败 {fail_count} 行" if fail_count else ""),
        )
        db.commit()
        return BatchInsertResult(
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            status=status,
            total=len(rows),
            success=success_count,
            failed=fail_count,
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
            failed_details=failed_details,
        )
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            _cleanup_unrecorded_backup(db, conn, datasource.db_type, backup)
        raise OnlineWriteError(t("data_maintenance.batch_insert_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def _open_connection(datasource: DatasourceConfig, table_config: TableConfig, password: str):
    return _connect(
        datasource.db_type,
        datasource.host,
        datasource.port,
        datasource.username,
        password,
        table_config.db_name,
        table_config.schema_name,
        datasource.charset,
        datasource.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(datasource),
    )


def _cleanup_unrecorded_backup(db: Session, conn, db_type: str, backup) -> None:
    cleanup_unrecorded_table_backup(db, conn, db_type, backup)


def _build_insert_sql(db_type: str, table_name_qt: str, insert_col_names: list[str]) -> str:
    insert_cols_sql = ", ".join(quote_col(db_type, col) for col in insert_col_names)
    placeholders = ", ".join([placeholder(db_type)] * len(insert_col_names))
    return f"INSERT INTO {table_name_qt} ({insert_cols_sql}) VALUES ({placeholders})"


def _build_pk_where(db_type: str, primary_key_fields: list[str], pk_key: str, placeholder_token: str) -> tuple[str, list]:
    pk_values = pk_key.split("|")
    parts = []
    params = []
    for idx, field_name in enumerate(primary_key_fields):
        value = pk_values[idx] if idx < len(pk_values) else ""
        parts.append(f"{cast_to_text(db_type, quote_col(db_type, field_name))} = {placeholder_token}")
        params.append(value)
    return " AND ".join(parts), params


def _build_pk_where_from_values(
    db_type: str,
    primary_key_fields: list[str],
    pk_values: dict,
    placeholder_token: str,
) -> tuple[str, list, str]:
    parts = []
    params = []
    pk_key_parts = []
    for field_name in primary_key_fields:
        value = pk_values.get(field_name, "")
        parts.append(f"{cast_to_text(db_type, quote_col(db_type, field_name))} = {placeholder_token}")
        params.append(value)
        pk_key_parts.append(value)
    return " AND ".join(parts), params, "|".join(str(value) for value in pk_key_parts)


def _clean_insert_value(value):
    if value is not None and str(value).strip() != "":
        return str(value).strip()
    return None


def _filter_editable_updates(updates: dict, field_name_map: dict[str, FieldConfig], user_role: str) -> dict:
    valid_updates = {}
    for field_name, new_value in updates.items():
        field = field_name_map.get(field_name)
        if not field or not field.is_editable or field.is_primary_key or field.is_system_field:
            continue
        if field.editable_roles:
            allowed_roles = [role.strip() for role in field.editable_roles.split(",") if role.strip()]
            if allowed_roles and user_role not in allowed_roles:
                continue
        valid_updates[field_name] = new_value
    return valid_updates


def _build_update_change_logs(
    old_col_names: list[str],
    old_row,
    valid_updates: dict,
    pk_key: str,
) -> list[dict]:
    change_logs = []
    for idx, field_name in enumerate(old_col_names):
        old_value = str(old_row[idx]) if old_row and old_row[idx] is not None else None
        new_value = valid_updates[field_name]
        if old_value != new_value:
            change_logs.append({
                "row_pk_value": pk_key,
                "field_name": field_name,
                "old_value": old_value,
                "new_value": new_value,
                "change_type": "update",
            })
    return change_logs


def _build_insert_change_logs(insert_col_names: list[str], values: list, pk_key: str) -> list[dict]:
    return [
        {
            "row_pk_value": pk_key,
            "field_name": field_name,
            "old_value": None,
            "new_value": str(value),
            "change_type": "insert",
        }
        for field_name, value in zip(insert_col_names, values)
        if value is not None
    ]


def _build_delete_change_logs(all_field_names: list[str], row_before, pk_key: str) -> list[dict]:
    change_logs = []
    for idx, field_name in enumerate(all_field_names):
        old_value = str(row_before[idx]) if row_before[idx] is not None else None
        if old_value is not None:
            change_logs.append({
                "row_pk_value": pk_key,
                "field_name": field_name,
                "old_value": old_value,
                "new_value": None,
                "change_type": "delete",
            })
    return change_logs
