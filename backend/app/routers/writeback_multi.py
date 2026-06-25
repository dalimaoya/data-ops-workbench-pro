"""Multi-table writeback confirmation — POST /api/writeback/multi-confirm"""

import json
import os
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db, DATA_DIR
from app.models import (
    TableConfig, FieldConfig, DatasourceConfig,
    _now_bjt,
)
from app.utils.crypto import decrypt_password
from app.utils.remote_db import _connect, ssh_config_from_ds
from app.utils.auth import require_role
from app.models import UserAccount
from app.i18n import t
from app.services.db_ops import (
    cast_to_text as _cast_to_text,
    exec_sql as _exec,
    placeholder as _placeholder,
    qualified_table as _qualified_table,
    quote_col as _quote_col,
)
from app.services.table_backup import (
    create_table_backup,
    generate_batch_no,
    prune_table_backups,
)
from app.services.writeback_recording import record_writeback_activity
from app.services.maintenance_lookup import MaintenanceLookupError, get_table_config

router = APIRouter(prefix="/api/writeback", tags=["Writeback Multi"])

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


# ── Schemas ──

class TableConfirmation(BaseModel):
    table_id: int
    confirmed: bool


class MultiConfirmRequest(BaseModel):
    session_id: str
    confirmations: List[TableConfirmation]


# ── Helpers ──


def _writeback_single_table(
    db: Session, table_id: int, changes: list[dict],
    parsed_rule: dict, user, explanation: str,
) -> dict:
    """Execute writeback for a single table: backup → update → log."""
    try:
        tc = get_table_config(db, table_id, user, action="writeback")
    except MaintenanceLookupError:
        return {"table_id": table_id, "status": "error", "error": t("writeback_multi.table_not_found")}

    ds = db.query(DatasourceConfig).filter(
        DatasourceConfig.id == tc.datasource_id,
        DatasourceConfig.is_deleted == 0,
    ).first()
    if not ds:
        return {"table_id": table_id, "status": "error", "error": t("writeback_multi.datasource_not_found")}

    fields = (
        db.query(FieldConfig)
        .filter(FieldConfig.table_config_id == tc.id, FieldConfig.is_deleted == 0)
        .order_by(FieldConfig.field_order_no)
        .all()
    )
    pk_fields_list = [p.strip() for p in tc.primary_key_fields.split(",")]

    pwd = decrypt_password(ds.password_encrypted)
    wb_batch = generate_batch_no("WBMULTI")
    started_at = _now_bjt()

    conn = _connect(
        ds.db_type, ds.host, ds.port, ds.username, pwd,
        tc.db_name, tc.schema_name, ds.charset, ds.connect_timeout_seconds or 10,
        ssh=ssh_config_from_ds(ds),
    )
    try:
        cur = conn.cursor()
        qt = _qualified_table(ds.db_type, tc.table_name, tc.schema_name)
        ph = _placeholder(ds.db_type)

        backup = create_table_backup(
            db,
            conn,
            cur,
            ds.db_type,
            tc,
            qt,
            "triggered_by_writeback",
            user.username if user else "system",
            related_writeback_batch_no=wb_batch,
            started_at=started_at,
        )
        bk_batch = backup.version_no
        backup_table_name = backup.table_name
        prune_table_backups(db, conn, cur, ds.db_type, tc)

        # Step 2: Execute UPDATEs
        success_count = 0
        fail_count = 0
        failed_details = []
        change_logs_data = []

        # Group changes by pk_value
        changes_by_pk: dict[str, list[dict]] = {}
        for c in changes:
            pk = c["pk_value"]
            if pk not in changes_by_pk:
                changes_by_pk[pk] = []
            changes_by_pk[pk].append(c)

        for pk_key, row_changes in changes_by_pk.items():
            set_parts = []
            set_params = []
            for c in row_changes:
                fn = c["field"]
                set_parts.append(f"{_quote_col(ds.db_type, fn)} = {ph}")
                set_params.append(c["new_value"])

            # WHERE from PK
            where_parts = []
            where_params = []
            pk_vals = pk_key.split("|")
            for i, pkf in enumerate(pk_fields_list):
                pk_val = pk_vals[i] if i < len(pk_vals) else ""
                where_parts.append(f"{_cast_to_text(ds.db_type, _quote_col(ds.db_type, pkf))} = {ph}")
                where_params.append(pk_val)

            update_sql = f"UPDATE {qt} SET {', '.join(set_parts)} WHERE {' AND '.join(where_parts)}"
            try:
                _exec(cur, ds.db_type, update_sql, set_params + where_params)
                success_count += 1
                for c in row_changes:
                    change_logs_data.append({
                        "row_pk_value": pk_key,
                        "field_name": c["field"],
                        "old_value": c.get("old_value"),
                        "new_value": c["new_value"],
                        "change_type": "update",
                    })
            except Exception as e:
                fail_count += 1
                failed_details.append({
                    "pk_key": pk_key,
                    "error": str(e),
                })

        conn.commit()
        finished_at = _now_bjt()
        wb_status = "success" if fail_count == 0 else ("failed" if success_count == 0 else "partial")

        record_writeback_activity(
            db,
            tc,
            writeback_batch_no=wb_batch,
            backup_version_no=bk_batch,
            total_row_count=len(changes_by_pk),
            success_row_count=success_count,
            failed_row_count=fail_count,
            updated_row_count=success_count,
            status=wb_status,
            message=f"多表批量修改：更新 {success_count}，失败 {fail_count}",
            failed_details=failed_details,
            change_logs=change_logs_data,
            operator_user=user.username if user else "system",
            started_at=started_at,
            finished_at=finished_at,
            operation_module="AI批量修改",
            operation_type="多表回写",
            operation_message=f"多表回写 {wb_batch}，更新 {success_count}，失败 {fail_count}，备份 {bk_batch}",
            notification_title="多表回写%s" % ("成功" if wb_status == "success" else "完成"),
            notification_message="表「%s」多表回写 %s，更新 %d，失败 %d" % (
                tc.table_alias or tc.table_name,
                wb_batch,
                success_count,
                fail_count,
            ),
            notification_url="/log-center",
        )

        db.commit()

        return {
            "table_id": table_id,
            "table_name": tc.table_alias or tc.table_name,
            "status": wb_status,
            "updated": success_count,
            "failed": fail_count,
            "backup_table": backup_table_name,
            "writeback_batch_no": wb_batch,
            "error": None,
        }

    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return {
            "table_id": table_id,
            "table_name": tc.table_alias or tc.table_name if tc else "未知",
            "status": "error",
            "updated": 0,
            "failed": 0,
            "error": str(e),
        }
    finally:
        conn.close()


# ── API Endpoint ──

@router.post("/multi-confirm")
async def multi_confirm(
    body: MultiConfirmRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """Confirm and execute writeback for multiple tables sequentially."""
    # Load preview data
    preview_file = os.path.join(UPLOAD_DIR, f"multi_preview_{body.session_id}.json")
    if not os.path.isfile(preview_file):
        raise HTTPException(404, t("writeback_multi.preview_not_found"))

    with open(preview_file, "r", encoding="utf-8") as f:
        preview_data = json.load(f)

    # Build map of confirmed table_ids
    confirmed_ids = {c.table_id for c in body.confirmations if c.confirmed}
    if not confirmed_ids:
        raise HTTPException(400, t("writeback_multi.no_confirm"))

    # Build table data map from preview
    table_data_map = {}
    for t in preview_data.get("tables", []):
        if t["table_id"] in confirmed_ids and t.get("status") == "has_changes":
            table_data_map[t["table_id"]] = t

    if not table_data_map:
        raise HTTPException(400, t("writeback_multi.no_changes"))

    # Execute writeback sequentially
    results = []
    success_count = 0
    fail_count = 0
    stopped = False

    for tid in confirmed_ids:
        if stopped:
            results.append({
                "table_id": tid,
                "table_name": table_data_map.get(tid, {}).get("table_name", "未知"),
                "status": "skipped",
                "error": t("writeback_multi.skipped_prev_fail"),
            })
            continue

        tdata = table_data_map.get(tid)
        if not tdata:
            results.append({
                "table_id": tid,
                "table_name": "未知",
                "status": "skipped",
                "error": t("writeback_multi.skipped_no_data"),
            })
            continue

        result = _writeback_single_table(
            db, tid, tdata["changes"],
            tdata.get("parsed_rule", {}), user,
            tdata.get("explanation", ""),
        )
        results.append(result)

        if result["status"] == "error" or result["status"] == "failed":
            fail_count += 1
            stopped = True
        else:
            success_count += 1

    # Clean up preview file
    try:
        os.remove(preview_file)
    except Exception:
        pass

    overall_status = "success" if fail_count == 0 else ("failed" if success_count == 0 else "partial")

    return {
        "success": True,
        "data": {
            "status": overall_status,
            "tables_success": success_count,
            "tables_failed": fail_count,
            "results": results,
        },
    }
