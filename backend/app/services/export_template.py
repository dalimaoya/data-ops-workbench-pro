"""Excel template generation for managed-table export flows."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import openpyxl
from openpyxl.comments import Comment as XlComment
from openpyxl.styles import Border, Font as XlFont, PatternFill, Protection as CellProtection, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.protection import SheetProtection

from app.models import TableConfig, _now_bjt
from app.services.table_backup import generate_batch_no


_SHEET_PROTECTION_PASSWORD = "DOW_tpl_v35_sec"


@dataclass
class ExportTemplateFile:
    batch_no: str
    file_name: str
    file_path: str
    row_count: int
    field_count: int


def _editable_field_names(fields: Iterable[Any], user_role: Optional[str]) -> set[str]:
    editable_names: set[str] = set()
    for field in fields:
        if not field.is_editable:
            continue
        if user_role and field.editable_roles:
            allowed_roles = [role.strip() for role in field.editable_roles.split(",") if role.strip()]
            if allowed_roles and user_role not in allowed_roles:
                continue
        editable_names.add(field.field_name)
    return editable_names


def build_export_template_file(
    table_config: TableConfig,
    export_fields: list[Any],
    raw_rows: list[Any],
    export_dir: str,
    *,
    user_role: Optional[str] = None,
    unlocked: Optional[str] = None,
    batch_no: Optional[str] = None,
    allow_insert_rows_in_sheet: bool = True,
) -> ExportTemplateFile:
    batch_no = batch_no or generate_batch_no("EXP")
    reserved_blank_rows = getattr(table_config, "template_reserved_blank_rows", 200) or 200
    pk_set = set(field.strip() for field in table_config.primary_key_fields.split(","))
    editable_names = _editable_field_names(export_fields, user_role)
    data_row_count = len(raw_rows)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "数据"

    locked_cell = CellProtection(locked=True)
    unlocked_cell = CellProtection(locked=False)
    thin_border = Border(
        left=Side(style="thin", color="D9D9D9"),
        right=Side(style="thin", color="D9D9D9"),
        top=Side(style="thin", color="D9D9D9"),
        bottom=Side(style="thin", color="D9D9D9"),
    )
    dashed_border = Border(
        left=Side(style="hair", color="D9D9D9"),
        right=Side(style="hair", color="D9D9D9"),
        top=Side(style="hair", color="D9D9D9"),
        bottom=Side(style="hair", color="D9D9D9"),
    )
    header_border = Border(
        left=Side(style="thin", color="2F5496"),
        right=Side(style="thin", color="2F5496"),
        top=Side(style="thin", color="2F5496"),
        bottom=Side(style="medium", color="2F5496"),
    )

    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_font = XlFont(bold=True, color="FFFFFF", size=11)
    readonly_fill = PatternFill(start_color="F0F0F0", end_color="F0F0F0", fill_type="solid")
    editable_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    blank_zone_fill = PatternFill(start_color="FFFFF0", end_color="FFFFF0", fill_type="solid")

    for col_idx, field in enumerate(export_fields, 1):
        cell = ws.cell(row=1, column=col_idx, value=field.field_alias or field.field_name)
        cell.font = header_font
        cell.fill = header_fill
        cell.protection = locked_cell
        cell.border = header_border

    guide_text = (
        "数据运维工作台导出模板\n"
        "灰色列 = 不可修改（主键/系统字段）\n"
        "白色列 = 可编辑\n"
        "黄色区域 = 新增行（填入后自动识别为新增）\n"
        "请勿修改表头行和隐藏的 _meta 页"
    )
    ws.cell(row=1, column=1).comment = XlComment(guide_text, "数据运维工作台")
    ws.freeze_panes = "A2"

    for row_idx, raw in enumerate(raw_rows, 2):
        for col_idx, (value, field) in enumerate(zip(raw, export_fields), 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=str(value) if value is not None else "")
            cell.border = thin_border
            if field.field_name in pk_set or field.field_name not in editable_names:
                cell.protection = locked_cell
                cell.fill = readonly_fill
            else:
                cell.protection = unlocked_cell
                cell.fill = editable_fill

    blank_start = 2 + data_row_count
    for row_idx in range(blank_start, blank_start + reserved_blank_rows):
        for col_idx, field in enumerate(export_fields, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value="")
            cell.fill = blank_zone_fill
            cell.border = dashed_border
            if field.field_name in pk_set or field.field_name in editable_names:
                cell.protection = unlocked_cell
            else:
                cell.protection = locked_cell

    if unlocked != "1":
        ws.protection = SheetProtection(
            sheet=True,
            password=_SHEET_PROTECTION_PASSWORD,
            selectLockedCells=False,
            selectUnlockedCells=False,
            formatColumns=False,
            formatRows=False,
            formatCells=False,
            insertRows=allow_insert_rows_in_sheet,
            deleteRows=True,
            deleteColumns=True,
            insertColumns=True,
            sort=False,
            autoFilter=False,
        )

    meta_ws = wb.create_sheet("_meta")
    meta_info = {
        "datasource_id": table_config.datasource_id,
        "table_config_id": table_config.id,
        "config_version": table_config.config_version,
        "export_time": _now_bjt().isoformat(),
        "export_batch_no": batch_no,
        "field_codes": [field.field_name for field in export_fields],
        "field_aliases": [field.field_alias or field.field_name for field in export_fields],
        "primary_key_fields": list(pk_set),
        "structure_hash": table_config.structure_version_hash,
        "data_row_count": data_row_count,
        "blank_row_start": blank_start,
        "reserved_blank_rows": reserved_blank_rows,
        "allow_insert_rows": table_config.allow_insert_rows,
    }
    meta_ws.cell(row=1, column=1, value=json.dumps(meta_info, ensure_ascii=False))
    meta_ws.sheet_state = "hidden"

    for col_idx, field in enumerate(export_fields, 1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(12, len(field.field_alias or field.field_name) * 2 + 4)

    file_name = f"{table_config.table_alias or table_config.table_name}_{batch_no}.xlsx"
    file_path = os.path.join(export_dir, file_name)
    wb.save(file_path)

    return ExportTemplateFile(
        batch_no=batch_no,
        file_name=file_name,
        file_path=file_path,
        row_count=data_row_count,
        field_count=len(export_fields),
    )
