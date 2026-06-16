"""Batch import validation and confirmation services."""

from __future__ import annotations

import io
import json
import os
import zipfile
import uuid
from typing import List, Optional

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models import TableConfig, UserAccount
from app.services.maintenance_import_upload import import_template_upload_action
from app.services.maintenance_paths import UPLOAD_DIR
from app.utils.audit import log_operation
from app.i18n import t

_IMPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "imports")


class BatchImportConfirmRequest(BaseModel):
    batch_import_id: str
    table_config_ids: List[int]


async def validate_batch_import(file: UploadFile, datasource_id: int, db: Session, operator_user: str = "admin") -> dict:
    """Upload a zip or xlsx file, validate table matching for batch import."""
    import openpyxl

    content = await file.read()
    file_name = file.filename or "upload.xlsx"
    batch_import_id = uuid.uuid4().hex

    # Determine file type (xlsx files are also PK zip archives, so check extension first)
    is_xlsx = file_name.lower().endswith(".xlsx")
    is_zip = not is_xlsx and (file_name.lower().endswith(".zip") or content[:4] == b"PK\x03\x04")
    file_type = "zip" if is_zip else "xlsx"

    # Save uploaded file
    save_dir = os.path.join(_IMPORT_DIR, batch_import_id)
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, os.path.basename(file_name))
    with open(save_path, "wb") as f:
        f.write(content)

    tables_result = []

    if is_zip:
        # Extract zip, process each xlsx
        try:
            with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
                for name in zf.namelist():
                    if not name.lower().endswith(".xlsx") or name.startswith("__MACOSX"):
                        continue
                    xlsx_data = zf.read(name)
                    xlsx_path = os.path.join(save_dir, os.path.basename(name))
                    with open(xlsx_path, "wb") as xf:
                        xf.write(xlsx_data)
                    try:
                        wb = openpyxl.load_workbook(io.BytesIO(xlsx_data), data_only=True)
                        entry = _extract_table_info_from_workbook(
                            wb, os.path.basename(name), datasource_id, db
                        )
                        tables_result.extend(entry)
                    except Exception as e:
                        tables_result.append({
                            "table_config_id": None,
                            "table_name": "",
                            "table_alias": "",
                            "source_name": os.path.basename(name),
                            "row_count": 0,
                            "status": "error",
                            "message": str(e)[:200],
                        })
        except zipfile.BadZipFile:
            raise HTTPException(400, t("batch_manage.invalid_zip_file"))
    else:
        # Single xlsx (possibly multi-sheet)
        try:
            wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
            tables_result = _extract_table_info_from_workbook(
                wb, file_name, datasource_id, db
            )
        except Exception as e:
            raise HTTPException(400, t("batch_manage.file_parse_failed", detail=str(e)[:200]))

    matched_count = sum(1 for item in tables_result if item.get("status") == "matched")
    validation_status = _batch_import_status(matched_count, len(tables_result))
    log_operation(
        db,
        "数据维护",
        "批量导入校验",
        validation_status,
        target_id=datasource_id,
        target_code=batch_import_id,
        target_name=file_name,
        message="批量导入校验识别 %d 张表，匹配 %d 张，%d 个未匹配或错误" % (
            len(tables_result),
            matched_count,
            len(tables_result) - matched_count,
        ),
        operator=operator_user,
    )
    db.commit()

    return {
        "success": True,
        "data": {
            "batch_import_id": batch_import_id,
            "file_type": file_type,
            "status": validation_status,
            "tables": tables_result,
        },
    }


def _extract_table_info_from_workbook(
    wb, source_name: str, datasource_id: int, db: Session
) -> List[dict]:
    """Extract table matching info from a workbook. Returns list of table entries."""
    results = []

    # Try _meta sheet first (single-table export from platform)
    if "_meta" in wb.sheetnames:
        meta_ws = wb["_meta"]
        meta_raw = meta_ws.cell(row=1, column=1).value
        if meta_raw:
            try:
                meta = json.loads(meta_raw)
                tc_id = meta.get("table_config_id")
                entry = _match_table_config(tc_id, datasource_id, db)
                # Count data rows (first non-meta sheet)
                data_sheets = [s for s in wb.sheetnames if s not in ("_meta", "_batch_meta")]
                row_count = 0
                if data_sheets:
                    ws = wb[data_sheets[0]]
                    row_count = max(0, ws.max_row - 1) if ws.max_row else 0
                entry["source_name"] = source_name
                entry["row_count"] = row_count
                results.append(entry)
                return results
            except (json.JSONDecodeError, Exception):
                pass

    # Try _batch_meta sheet (multi-sheet export from platform)
    if "_batch_meta" in wb.sheetnames:
        meta_ws = wb["_batch_meta"]
        meta_raw = meta_ws.cell(row=1, column=1).value
        if meta_raw:
            try:
                batch_meta = json.loads(meta_raw)
                tables_meta = batch_meta.get("tables", {})
                for sheet_name, info in tables_meta.items():
                    tc_id = info.get("table_config_id")
                    entry = _match_table_config(tc_id, datasource_id, db)
                    entry["source_name"] = sheet_name
                    if sheet_name in wb.sheetnames:
                        ws = wb[sheet_name]
                        entry["row_count"] = max(0, ws.max_row - 1) if ws.max_row else 0
                    else:
                        entry["row_count"] = 0
                    results.append(entry)
                return results
            except (json.JSONDecodeError, Exception):
                pass

    # Fallback: treat each non-system sheet as a potential table
    for sheet_name in wb.sheetnames:
        if sheet_name.startswith("_"):
            continue
        ws = wb[sheet_name]
        row_count = max(0, ws.max_row - 1) if ws.max_row else 0
        # Try to match by sheet name (alias)
        tc = db.query(TableConfig).filter(
            TableConfig.datasource_id == datasource_id,
            TableConfig.is_deleted == 0,
            (TableConfig.table_alias == sheet_name) | (TableConfig.table_name == sheet_name),
        ).first()
        if tc:
            results.append({
                "table_config_id": tc.id,
                "table_name": tc.table_name,
                "table_alias": tc.table_alias or tc.table_name,
                "source_name": sheet_name,
                "row_count": row_count,
                "status": "matched",
                "message": "",
            })
        else:
            results.append({
                "table_config_id": None,
                "table_name": "",
                "table_alias": "",
                "source_name": sheet_name,
                "row_count": row_count,
                "status": "unmatched",
                "message": f"未找到匹配的表配置: {sheet_name}",
            })

    return results


def _match_table_config(tc_id: Optional[int], datasource_id: int, db: Session) -> dict:
    """Look up a table_config_id and return a match entry."""
    if tc_id is None:
        return {
            "table_config_id": None,
            "table_name": "",
            "table_alias": "",
            "source_name": "",
            "row_count": 0,
            "status": "unmatched",
            "message": "元数据中缺少 table_config_id",
        }
    tc = db.query(TableConfig).filter(
        TableConfig.id == tc_id, TableConfig.is_deleted == 0,
    ).first()
    if not tc:
        return {
            "table_config_id": tc_id,
            "table_name": "",
            "table_alias": "",
            "source_name": "",
            "row_count": 0,
            "status": "unmatched",
            "message": f"table_config_id={tc_id} 不存在",
        }
    if tc.datasource_id != datasource_id:
        return {
            "table_config_id": tc_id,
            "table_name": tc.table_name,
            "table_alias": tc.table_alias or tc.table_name,
            "source_name": "",
            "row_count": 0,
            "status": "unmatched",
            "message": f"表不属于当前数据源(datasource_id={datasource_id})",
        }
    return {
        "table_config_id": tc.id,
        "table_name": tc.table_name,
        "table_alias": tc.table_alias or tc.table_name,
        "source_name": "",
        "row_count": 0,
        "status": "matched",
        "message": "",
    }


async def confirm_batch_import(body: BatchImportConfirmRequest, db: Session, user: UserAccount) -> dict:
    """Confirm batch import: execute import for each selected table."""
    save_dir = os.path.join(_IMPORT_DIR, body.batch_import_id)
    if not os.path.isdir(save_dir):
        raise HTTPException(404, t("batch_manage.import_session_not_found"))

    # Collect all xlsx files in the import directory
    xlsx_files = [f for f in os.listdir(save_dir) if f.lower().endswith(".xlsx")]
    if not xlsx_files:
        raise HTTPException(400, t("batch_manage.no_importable_file"))

    import openpyxl

    # Build a map: table_config_id -> (xlsx_bytes, sheet_name_or_none)
    # by re-parsing the files to find which table_config_id maps to which data
    tc_id_to_source: dict = {}
    for xlsx_name in xlsx_files:
        xlsx_path = os.path.join(save_dir, xlsx_name)
        with open(xlsx_path, "rb") as f:
            xlsx_bytes = f.read()
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)

        # Single-table with _meta
        if "_meta" in wb.sheetnames:
            meta_raw = wb["_meta"].cell(row=1, column=1).value
            if meta_raw:
                try:
                    meta = json.loads(meta_raw)
                    tc_id = meta.get("table_config_id")
                    if tc_id in body.table_config_ids:
                        tc_id_to_source[tc_id] = {"type": "file", "path": xlsx_path, "bytes": xlsx_bytes}
                except Exception:
                    pass
            continue

        # Multi-sheet with _batch_meta
        if "_batch_meta" in wb.sheetnames:
            meta_raw = wb["_batch_meta"].cell(row=1, column=1).value
            if meta_raw:
                try:
                    batch_meta = json.loads(meta_raw)
                    tables_meta = batch_meta.get("tables", {})
                    for sheet_name, info in tables_meta.items():
                        tc_id = info.get("table_config_id")
                        if tc_id in body.table_config_ids and sheet_name in wb.sheetnames:
                            tc_id_to_source[tc_id] = {
                                "type": "sheet",
                                "wb_bytes": xlsx_bytes,
                                "sheet_name": sheet_name,
                                "meta_info": info,
                            }
                except Exception:
                    pass
            continue

    # Execute import for each selected table
    results = []
    for tc_id in body.table_config_ids:
        source = tc_id_to_source.get(tc_id)
        if not source:
            results.append({
                "table_config_id": tc_id,
                "status": "error",
                "message": "未找到对应的导入数据",
            })
            continue

        try:
            if source["type"] == "file":
                # Directly use the saved xlsx file
                file_bytes = source["bytes"]
            else:
                # Extract single sheet into a standalone xlsx with _meta
                # Look up datasource_id from table config
                tc_obj = db.query(TableConfig).filter(TableConfig.id == tc_id).first()
                ds_id = tc_obj.datasource_id if tc_obj else None
                file_bytes = _extract_sheet_as_xlsx(
                    source["wb_bytes"], source["sheet_name"], tc_id, source["meta_info"],
                    datasource_id=ds_id,
                )

            result = import_template_upload_action(
                db=db,
                table_config_id=tc_id,
                file_name=f"import_{tc_id}.xlsx",
                content=file_bytes,
                upload_dir=UPLOAD_DIR,
                user=user,
            )
            tc_obj = db.query(TableConfig).filter(TableConfig.id == tc_id).first()
            tc_label = (tc_obj.table_alias or tc_obj.table_name) if tc_obj else f"TC#{tc_id}"
            item_status = _batch_import_item_status(result)
            results.append({
                "table_config_id": tc_id,
                "table_name": tc_label,
                "status": item_status,
                "message": _batch_import_item_message(tc_label, result),
                "import_task_id": result.get("task_id"),
                "import_batch_no": result.get("import_batch_no"),
                "validation_status": result.get("validation_status"),
                "diff_count": result.get("diff_count", 0),
                "failed_rows": result.get("failed", 0),
                "detail": result,
            })
        except HTTPException as e:
            tc_obj = db.query(TableConfig).filter(TableConfig.id == tc_id).first()
            tc_label = (tc_obj.table_alias or tc_obj.table_name) if tc_obj else f"TC#{tc_id}"
            results.append({
                "table_config_id": tc_id,
                "table_name": tc_label,
                "status": "error",
                "message": e.detail if isinstance(e.detail, str) else str(e.detail),
            })
        except Exception as e:
            tc_obj = db.query(TableConfig).filter(TableConfig.id == tc_id).first()
            tc_label = (tc_obj.table_alias or tc_obj.table_name) if tc_obj else f"TC#{tc_id}"
            results.append({
                "table_config_id": tc_id,
                "table_name": tc_label,
                "status": "error",
                "message": str(e)[:200],
            })

    success_count = sum(1 for r in results if r["status"] == "success")
    partial_count = sum(1 for r in results if r["status"] == "partial")
    failed_count = len(results) - success_count - partial_count
    import_status = _batch_import_confirm_status(success_count, partial_count, len(results))

    log_operation(
        db, "数据维护", "批量导入", import_status,
        target_code=body.batch_import_id,
        message=_batch_import_message(success_count, len(results), results),
        operator=user.username,
    )
    db.commit()

    return {
        "success": True,
        "data": {
            "total": len(results),
            "succeeded": success_count,
            "partial": partial_count,
            "failed": failed_count,
            "status": import_status,
            "results": results,
        },
    }


def _batch_import_item_status(result: dict) -> str:
    validation_status = result.get("validation_status")
    if validation_status == "success":
        return "success"
    if validation_status == "partial":
        return "partial"
    return "error"


def _batch_import_item_message(table_label: str, result: dict) -> str:
    validation_status = result.get("validation_status")
    if validation_status == "success":
        return "%s 校验通过，待差异预览/回写" % table_label
    if validation_status == "partial":
        return "%s 校验部分通过，失败 %d 行，需修正后再回写" % (
            table_label,
            result.get("failed", 0),
        )
    return "%s 校验失败，失败 %d 行" % (table_label, result.get("failed", 0))


def _batch_import_status(success_count: int, total_count: int) -> str:
    if total_count > 0 and success_count == total_count:
        return "success"
    if success_count > 0:
        return "partial"
    return "failed"


def _batch_import_confirm_status(success_count: int, partial_count: int, total_count: int) -> str:
    if total_count > 0 and success_count == total_count:
        return "success"
    if success_count + partial_count > 0:
        return "partial"
    return "failed"


def _batch_import_message(success_count: int, total_count: int, results: list[dict]) -> str:
    partial_count = sum(1 for item in results if item.get("status") == "partial")
    failed_count = sum(1 for item in results if item.get("status") not in ("success", "partial"))
    pending = [
        {
            "table_config_id": item.get("table_config_id"),
            "table_name": item.get("table_name"),
            "message": item.get("message"),
        }
        for item in results
        if item.get("status") != "success"
    ]
    message = "批量导入 %d/%d 张待预览回写，%d 张部分通过，%d 张失败" % (
        success_count,
        total_count,
        partial_count,
        failed_count,
    )
    if pending:
        error_sample = json.dumps(pending[:3], ensure_ascii=False)
        if len(pending) > 3:
            error_sample += " ..."
        message = "%s；待处理样例：%s" % (message, error_sample)
    if len(message) > 1000:
        message = message[:997] + "..."
    return message


def _extract_sheet_as_xlsx(
    wb_bytes: bytes, sheet_name: str, table_config_id: int, meta_info: dict,
    datasource_id: Optional[int] = None,
) -> bytes:
    """Extract a single sheet from a multi-sheet workbook into a standalone xlsx with _meta."""
    import openpyxl

    src_wb = openpyxl.load_workbook(io.BytesIO(wb_bytes), data_only=True)
    src_ws = src_wb[sheet_name]

    new_wb = openpyxl.Workbook()
    # Data sheet
    new_ws = new_wb.active
    new_ws.title = "数据"
    for row in src_ws.iter_rows(values_only=True):
        new_ws.append(list(row))

    # _meta sheet — include datasource_id for import_template validation
    meta_ws = new_wb.create_sheet("_meta")
    meta = {
        "table_config_id": table_config_id,
        "config_version": meta_info.get("config_version", 1),
        "primary_key_fields": meta_info.get("primary_key_fields", []),
        "field_codes": meta_info.get("field_codes", []),
        "field_aliases": meta_info.get("field_aliases", []),
    }
    if datasource_id is not None:
        meta["datasource_id"] = datasource_id
    meta_ws.cell(row=1, column=1, value=json.dumps(meta, ensure_ascii=False))

    buf = io.BytesIO()
    new_wb.save(buf)
    return buf.getvalue()
