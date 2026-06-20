"""Writeback preflight: preview, backup preparation, and guarded insert/update
execution. Never imports approvals (approval -> writeback is one-way)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import (
    DatasourceConfig,
    FieldChangeLog,
    FieldConfig,
    FormSubmission,
    ProjectForm,
    TableConfig,
    UserAccount,
    WritebackLog,
    _now_bjt,
)
from app.services.db_ops import exec_sql, placeholder, qualified_table, quote_col
from app.services.table_backup import (
    cleanup_unrecorded_table_backup,
    create_table_backup,
    generate_batch_no,
)
from app.services.online_write_ops import _open_connection
from app.services.writeback_recording import record_writeback_activity
from app.utils.crypto import decrypt_password
from app.i18n import t

from ._common import (
    FormFillError,
    _ensure_folder_action,
    _get_task_for_submission,
    _is_empty,
    _json_dumps,
    _json_loads,
    _username,
    get_form_submission,
)

from .validation import (
    _prepare_submission_payload,
    _schema_fields,
)

from .periods import (
    _attach_submission_period_audit,
    _submission_period_audit_payload,
    _sync_assignee_on_submission,
)


def generate_submission_writeback_preview(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")
    if row.status != "approved":
        raise FormFillError(t("form_fill.writeback_preview_need_approved"))
    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()
    data = _json_loads(row.data_json, {})
    schema = _json_loads(form.form_schema_json, {})
    _, validation, schema_preview = _prepare_submission_payload(
        db,
        form_id=form.id,
        data=data,
        validation_result=None,
        block_invalid=True,
    )
    existing_diff = _json_loads(row.diff_json, {})
    existing_writeback = existing_diff.get("writeback_preview") if isinstance(existing_diff, dict) else None
    writeback_preview = _build_writeback_preview(
        table_config=table_config,
        fields=fields,
        schema=schema,
        data=data,
        validation=validation,
    )
    if isinstance(existing_writeback, dict):
        for key in ("backup", "executed"):
            if existing_writeback.get(key):
                writeback_preview[key] = existing_writeback[key]
        if writeback_preview.get("backup"):
            writeback_preview["next_step"] = "manual_confirm_writeback"
        if writeback_preview.get("executed"):
            writeback_preview["will_write"] = True
            writeback_preview["next_step"] = "completed"
    audit = _submission_period_audit_payload(
        _get_task_for_submission(db, row),
        row,
        stage="writeback_preview",
    )
    writeback_preview["period_audit"] = audit
    diff = schema_preview
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.diff_json = _json_dumps(diff)
    row.validation_result_json = _json_dumps(validation)
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    return row


def prepare_submission_writeback_backup(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = generate_submission_writeback_preview(db, user=user, submission_id=submission_id)
    diff = _json_loads(row.diff_json, {})
    writeback_preview = diff.get("writeback_preview") if isinstance(diff, dict) else None
    if not isinstance(writeback_preview, dict):
        raise FormFillError(t("form_fill.writeback_preview_required"))
    if writeback_preview.get("backup"):
        _attach_submission_period_audit(db, row, stage="writeback_backup")
        return row
    if not writeback_preview.get("can_writeback"):
        raise FormFillError(t("form_fill.writeback_preview_not_passed_backup"))

    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if datasource is None:
        raise FormFillError(t("form_fill.datasource_not_found_or_disabled"), 404)

    conn = None
    backup = None
    writeback_batch_no = row.writeback_batch_no or generate_batch_no("FFWB")
    try:
        conn = _open_connection(datasource, table_config, decrypt_password(datasource.password_encrypted))
        cur = conn.cursor()
        source_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        backup = create_table_backup(
            db,
            conn,
            cur,
            datasource.db_type,
            table_config,
            source_qt,
            "triggered_by_form_fill_writeback_prepare",
            _username(user),
            related_writeback_batch_no=writeback_batch_no,
            remark=f"填报提交 {row.submission_code} 回写前备份",
        )
    except Exception as exc:
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
            cleanup_unrecorded_table_backup(db, conn, datasource.db_type, backup)
        raise FormFillError(t("form_fill.writeback_backup_failed", error=exc)) from exc
    finally:
        if conn:
            conn.close()

    writeback_preview["backup"] = {
        "backup_version_no": backup.version_no,
        "backup_table_name": backup.table_name,
        "record_count": backup.record_count,
        "writeback_batch_no": writeback_batch_no,
    }
    writeback_preview["next_step"] = "manual_confirm_writeback"
    audit = _submission_period_audit_payload(
        _get_task_for_submission(db, row),
        row,
        stage="writeback_backup",
    )
    writeback_preview["period_audit"] = audit
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.writeback_batch_no = writeback_batch_no
    row.diff_json = _json_dumps(diff)
    row.updated_by = _username(user)
    row.updated_at = _now_bjt()
    return row


def execute_submission_writeback(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    row = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")
    if row.status != "approved":
        raise FormFillError(t("form_fill.writeback_execute_need_approved"))
    diff = _json_loads(row.diff_json, {})
    writeback_preview = diff.get("writeback_preview") if isinstance(diff, dict) else None
    if not isinstance(writeback_preview, dict) or not writeback_preview.get("can_writeback"):
        raise FormFillError(t("form_fill.writeback_preview_passed_required"))
    backup_info = writeback_preview.get("backup")
    if not isinstance(backup_info, dict) or not backup_info.get("backup_version_no"):
        raise FormFillError(t("form_fill.writeback_backup_required"))

    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id,
        TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if datasource is None:
        raise FormFillError(t("form_fill.datasource_not_found_or_disabled"), 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id,
        FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()

    data = _json_loads(row.data_json, {})
    operation_type = writeback_preview.get("operation_type")
    writeback_batch_no = row.writeback_batch_no or backup_info.get("writeback_batch_no") or generate_batch_no("FFWB")
    started_at = _now_bjt()
    conn = None
    try:
        conn = _open_connection(datasource, table_config, decrypt_password(datasource.password_encrypted))
        cur = conn.cursor()
        table_qt = qualified_table(datasource.db_type, table_config.table_name, table_config.schema_name)
        if operation_type == "insert_candidate":
            result = _execute_form_insert(
                cur,
                db_type=datasource.db_type,
                table_qt=table_qt,
                fields=fields,
                data=data,
                writeback_preview=writeback_preview,
            )
            inserted_count = 1
            updated_count = 0
        elif operation_type == "update_candidate":
            result = _execute_form_update(
                cur,
                db_type=datasource.db_type,
                table_qt=table_qt,
                data=data,
                writeback_preview=writeback_preview,
            )
            inserted_count = 0
            updated_count = 1
        else:
            raise FormFillError(t("form_fill.writeback_preview_not_executable"))
        conn.commit()
    except FormFillError:
        if conn:
            conn.rollback()
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        raise FormFillError(t("form_fill.writeback_execute_failed", error=exc)) from exc
    finally:
        if conn:
            conn.close()

    finished_at = _now_bjt()
    task = _get_task_for_submission(db, row)
    audit = _submission_period_audit_payload(
        task,
        row,
        stage="writeback_execute",
    )
    period_note = ""
    if audit.get("is_backfill"):
        period_note = f"（补填周期：{audit.get('submission_period_label') or '-'}）"
    record_writeback_activity(
        db,
        table_config,
        writeback_batch_no=writeback_batch_no,
        backup_version_no=str(backup_info.get("backup_version_no")),
        total_row_count=1,
        success_row_count=1,
        failed_row_count=0,
        inserted_row_count=inserted_count,
        updated_row_count=updated_count,
        status="success",
        message=f"填报回写成功 1 行：提交 {row.submission_code}，任务 {task.task_name}{period_note}",
        failed_details=[],
        change_logs=result["change_logs"],
        operator_user=_username(user),
        started_at=started_at,
        finished_at=finished_at,
        operation_module="填报管理",
        operation_type="执行填报回写",
        operation_message=f"填报回写 {writeback_batch_no}，提交 {row.submission_code}，备份 {backup_info.get('backup_version_no')}{period_note}",
        notification_title="填报回写完成",
        notification_message=(
            f"填报【{form.form_name}】已回写到【{table_config.table_alias or table_config.table_name}】{period_note}"
        ),
    )
    writeback_preview["will_write"] = True
    writeback_preview["period_audit"] = audit
    writeback_preview["executed"] = {
        "status": "success",
        "operation_type": operation_type,
        "writeback_batch_no": writeback_batch_no,
        "backup_version_no": backup_info.get("backup_version_no"),
        "inserted_row_count": inserted_count,
        "updated_row_count": updated_count,
        "finished_at": finished_at.isoformat(),
        "period_audit": audit,
    }
    diff["period_audit"] = audit
    diff["writeback_preview"] = writeback_preview
    row.status = "written_back"
    row.writeback_batch_no = writeback_batch_no
    row.diff_json = _json_dumps(diff)
    row.updated_by = _username(user)
    row.updated_at = finished_at
    _sync_assignee_on_submission(db, task, row, new_status="written_back")
    return row


def _same_value(current: Any, recorded: Any) -> bool:
    """比较业务表当前值 与 回写时记录的 new_value(FieldChangeLog 存的是字符串/None)。"""
    cur = None if current is None else str(current)
    rec = None if recorded is None else str(recorded)
    if (cur is None or cur == "") and (rec is None or rec == ""):
        return True
    return cur == rec


def undo_submission_writeback(
    db: Session,
    *,
    user: UserAccount,
    submission_id: int,
) -> FormSubmission:
    """撤销单次填报回写:按 FieldChangeLog 把改过的行还原到回写前
    (update→还原 old_value;insert→删除该行)。本次回写后又被改动的行会跳过,
    避免覆盖他人改动。撤销本身记一条反向 WritebackLog 以便追溯。"""
    row = get_form_submission(db, user=user, submission_id=submission_id)
    _ensure_folder_action(db, user, row.project_id, row.folder_id, "writeback")
    if row.status != "written_back":
        raise FormFillError(t("form_fill.undo_need_written_back"))
    batch_no = row.writeback_batch_no
    if not batch_no:
        raise FormFillError(t("form_fill.undo_no_batch"))
    wb = (
        db.query(WritebackLog)
        .filter(WritebackLog.writeback_batch_no == batch_no)
        .order_by(WritebackLog.id.desc())
        .first()
    )
    if wb is None:
        raise FormFillError(t("form_fill.undo_log_not_found"))
    changes = db.query(FieldChangeLog).filter(FieldChangeLog.writeback_log_id == wb.id).all()
    if not changes:
        raise FormFillError(t("form_fill.undo_no_changes"))

    form = db.query(ProjectForm).filter(ProjectForm.id == row.form_id, ProjectForm.is_deleted == 0).first()
    if form is None:
        raise FormFillError(t("form_fill.form_not_found"), 404)
    table_config = db.query(TableConfig).filter(
        TableConfig.id == form.table_config_id, TableConfig.is_deleted == 0,
    ).first()
    if table_config is None:
        raise FormFillError(t("form_fill.table_not_found"), 404)
    datasource = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == table_config.datasource_id,
        DatasourceConfig.is_deleted == 0,
        DatasourceConfig.status == "enabled",
    ).first()
    if datasource is None:
        raise FormFillError(t("form_fill.datasource_not_found_or_disabled"), 404)
    fields = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == table_config.id, FieldConfig.is_deleted == 0,
    ).order_by(FieldConfig.field_order_no.asc()).all()

    pk_fields = _primary_key_fields(table_config, fields)
    db_type = datasource.db_type
    groups: dict[str, list[FieldChangeLog]] = {}
    for c in changes:
        groups.setdefault(c.row_pk_value or "", []).append(c)

    started_at = _now_bjt()
    reverted_logs: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    reverted_rows = 0
    deleted_rows = 0
    conn = None
    try:
        conn = _open_connection(datasource, table_config, decrypt_password(datasource.password_encrypted))
        cur = conn.cursor()
        table_qt = qualified_table(db_type, table_config.table_name, table_config.schema_name)
        ph = placeholder(db_type)
        for pk_value, items in groups.items():
            parts = pk_value.split("|") if pk_value else []
            if not pk_fields or not pk_value or pk_value == "auto" or len(parts) != len(pk_fields):
                skipped.append({"row_pk_value": pk_value, "reason": "主键缺失或自增未记录,无法精确撤销"})
                continue
            where_sql = " AND ".join(f"{quote_col(db_type, f)} = {ph}" for f in pk_fields)
            if items[0].change_type == "insert":
                exec_sql(cur, db_type, f"DELETE FROM {table_qt} WHERE {where_sql}", parts)
                deleted_rows += 1
                reverted_logs.extend({
                    "row_pk_value": pk_value, "field_name": c.field_name,
                    "old_value": c.new_value, "new_value": None, "change_type": "delete",
                } for c in items)
            else:
                sel_cols = ", ".join(quote_col(db_type, c.field_name) for c in items)
                exec_sql(cur, db_type, f"SELECT {sel_cols} FROM {table_qt} WHERE {where_sql}", parts)
                cur_row = cur.fetchone()
                if cur_row is None:
                    skipped.append({"row_pk_value": pk_value, "reason": "目标行已不存在"})
                    continue
                conflict = next(
                    (c.field_name for idx, c in enumerate(items) if not _same_value(cur_row[idx], c.new_value)),
                    None,
                )
                if conflict is not None:
                    skipped.append({"row_pk_value": pk_value, "reason": f"该行在本次回写后又被改动(字段 {conflict}),已跳过"})
                    continue
                set_sql = ", ".join(f"{quote_col(db_type, c.field_name)} = {ph}" for c in items)
                exec_sql(cur, db_type, f"UPDATE {table_qt} SET {set_sql} WHERE {where_sql}", [c.old_value for c in items] + parts)
                reverted_rows += 1
                reverted_logs.extend({
                    "row_pk_value": pk_value, "field_name": c.field_name,
                    "old_value": c.new_value, "new_value": c.old_value, "change_type": "update",
                } for c in items)
        conn.commit()
    except FormFillError:
        if conn:
            conn.rollback()
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        raise FormFillError(t("form_fill.undo_failed", error=exc)) from exc
    finally:
        if conn:
            conn.close()

    finished_at = _now_bjt()
    undo_batch = generate_batch_no("FFUNDO")
    record_writeback_activity(
        db,
        table_config,
        writeback_batch_no=undo_batch,
        backup_version_no="",
        total_row_count=len(groups),
        success_row_count=reverted_rows + deleted_rows,
        failed_row_count=0,
        updated_row_count=reverted_rows,
        deleted_row_count=deleted_rows,
        skipped_row_count=len(skipped),
        status="success" if not skipped else "partial",
        message=f"撤销填报回写:还原 {reverted_rows} 行 / 删除 {deleted_rows} 行 / 跳过 {len(skipped)}(原批次 {batch_no},提交 {row.submission_code})",
        change_logs=reverted_logs,
        operator_user=_username(user),
        started_at=started_at,
        finished_at=finished_at,
        operation_module="填报管理",
        operation_type="撤销填报回写",
        operation_message=f"撤销回写 原批次={batch_no} 提交={row.submission_code} 还原{reverted_rows}/删除{deleted_rows}/跳过{len(skipped)}",
    )

    diff = _json_loads(row.diff_json, {})
    diff["undo"] = {
        "undo_batch_no": undo_batch,
        "original_batch_no": batch_no,
        "reverted_rows": reverted_rows,
        "deleted_rows": deleted_rows,
        "skipped": skipped,
        "at": finished_at.isoformat(),
    }
    row.status = "approved"
    row.diff_json = _json_dumps(diff)
    row.updated_by = _username(user)
    row.updated_at = finished_at
    return row


def _build_writeback_preview(
    *,
    table_config: TableConfig,
    fields: list[FieldConfig],
    schema: dict[str, Any],
    data: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    primary_key_fields = _primary_key_fields(table_config, fields)
    field_map = {field.field_name: field for field in fields}
    missing_pk_fields = [field for field in primary_key_fields if _is_empty(data.get(field))]
    auto_generated_pk_fields = [
        name for name in missing_pk_fields
        if name in field_map and (not bool(field_map[name].is_editable) or bool(field_map[name].is_system_field))
    ]
    blocking_missing_pk_fields = [name for name in missing_pk_fields if name not in auto_generated_pk_fields]
    schema_field_names = {str(field.get("field_name")) for field in _schema_fields(schema) if field.get("field_name")}
    writable_fields: list[dict[str, Any]] = []
    identity_fields: list[dict[str, Any]] = []
    readonly_fields: list[str] = []
    unknown_fields: list[str] = []
    for name, value in data.items():
        field = field_map.get(name)
        if field is None:
            unknown_fields.append(name)
            continue
        if not schema_field_names or name in schema_field_names:
            if name in primary_key_fields:
                identity_fields.append({
                    "field_name": name,
                    "field_alias": field.field_alias or name,
                    "value": value,
                })
                continue
            if bool(field.is_editable) and not bool(field.is_system_field):
                writable_fields.append({
                    "field_name": name,
                    "field_alias": field.field_alias or name,
                    "value": value,
                    "primary_key": name in primary_key_fields,
                })
            else:
                readonly_fields.append(name)
    can_writeback = (
        bool(table_config.allow_import_writeback)
        and validation.get("valid", False)
        and not blocking_missing_pk_fields
        and bool(writable_fields)
    )
    if blocking_missing_pk_fields:
        operation_type = "needs_primary_key"
        risk_level = "high"
    elif not table_config.allow_import_writeback:
        operation_type = "writeback_disabled"
        risk_level = "high"
    elif not writable_fields:
        operation_type = "no_writable_fields"
        risk_level = "medium"
    elif auto_generated_pk_fields:
        operation_type = "insert_candidate"
        risk_level = "medium"
    else:
        operation_type = "update_candidate"
        risk_level = "medium"
    return {
        "mode": "writeback_preflight",
        "will_write": False,
        "can_writeback": can_writeback,
        "operation_type": operation_type,
        "risk_level": risk_level,
        "target": {
            "table_config_id": table_config.id,
            "table_name": table_config.table_name,
            "table_alias": table_config.table_alias,
            "primary_key_fields": primary_key_fields,
        },
        "summary": {
            "submitted_field_count": len([value for value in data.values() if not _is_empty(value)]),
            "writable_field_count": len(writable_fields),
            "missing_primary_key_count": len(blocking_missing_pk_fields),
            "auto_generated_primary_key_count": len(auto_generated_pk_fields),
            "readonly_field_count": len(readonly_fields),
            "unknown_field_count": len(unknown_fields),
            "requires_backup": True,
            "requires_audit": True,
            "requires_manual_confirm": True,
        },
        "identity_fields": identity_fields,
        "missing_primary_key_fields": blocking_missing_pk_fields,
        "auto_generated_primary_key_fields": auto_generated_pk_fields,
        "writable_fields": writable_fields,
        "readonly_fields": readonly_fields,
        "unknown_fields": unknown_fields,
        "next_step": "preview_then_backup_then_writeback",
    }


def _primary_key_fields(table_config: TableConfig, fields: list[FieldConfig]) -> list[str]:
    configured = [field.strip() for field in (table_config.primary_key_fields or "").split(",") if field.strip()]
    if configured:
        return configured
    return [field.field_name for field in fields if bool(field.is_primary_key)]


def _execute_form_insert(
    cur,
    *,
    db_type: str,
    table_qt: str,
    fields: list[FieldConfig],
    data: dict[str, Any],
    writeback_preview: dict[str, Any],
) -> dict[str, Any]:
    auto_pk_fields = set(writeback_preview.get("auto_generated_primary_key_fields") or [])
    field_order = [field.field_name for field in fields]
    writable_names = {item.get("field_name") for item in writeback_preview.get("writable_fields") or []}
    identity_names = {
        item.get("field_name")
        for item in writeback_preview.get("identity_fields") or []
        if item.get("field_name") not in auto_pk_fields
    }
    insert_names = [
        name for name in field_order
        if name in data and name not in auto_pk_fields and (name in writable_names or name in identity_names)
    ]
    if not insert_names:
        raise FormFillError(t("form_fill.writeback_no_insert_fields"))
    values = [_clean_write_value(data.get(name)) for name in insert_names]
    col_sql = ", ".join(quote_col(db_type, name) for name in insert_names)
    ph_sql = ", ".join([placeholder(db_type)] * len(insert_names))
    exec_sql(cur, db_type, f"INSERT INTO {table_qt} ({col_sql}) VALUES ({ph_sql})", values)
    pk_key = "|".join(str(data.get(item.get("field_name"), "") or "") for item in writeback_preview.get("identity_fields") or []) or "auto"
    return {"change_logs": _build_form_change_logs(insert_names, [None] * len(insert_names), values, pk_key, "insert")}


def _execute_form_update(
    cur,
    *,
    db_type: str,
    table_qt: str,
    data: dict[str, Any],
    writeback_preview: dict[str, Any],
) -> dict[str, Any]:
    writable_names = [item.get("field_name") for item in writeback_preview.get("writable_fields") or [] if item.get("field_name")]
    identity_values = {
        item.get("field_name"): item.get("value")
        for item in writeback_preview.get("identity_fields") or []
        if item.get("field_name")
    }
    if not writable_names:
        raise FormFillError(t("form_fill.writeback_no_update_fields"))
    if not identity_values:
        raise FormFillError(t("form_fill.writeback_missing_pk"))
    ph = placeholder(db_type)
    where_parts = []
    where_params = []
    pk_key_parts = []
    for name, value in identity_values.items():
        where_parts.append(f"{quote_col(db_type, name)} = {ph}")
        where_params.append(value)
        pk_key_parts.append(str(value))
    where_sql = " AND ".join(where_parts)
    old_cols_sql = ", ".join(quote_col(db_type, name) for name in writable_names)
    exec_sql(cur, db_type, f"SELECT {old_cols_sql} FROM {table_qt} WHERE {where_sql}", where_params)
    old_row = cur.fetchone()
    if old_row is None:
        raise FormFillError(t("form_fill.writeback_record_not_found"))
    set_sql = ", ".join(f"{quote_col(db_type, name)} = {ph}" for name in writable_names)
    values = [_clean_write_value(data.get(name)) for name in writable_names]
    exec_sql(cur, db_type, f"UPDATE {table_qt} SET {set_sql} WHERE {where_sql}", values + where_params)
    old_values = [old_row[idx] for idx in range(len(writable_names))]
    return {
        "change_logs": _build_form_change_logs(
            writable_names,
            old_values,
            values,
            "|".join(pk_key_parts),
            "update",
        )
    }


def _clean_write_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped != "" else None
    return value


def _build_form_change_logs(
    field_names: list[str],
    old_values: list[Any],
    new_values: list[Any],
    pk_key: str,
    change_type: str,
) -> list[dict[str, Any]]:
    logs = []
    for idx, field_name in enumerate(field_names):
        old_value = old_values[idx] if idx < len(old_values) else None
        new_value = new_values[idx] if idx < len(new_values) else None
        if change_type == "update" and str(old_value) == str(new_value):
            continue
        logs.append({
            "row_pk_value": pk_key,
            "field_name": field_name,
            "old_value": None if old_value is None else str(old_value),
            "new_value": None if new_value is None else str(new_value),
            "change_type": change_type,
        })
    return logs
