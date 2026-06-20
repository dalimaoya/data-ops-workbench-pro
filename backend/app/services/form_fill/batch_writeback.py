"""P5-2 (gated, Stage C): multi-row / batch fill writeback.

execute_batch_writeback writes a FormSubmissionBatch + its FormSubmissionRows back to
the single managed table. It REUSES the single-row machinery unchanged
(_build_writeback_preview / _execute_form_insert / _execute_form_update / table_backup /
record_writeback_activity) and NEVER touches the single-row path
(execute_submission_writeback). Gated: only reached when form.multi_row_enabled == 1.

Two transaction domains:
  - business conn (remote managed DB): manual commit/rollback/close.
  - platform db (SQLAlchemy session): batch/row/writeback_log/field_change_log/backup;
    committed once at the very end (online_write_ops style).

partial_policy:
  - all_or_nothing: row writes accumulate in ONE uncommitted business txn; any row
    failure -> rollback the whole batch (single clean rollback), drop the backup copy,
    rollback the platform session, raise.
  - allow_partial: commit per successful row; a failed row rolls back only itself,
    is marked row_status=failed + error_message, and the batch continues.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.i18n import t
from app.models import (
    DatasourceConfig,
    FieldConfig,
    FormSubmissionBatch,
    FormSubmissionRow,
    ProjectForm,
    TableConfig,
)
from app.services.db_ops import exec_sql, qualified_table, quote_col
from app.services.data_read import _is_integer_type
from app.services.online_write_ops import _open_connection
from app.services.table_backup import (
    cleanup_unrecorded_table_backup,
    create_table_backup,
    generate_batch_no,
)
from app.services.writeback_recording import record_writeback_activity

from ._common import FormFillError, _is_empty, _json_loads, _now_bjt
from .writeback import _build_writeback_preview, _execute_form_insert, _execute_form_update, _primary_key_fields


# ── S1: per-row pure logic (preview build -> executor dispatch -> audit anchor) ──

def _coerce_operation_type_for_batch(preview: dict, row: FormSubmissionRow) -> dict:
    """Override _build_writeback_preview's PK-emptiness heuristic with the batch rule:
    row_pk_value null => insert, else update (row.operation_type wins if set)."""
    desired = row.operation_type or ("update" if row.row_pk_value not in (None, "") else "insert")
    preview["operation_type"] = "insert_candidate" if desired == "insert" else "update_candidate"
    return preview


def _resolve_insert_pk(cur, preview: dict, data: dict, row: FormSubmissionRow) -> str:
    """field_change_log.row_pk_value is NOT NULL — for an insert with a DB-generated PK the
    executor returns 'auto', so backfill the real pk (explicit values / cursor.lastrowid /
    row_uid placeholder). Must be read right after the INSERT, before the next row."""
    idents = preview.get("identity_fields") or []
    explicit = "|".join(str(data.get(i["field_name"], "") or "") for i in idents)
    if explicit.strip("|"):
        return explicit
    last = getattr(cur, "lastrowid", None)
    return str(last) if last else f"row_uid:{row.row_uid}"


def _single_integer_pk(table_config: TableConfig, fields: list[FieldConfig]) -> str | None:
    """Return the field_name of a single-column integer primary key, else None
    (composite or non-integer PKs are not auto-assigned — the filler must supply them)."""
    pks = _primary_key_fields(table_config, fields)
    if len(pks) != 1:
        return None
    pk_field = next((f for f in fields if f.field_name == pks[0]), None)
    if not pk_field or not _is_integer_type(pk_field.db_data_type):
        return None
    return pks[0]


def _build_pk_allocator(cur, *, db_type: str, table_qt: str, table_config: TableConfig,
                        fields: list[FieldConfig], rows: list[FormSubmissionRow]) -> dict | None:
    """For a single integer PK, seed an in-memory counter at MAX(pk) so new (insert) rows
    that leave the PK blank get MAX+1, MAX+2 … assigned sequentially during writeback.
    Returns None when there is no integer PK or no insert row needs one (e.g. all updates,
    or the filler supplied PK values), so existing DB-auto-increment behavior is untouched."""
    pk_field = _single_integer_pk(table_config, fields)
    if not pk_field:
        return None
    needs = any(
        row.row_pk_value in (None, "") and _is_empty(_json_loads(row.data_json, {}).get(pk_field))
        for row in rows
    )
    if not needs:
        return None
    exec_sql(cur, db_type, f"SELECT MAX({quote_col(db_type, pk_field)}) FROM {table_qt}", [])
    found = cur.fetchone()
    seed = int(found[0]) if found and found[0] is not None else 0
    return {"field": pk_field, "next": seed}


def _run_one_row(cur, *, db_type: str, table_qt: str, fields: list[FieldConfig],
                 table_config: TableConfig, schema: dict, row: FormSubmissionRow,
                 pk_alloc: dict | None = None) -> dict:
    """Execute one row: build preview -> dispatch insert/update -> inject submission_row_id
    audit anchor + backfill row_pk_value. Does NOT swallow exceptions — the caller decides
    per partial_policy. Returns {change_logs, kind, new_pk}."""
    data = _json_loads(row.data_json, {})
    # 数字递增主键自动分配:新增行(row_pk_value 空=insert)且单列整数主键留空时,
    # 平台顺序分配 MAX+1,使其无论该列是否真·AUTO_INCREMENT 都能插入。
    if pk_alloc and row.row_pk_value in (None, "") and _is_empty(data.get(pk_alloc["field"])):
        pk_alloc["next"] += 1
        data[pk_alloc["field"]] = str(pk_alloc["next"])
    validation = _json_loads(row.validation_result_json, {"valid": True})
    preview = _build_writeback_preview(
        table_config=table_config, fields=fields, schema=schema, data=data, validation=validation,
    )
    preview = _coerce_operation_type_for_batch(preview, row)

    if preview["operation_type"] == "insert_candidate":
        result = _execute_form_insert(cur, db_type=db_type, table_qt=table_qt,
                                      fields=fields, data=data, writeback_preview=preview)
        kind = "insert"
        new_pk = _resolve_insert_pk(cur, preview, data, row)
    else:
        result = _execute_form_update(cur, db_type=db_type, table_qt=table_qt,
                                      data=data, writeback_preview=preview)
        kind = "update"
        new_pk = (next((c["row_pk_value"] for c in result["change_logs"]), None)
                  or row.row_pk_value or f"row_uid:{row.row_uid}")

    for cl in result["change_logs"]:
        cl["submission_row_id"] = row.id  # audit anchor (threaded by record_writeback_activity)
        if not cl.get("row_pk_value") or cl["row_pk_value"] == "auto":
            cl["row_pk_value"] = new_pk
    return {"change_logs": result["change_logs"], "kind": kind, "new_pk": new_pk}


# ── S2/S3/S4: batch control layer ──

def execute_batch_writeback(
    db: Session,
    *,
    batch: FormSubmissionBatch,
    rows: list[FormSubmissionRow],
    form: ProjectForm,
    table_config: TableConfig,
    datasource: DatasourceConfig,
    datasource_password: str,
    fields: list[FieldConfig],
    schema: dict,
    operator_user: str,
) -> FormSubmissionBatch:
    """Write a batch back to the managed table. Mutates and returns `batch` (+ its rows).
    Reuses the single-row executors; the single-row path is never touched."""
    wb_batch = batch.writeback_batch_no or generate_batch_no("FFBWB")
    bk_batch = batch.backup_version_no or generate_batch_no("BK")
    started_at = _now_bjt()
    db_type = datasource.db_type
    policy = batch.partial_policy or "all_or_nothing"
    conn = None
    backup = None
    business_committed = False

    success = fail = inserted = updated = 0
    failed_details: list[dict] = []
    change_logs: list[dict] = []

    try:
        conn = _open_connection(datasource, table_config, datasource_password)
        cur = conn.cursor()
        table_qt = qualified_table(db_type, table_config.table_name, table_config.schema_name)

        # one backup at batch start, tied to the batch
        backup = create_table_backup(
            db, conn, cur, db_type, table_config, table_qt,
            "triggered_by_form_batch_writeback", operator_user,
            related_writeback_batch_no=wb_batch, backup_version_no=bk_batch,
            started_at=started_at, remark=f"批量填报回写前备份 batch={batch.batch_code}",
        )

        # Execute the business writes in the loop, but DEFER all platform-side row
        # bookkeeping (row_pk_value/operation_type/row_status/writeback_log_id) to AFTER
        # record_writeback_activity. Mutating the ORM rows mid-loop is unsafe: reading the
        # next (expired) row autoflushes the prior row's change, which the record path's
        # internal connection churn can then roll back, leaving SQLAlchemy believing the
        # value is already persisted (so it is never re-written). outcomes carries the
        # per-row result forward; the rows are touched once, just before db.commit().
        # seed numeric-PK auto-assignment once, on the same cursor/txn as the inserts
        pk_alloc = _build_pk_allocator(cur, db_type=db_type, table_qt=table_qt,
                                       table_config=table_config, fields=fields, rows=rows)

        outcomes: list[tuple] = []  # (row, ok, kind, new_pk, error)
        for row in rows:
            if policy == "allow_partial":
                try:
                    res = _run_one_row(cur, db_type=db_type, table_qt=table_qt, fields=fields,
                                       table_config=table_config, schema=schema, row=row, pk_alloc=pk_alloc)
                    conn.commit()  # each successful row is its own committed business txn
                except Exception as exc:
                    conn.rollback()  # roll back ONLY this row's uncommitted write
                    fail += 1
                    outcomes.append((row, False, None, None, str(exc)[:1000]))
                    failed_details.append({"row_no": row.row_no, "row_uid": row.row_uid, "error": str(exc)})
                    continue
            else:  # all_or_nothing — no commit inside the loop; first failure aborts the batch
                res = _run_one_row(cur, db_type=db_type, table_qt=table_qt, fields=fields,
                                   table_config=table_config, schema=schema, row=row, pk_alloc=pk_alloc)

            change_logs.extend(res["change_logs"])
            if res["kind"] == "insert":
                inserted += 1
            else:
                updated += 1
            success += 1
            outcomes.append((row, True, res["kind"], res["new_pk"], None))

        if policy != "allow_partial":
            conn.commit()  # commit the whole batch in one txn
        business_committed = True
        finished_at = _now_bjt()

        # one WritebackLog for the batch; change_logs already carry submission_row_id
        status = "success" if fail == 0 else ("failed" if success == 0 else "partial")
        wl = record_writeback_activity(
            db, table_config,
            writeback_batch_no=wb_batch, backup_version_no=str(bk_batch),
            total_row_count=len(rows), success_row_count=success, failed_row_count=fail,
            inserted_row_count=inserted, updated_row_count=updated,
            status=status, message=f"批量填报回写：成功 {success} 行，失败 {fail} 行",
            failed_details=failed_details, change_logs=change_logs,
            operator_user=operator_user, started_at=started_at, finished_at=finished_at,
            operation_module="填报管理", operation_type="执行批量填报回写",
            operation_message=f"批量回写 {wb_batch} batch={batch.batch_code} 成功 {success}/{len(rows)} 备份 {bk_batch}",
            notification_title="批量填报回写完成",
            notification_message=(
                f"批量填报【{form.form_name}】回写到"
                f"【{table_config.table_alias or table_config.table_name}】成功 {success} 行"
                + (f"，失败 {fail} 行" if fail else "")
            ),
        )

        # apply deferred per-row bookkeeping once, right before the platform commit
        for row, ok, kind, new_pk, error in outcomes:
            row.writeback_log_id = wl.id
            if ok:
                row.row_status = "written_back"
                row.error_message = None
                if kind == "insert":
                    row.row_pk_value = new_pk
                    row.operation_type = row.operation_type or "insert"
                else:
                    row.operation_type = row.operation_type or "update"
            else:
                row.row_status = "failed"
                row.error_message = error

        batch.writeback_batch_no = wb_batch
        batch.backup_version_no = bk_batch
        batch.row_written_back = success
        batch.row_failed = fail
        batch.status = (
            "written_back" if fail == 0
            else ("failed" if success == 0 else "partially_written_back")
        )

        db.commit()
        return batch

    except FormFillError:
        if conn:
            conn.rollback()
        if conn is not None and backup is not None and not business_committed:
            cleanup_unrecorded_table_backup(db, conn, db_type, backup)
        db.rollback()
        raise
    except Exception as exc:
        if conn:
            conn.rollback()
        if conn is not None and backup is not None and not business_committed:
            cleanup_unrecorded_table_backup(db, conn, db_type, backup)
        db.rollback()
        raise FormFillError(t("form_fill.batch_writeback_execute_failed", error=str(exc))) from exc
    finally:
        if conn:
            conn.close()
