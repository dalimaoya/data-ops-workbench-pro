"""Execute confirmed import writeback jobs."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import (
    DatasourceConfig,
    FieldConfig,
    ImportTaskLog,
    TableConfig,
    _now_bjt,
)
from app.services.db_ops import cast_to_text, exec_sql, placeholder, qualified_table, quote_col
from app.services.table_backup import (
    cleanup_unrecorded_table_backup,
    create_table_backup,
    generate_batch_no,
    prune_table_backups,
)
from app.services.writeback_recording import record_writeback_activity
from app.utils.remote_db import _connect, ssh_config_from_ds


class ImportWritebackDiffNotFound(FileNotFoundError):
    pass


class ImportWritebackNoData(ValueError):
    pass


class ImportWritebackError(RuntimeError):
    pass


@dataclass
class ImportWritebackResult:
    writeback_batch_no: str
    backup_version_no: str
    status: str
    total: int
    success: int
    failed: int
    updated: int
    inserted: int
    backup_table: str
    backup_record_count: int
    operator_user: str
    started_at: object
    finished_at: object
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
            "inserted": self.inserted,
            "deleted": 0,
            "backup_table": self.backup_table,
            "backup_record_count": self.backup_record_count,
            "operator_user": self.operator_user,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "failed_details": self.failed_details[:50],
        }


def execute_import_writeback(
    db: Session,
    *,
    task: ImportTaskLog,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    fields: list[FieldConfig],
    datasource_password: str,
    diff_file_path: str,
    operator_user: str,
) -> ImportWritebackResult:
    diff_data = _load_diff_payload(diff_file_path)
    import_rows = diff_data.get("import_data", [])
    new_rows_data = diff_data.get("new_rows", [])
    legacy_delete_rows_data = diff_data.get("delete_rows", [])
    diff_rows_data = diff_data.get("diff_rows", [])

    update_pk_set = {
        row["pk_key"]
        for row in diff_rows_data
        if row.get("change_type") == "update"
    }
    new_pk_set = {row["pk_key"] for row in new_rows_data}
    legacy_delete_pk_set = {row["pk_key"] for row in legacy_delete_rows_data}
    update_rows = [
        row
        for row in import_rows
        if row["pk_key"] in update_pk_set
        and row["pk_key"] not in new_pk_set
        and row["pk_key"] not in legacy_delete_pk_set
    ]
    if not update_rows and not new_rows_data:
        raise ImportWritebackNoData(t("data_maintenance.no_writeback_data"))

    wb_batch = generate_batch_no("WB")
    bk_batch = generate_batch_no("BK")
    started_at = _now_bjt()
    conn = None
    backup = None
    business_committed = False

    try:
        conn = _connect(
            datasource.db_type,
            datasource.host,
            datasource.port,
            datasource.username,
            datasource_password,
            table_config.db_name,
            table_config.schema_name,
            datasource.charset,
            datasource.connect_timeout_seconds or 10,
            ssh=ssh_config_from_ds(datasource),
        )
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
            "triggered_by_writeback",
            operator_user,
            related_writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            started_at=started_at,
        )
        prune_table_backups(db, conn, cur, datasource.db_type, table_config)

        outcome = _execute_rows(
            cur,
            db_type=datasource.db_type,
            table_name_qt=qt,
            fields=fields,
            primary_key_fields=[field.strip() for field in table_config.primary_key_fields.split(",")],
            update_rows=update_rows,
            new_rows_data=new_rows_data,
            diff_rows_data=diff_rows_data,
            placeholder_token=ph,
        )
        conn.commit()
        business_committed = True

        finished_at = _now_bjt()
        status = "success" if outcome["fail_count"] == 0 else ("failed" if outcome["success_count"] == 0 else "partial")
        record_writeback_activity(
            db,
            table_config=table_config,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=len(update_rows) + len(new_rows_data),
            success_row_count=outcome["success_count"],
            failed_row_count=outcome["fail_count"],
            inserted_row_count=outcome["insert_count"],
            updated_row_count=outcome["update_count"],
            status=status,
            message=f"更新 {outcome['update_count']}，新增 {outcome['insert_count']}，失败 {outcome['fail_count']}",
            failed_details=outcome["failed_details"],
            change_logs=outcome["change_logs"],
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            import_task_id=task.id,
            operation_type="执行回写",
            operation_message=(
                f"回写 {wb_batch}，更新 {outcome['update_count']}，新增 {outcome['insert_count']}，"
                f"失败 {outcome['fail_count']}，备份 {bk_batch}"
            ),
            notification_title="回写%s" % ("成功" if status == "success" else "完成"),
            notification_message="表「%s」回写 %s，更新 %d，新增 %d，失败 %d" % (
                table_config.table_alias or table_config.table_name,
                wb_batch,
                outcome["update_count"],
                outcome["insert_count"],
                outcome["fail_count"],
            ),
            notification_url="/log-center",
        )

        task.import_status = "confirmed"
        task.updated_at = _now_bjt()
        db.commit()

        return ImportWritebackResult(
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            status=status,
            total=len(update_rows) + len(new_rows_data),
            success=outcome["success_count"],
            failed=outcome["fail_count"],
            updated=outcome["update_count"],
            inserted=outcome["insert_count"],
            backup_table=backup.table_name,
            backup_record_count=backup.record_count,
            operator_user=operator_user,
            started_at=started_at,
            finished_at=finished_at,
            failed_details=outcome["failed_details"],
        )
    except (ImportWritebackDiffNotFound, ImportWritebackNoData):
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn and not business_committed:
            cleanup_unrecorded_table_backup(db, conn, datasource.db_type, backup)
        raise ImportWritebackError(t("data_maintenance.writeback_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()


def _load_diff_payload(diff_file_path: str) -> dict:
    if not os.path.isfile(diff_file_path):
        raise ImportWritebackDiffNotFound(t("data_maintenance.diff_not_found"))
    with open(diff_file_path, "r", encoding="utf-8") as file_obj:
        return json.load(file_obj)


def _execute_rows(
    cur,
    *,
    db_type: str,
    table_name_qt: str,
    fields: list[FieldConfig],
    primary_key_fields: list[str],
    update_rows: list[dict],
    new_rows_data: list[dict],
    diff_rows_data: list[dict],
    placeholder_token: str,
) -> dict:
    success_count = 0
    fail_count = 0
    update_count = 0
    insert_count = 0
    failed_details: list[dict] = []
    change_logs: list[dict] = []
    editable_fields = [field for field in fields if field.is_editable and field.include_in_import]
    diff_lookup = _build_diff_lookup(diff_rows_data)

    for row in update_rows:
        row_data = row["data"]
        pk_key = row["pk_key"]
        changed_fields = {
            diff.get("field_name")
            for diff in diff_lookup.get(pk_key, [])
            if diff.get("change_type") == "update"
        }
        set_parts = []
        set_params = []
        for field in editable_fields:
            if field.field_name in changed_fields and field.field_name in row_data:
                set_parts.append(f"{quote_col(db_type, field.field_name)} = {placeholder_token}")
                set_params.append(row_data[field.field_name])

        if not set_parts:
            continue

        where_sql, where_params = _build_pk_where(db_type, primary_key_fields, pk_key, placeholder_token)
        update_sql = f"UPDATE {table_name_qt} SET {', '.join(set_parts)} WHERE {where_sql}"
        try:
            exec_sql(cur, db_type, update_sql, set_params + where_params)
            if _affected_rows(cur) == 0 and not _row_exists(cur, db_type, table_name_qt, where_sql, where_params):
                fail_count += 1
                failed_details.append({"row_num": row.get("row_num"), "pk_key": pk_key, "error": "row not found before update"})
                continue
            success_count += 1
            update_count += 1
            for diff in diff_lookup.get(pk_key, []):
                if diff.get("change_type") == "update":
                    change_logs.append({
                        "row_pk_value": pk_key,
                        "field_name": diff["field_name"],
                        "old_value": diff.get("old_value"),
                        "new_value": diff.get("new_value"),
                        "change_type": "update",
                    })
        except Exception as exc:
            fail_count += 1
            failed_details.append({"row_num": row.get("row_num"), "pk_key": pk_key, "error": str(exc)})

    if new_rows_data:
        export_fields = [field for field in fields if field.include_in_export]
        insert_col_names = [field.field_name for field in export_fields]
        insert_cols_sql = ", ".join(quote_col(db_type, col) for col in insert_col_names)
        placeholders = ", ".join([placeholder_token] * len(insert_col_names))
        insert_sql = f"INSERT INTO {table_name_qt} ({insert_cols_sql}) VALUES ({placeholders})"

        for row in new_rows_data:
            row_data = row["data"]
            pk_key = row["pk_key"]
            values = [row_data.get(col) if row_data.get(col) not in (None, "") else None for col in insert_col_names]
            try:
                exec_sql(cur, db_type, insert_sql, values)
                success_count += 1
                insert_count += 1
                for field_name, value in zip(insert_col_names, values):
                    if value is not None:
                        change_logs.append({
                            "row_pk_value": pk_key,
                            "field_name": field_name,
                            "old_value": None,
                            "new_value": str(value),
                            "change_type": "insert",
                        })
            except Exception as exc:
                fail_count += 1
                failed_details.append({"row_num": row.get("row_num"), "pk_key": pk_key, "error": str(exc)})

    return {
        "success_count": success_count,
        "fail_count": fail_count,
        "update_count": update_count,
        "insert_count": insert_count,
        "failed_details": failed_details,
        "change_logs": change_logs,
    }


def _build_pk_where(db_type: str, primary_key_fields: list[str], pk_key: str, placeholder_token: str) -> tuple[str, list]:
    parts = []
    params = []
    pk_values = pk_key.split("|")
    for idx, field_name in enumerate(primary_key_fields):
        pk_value = pk_values[idx] if idx < len(pk_values) else ""
        parts.append(f"{cast_to_text(db_type, quote_col(db_type, field_name))} = {placeholder_token}")
        params.append(pk_value)
    return " AND ".join(parts), params


def _build_diff_lookup(diff_rows_data: list[dict]) -> dict[str, list[dict]]:
    lookup: dict[str, list[dict]] = {}
    for diff in diff_rows_data:
        lookup.setdefault(diff["pk_key"], []).append(diff)
    return lookup


def _affected_rows(cur) -> int | None:
    rowcount = getattr(cur, "rowcount", None)
    if isinstance(rowcount, int) and rowcount >= 0:
        return rowcount
    return None


def _row_exists(cur, db_type: str, table_name_qt: str, where_sql: str, where_params: list) -> bool:
    exec_sql(cur, db_type, f"SELECT 1 FROM {table_name_qt} WHERE {where_sql}", where_params)
    return cur.fetchone() is not None
