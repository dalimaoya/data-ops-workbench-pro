"""Batch export service for managed tables."""

from __future__ import annotations

import io
import json
import zipfile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.i18n import t
from app.models import FieldConfig, TableConfig, UserAccount, _now_bjt
from app.services.maintenance_lookup import MaintenanceLookupError, get_table_config
from app.utils.audit import log_operation
from app.utils.crypto import decrypt_password
from app.utils.remote_db import fetch_sample_data, ssh_config_from_ds


def export_batch_tables(body: object, db: Session, user: UserAccount, ds) -> StreamingResponse:
    """Batch export multiple managed tables as ZIP or multi-sheet xlsx."""
    try:
        import openpyxl
    except ImportError:
        raise HTTPException(500, t("batch_manage.openpyxl_missing"))

    pwd = decrypt_password(ds.password_encrypted)

    # Parse format: "zip", "multi_sheet", with optional "_unlocked" suffix
    fmt = body.format.replace("_unlocked", "")
    skip_protection = "_unlocked" in body.format

    table_configs = []
    for tid in body.table_ids:
        try:
            tc = get_table_config(db, tid, user, action="export")
        except MaintenanceLookupError:
            continue
        if tc.datasource_id == body.datasource_id:
            table_configs.append(tc)

    if not table_configs:
        raise HTTPException(400, t("batch_manage.no_tables"))

    from openpyxl.styles import Protection as CellProtection, PatternFill, Font as XlFont
    from openpyxl.worksheet.protection import SheetProtection as _SheetProtection
    _locked = CellProtection(locked=True)
    _unlocked_cell = CellProtection(locked=False)
    _header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    _header_font = XlFont(bold=True, color="FFFFFF", size=11)
    _readonly_fill = PatternFill(start_color="F0F0F0", end_color="F0F0F0", fill_type="solid")
    _editable_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    _blank_fill = PatternFill(start_color="FFFFF0", end_color="FFFFF0", fill_type="solid")
    _PROTECTION_PWD = "DOW_tpl_v35_sec"
    _RESERVED_BLANK = 200
    exported_count = 0
    export_errors: list[dict[str, str]] = []

    def _apply_sheet_style(ws, fields, data_row_count, tc, apply_protection):
        """Apply header style, cell lock/unlock, and optional sheet protection."""
        pk_set = set(f.strip() for f in (tc.primary_key_fields or "").split(",") if f.strip())
        editable_names = {f.field_name for f in fields if f.is_editable}

        # Header style
        for ci in range(1, len(fields) + 1):
            cell = ws.cell(row=1, column=ci)
            cell.font = _header_font
            cell.fill = _header_fill
            if apply_protection:
                cell.protection = _locked

        # Data rows style
        for ri in range(2, 2 + data_row_count):
            for ci, f in enumerate(fields, 1):
                cell = ws.cell(row=ri, column=ci)
                if apply_protection:
                    if f.field_name in pk_set or f.field_name not in editable_names:
                        cell.protection = _locked
                        cell.fill = _readonly_fill
                    else:
                        cell.protection = _unlocked_cell
                        cell.fill = _editable_fill

        if apply_protection:
            ws.protection = _SheetProtection(
                sheet=True, password=_PROTECTION_PWD,
                selectLockedCells=False, selectUnlockedCells=False,
                formatColumns=False, formatRows=False, formatCells=False,
                insertRows=False, deleteRows=True, deleteColumns=True, insertColumns=True,
                sort=False, autoFilter=False,
            )

    if fmt == "multi_sheet":
        # Single xlsx with multiple sheets
        wb = openpyxl.Workbook()
        wb.remove(wb.active)

        for tc in table_configs:
            fields = (
                db.query(FieldConfig)
                .filter(
                    FieldConfig.table_config_id == tc.id,
                    FieldConfig.is_deleted == 0,
                    FieldConfig.include_in_export == 1,
                )
                .order_by(FieldConfig.field_order_no)
                .all()
            )
            sheet_name = (tc.table_alias or tc.table_name)[:31]
            ws = wb.create_sheet(title=sheet_name)

            # Header row
            for ci, f in enumerate(fields, 1):
                ws.cell(row=1, column=ci, value=f.field_alias or f.field_name)

            # Data rows
            data_row_count = 0
            try:
                col_names, rows = fetch_sample_data(
                    db_type=ds.db_type, host=ds.host, port=ds.port,
                    user=ds.username, password=pwd,
                    table_name=tc.table_name,
                    database=tc.db_name or ds.database_name,
                    schema=tc.schema_name or ds.schema_name,
                    charset=ds.charset or "utf8",
                    timeout=ds.connect_timeout_seconds or 10,
                    limit=50000,
                    ssh=ssh_config_from_ds(ds),
                )
                field_names = [f.field_name for f in fields]
                col_idx_map = {c: i for i, c in enumerate(col_names)}

                for ri, row_data in enumerate(rows, 2):
                    for ci, fname in enumerate(field_names, 1):
                        idx = col_idx_map.get(fname)
                        if idx is not None:
                            val = row_data[idx]
                            ws.cell(row=ri, column=ci, value=str(val) if val is not None else "")
                data_row_count = len(rows)
                exported_count += 1
            except Exception as exc:
                export_errors.append({"table": tc.table_name, "error": str(exc)})
                ws.cell(row=2, column=1, value="数据获取失败")

            # Reserved blank rows for new records
            blank_start = data_row_count + 2
            for ri in range(blank_start, blank_start + _RESERVED_BLANK):
                for ci in range(1, len(fields) + 1):
                    cell = ws.cell(row=ri, column=ci, value="")
                    cell.fill = _blank_fill
                    cell.protection = _unlocked_cell

            _apply_sheet_style(ws, fields, data_row_count, tc, not skip_protection)

        # Add _batch_meta sheet for batch import matching
        batch_meta_ws = wb.create_sheet("_batch_meta")
        batch_meta = {
            "datasource_id": ds.id,
            "export_time": _now_bjt().isoformat(),
            "tables": {}
        }
        for tc in table_configs:
            sheet_name = (tc.table_alias or tc.table_name)[:31]
            fields_for_tc = db.query(FieldConfig).filter(
                FieldConfig.table_config_id == tc.id, FieldConfig.is_deleted == 0
            ).order_by(FieldConfig.field_order_no).all()
            batch_meta["tables"][sheet_name] = {
                "table_config_id": tc.id,
                "config_version": tc.config_version,
                "primary_key_fields": [f.strip() for f in (tc.primary_key_fields or "").split(",") if f.strip()],
                "field_codes": [f.field_name for f in fields_for_tc],
                "field_aliases": [f.field_alias or f.field_name for f in fields_for_tc],
                "reserved_blank_rows": _RESERVED_BLANK,
            }
        batch_meta_ws.cell(row=1, column=1, value=json.dumps(batch_meta, ensure_ascii=False))
        batch_meta_ws.sheet_state = "hidden"

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        filename = f"batch_export_{_now_bjt().strftime('%Y%m%d_%H%M%S')}.xlsx"
        export_status = _batch_export_status(len(table_configs), exported_count, export_errors)
        log_operation(
            db, "数据维护", "批量导出", export_status,
            target_id=ds.id,
            target_name=ds.datasource_name,
            message=_batch_export_message(len(table_configs), exported_count, export_errors, "多Sheet"),
            operator=user.username,
        )
        db.commit()

        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers=_batch_export_headers(filename, export_status, exported_count, len(export_errors)),
        )
    else:
        # ZIP format: each table as a separate xlsx
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for tc in table_configs:
                fields = (
                    db.query(FieldConfig)
                    .filter(
                        FieldConfig.table_config_id == tc.id,
                        FieldConfig.is_deleted == 0,
                        FieldConfig.include_in_export == 1,
                    )
                    .order_by(FieldConfig.field_order_no)
                    .all()
                )

                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = (tc.table_alias or tc.table_name)[:31]

                # Header
                for ci, f in enumerate(fields, 1):
                    ws.cell(row=1, column=ci, value=f.field_alias or f.field_name)

                # Data
                try:
                    col_names, rows = fetch_sample_data(
                        db_type=ds.db_type, host=ds.host, port=ds.port,
                        user=ds.username, password=pwd,
                        table_name=tc.table_name,
                        database=tc.db_name or ds.database_name,
                        schema=tc.schema_name or ds.schema_name,
                        charset=ds.charset or "utf8",
                        timeout=ds.connect_timeout_seconds or 10,
                        limit=50000,
                        ssh=ssh_config_from_ds(ds),
                    )
                    field_names = [f.field_name for f in fields]
                    col_idx_map = {c: i for i, c in enumerate(col_names)}

                    for ri, row_data in enumerate(rows, 2):
                        for ci, fname in enumerate(field_names, 1):
                            idx = col_idx_map.get(fname)
                            if idx is not None:
                                val = row_data[idx]
                                ws.cell(row=ri, column=ci, value=str(val) if val is not None else "")
                    data_row_count = len(rows)
                    exported_count += 1
                except Exception as exc:
                    export_errors.append({"table": tc.table_name, "error": str(exc)})
                    ws.cell(row=2, column=1, value="数据获取失败")
                    data_row_count = 0

                # Reserved blank rows for new records
                blank_start = data_row_count + 2
                for ri in range(blank_start, blank_start + _RESERVED_BLANK):
                    for ci in range(1, len(fields) + 1):
                        cell = ws.cell(row=ri, column=ci, value="")
                        cell.fill = _blank_fill
                        cell.protection = _unlocked_cell

                _apply_sheet_style(ws, fields, data_row_count, tc, not skip_protection)

                xlsx_buf = io.BytesIO()
                wb.save(xlsx_buf)
                xlsx_buf.seek(0)

                safe_name = (tc.table_alias or tc.table_name).replace("/", "_").replace("\\", "_")
                zf.writestr(f"{safe_name}.xlsx", xlsx_buf.getvalue())

        zip_buf.seek(0)

        filename = f"batch_export_{_now_bjt().strftime('%Y%m%d_%H%M%S')}.zip"
        export_status = _batch_export_status(len(table_configs), exported_count, export_errors)
        log_operation(
            db, "数据维护", "批量导出", export_status,
            target_id=ds.id,
            target_name=ds.datasource_name,
            message=_batch_export_message(len(table_configs), exported_count, export_errors, "ZIP"),
            operator=user.username,
        )
        db.commit()

        return StreamingResponse(
            zip_buf,
            media_type="application/zip",
            headers=_batch_export_headers(filename, export_status, exported_count, len(export_errors)),
        )


def _batch_export_status(total_count: int, exported_count: int, errors: list[dict[str, str]]) -> str:
    if exported_count == total_count and not errors:
        return "success"
    if exported_count > 0:
        return "partial"
    return "failed"


def _batch_export_message(
    total_count: int,
    exported_count: int,
    errors: list[dict[str, str]],
    mode: str,
) -> str:
    message = "批量导出 %d/%d 张表（%s），%d 个错误" % (
        exported_count,
        total_count,
        mode,
        len(errors),
    )
    if errors:
        error_sample = json.dumps(errors[:3], ensure_ascii=False)
        if len(errors) > 3:
            error_sample += " ..."
        message = "%s；错误样例：%s" % (message, error_sample)
    if len(message) > 1000:
        message = message[:997] + "..."
    return message


def _batch_export_headers(filename: str, status: str, exported_count: int, error_count: int) -> dict[str, str]:
    return {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Batch-Export-Status": status,
        "X-Batch-Export-Success-Count": str(exported_count),
        "X-Batch-Export-Error-Count": str(error_count),
    }
