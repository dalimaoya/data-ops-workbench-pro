"""Import task diff payloads and comparison report generation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.models import ImportTaskLog, TableConfig, _now_bjt
from app.services.table_backup import generate_batch_no
from app.utils.audit import log_operation


class ImportReportNotFound(FileNotFoundError):
    pass


class ImportReportNoDiffData(ValueError):
    pass


class ImportReportDependencyError(RuntimeError):
    pass


@dataclass
class GeneratedReport:
    file_name: str
    file_path: str
    media_type: str


def import_task_to_response(task: ImportTaskLog) -> dict:
    return {
        "task_id": task.id,
        "import_batch_no": task.import_batch_no,
        "table_config_id": task.table_config_id,
        "datasource_id": task.datasource_id,
        "import_file_name": task.import_file_name,
        "template_version": task.template_version,
        "total_row_count": task.total_row_count,
        "passed_row_count": task.passed_row_count,
        "warning_row_count": task.warning_row_count,
        "failed_row_count": task.failed_row_count,
        "diff_row_count": task.diff_row_count,
        "new_row_count": task.new_row_count,
        "validation_status": task.validation_status,
        "validation_message": task.validation_message,
        "import_status": task.import_status,
        "operator_user": task.operator_user,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "errors": _load_task_errors(task),
    }


def build_import_diff_response(
    *,
    task: ImportTaskLog,
    table_config: Optional[TableConfig],
    upload_dir: str,
) -> dict:
    diff_data = load_diff_payload(upload_dir, task.id)
    return {
        "task_id": task.id,
        "import_batch_no": task.import_batch_no,
        "table_config_id": task.table_config_id,
        "table_name": table_config.table_name if table_config else None,
        "table_alias": table_config.table_alias if table_config else None,
        "config_version": task.template_version,
        "operator_user": task.operator_user,
        "import_time": task.created_at.isoformat() if task.created_at else None,
        "total_rows": task.total_row_count,
        "passed_rows": task.passed_row_count,
        "failed_rows": task.failed_row_count,
        "diff_count": task.diff_row_count,
        "new_count": task.new_row_count,
        "diff_rows": diff_data.get("diff_rows", []),
        "new_rows": diff_data.get("new_rows", []),
        "errors": _load_task_errors(task),
        "validation_status": task.validation_status,
    }


def generate_diff_report(
    *,
    task: ImportTaskLog,
    upload_dir: str,
    export_dir: str,
) -> GeneratedReport:
    diff_rows = _get_required_diff_rows(upload_dir, task.id)
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "差异对比报告"

    _write_simple_diff_sheet(worksheet, diff_rows)

    report_name = "diff_report_%s_%d.xlsx" % (generate_batch_no("DIFF"), task.id)
    report_path = os.path.join(export_dir, report_name)
    workbook.save(report_path)
    return GeneratedReport(
        file_name=report_name,
        file_path=report_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def generate_compare_report(
    db: Session,
    *,
    table_config: TableConfig,
    task: ImportTaskLog,
    upload_dir: str,
    export_dir: str,
    report_format: str,
    operator_user: str,
) -> GeneratedReport:
    diff_rows = _get_required_diff_rows(upload_dir, task.id)
    stats = _count_change_types(diff_rows)
    if report_format == "pdf":
        report = _generate_compare_pdf(
            table_config,
            task,
            diff_rows,
            stats,
            export_dir,
            operator_user,
        )
    else:
        report = _generate_compare_excel(
            table_config,
            task,
            diff_rows,
            stats,
            export_dir,
            operator_user,
        )

    log_operation(
        db,
        "数据维护",
        "导出对比报告",
        "success",
        target_id=table_config.id,
        target_name=table_config.table_name,
        message="导出对比报告 (%s) %s，%d 处变更" % (
            "PDF" if report_format == "pdf" else "Excel",
            report.file_name,
            len(diff_rows),
        ),
        operator=operator_user,
    )
    db.commit()
    return report


def load_diff_payload(upload_dir: str, task_id: int) -> dict:
    diff_file = os.path.join(upload_dir, f"diff_{task_id}.json")
    if not os.path.isfile(diff_file):
        raise ImportReportNotFound("diff not found")
    with open(diff_file, "r", encoding="utf-8") as file_obj:
        return json.load(file_obj)


def _load_task_errors(task: ImportTaskLog) -> list:
    if not task.error_detail_json:
        return []
    try:
        return json.loads(task.error_detail_json)
    except json.JSONDecodeError:
        return []


def _get_required_diff_rows(upload_dir: str, task_id: int) -> list[dict]:
    diff_rows = load_diff_payload(upload_dir, task_id).get("diff_rows", [])
    if not diff_rows:
        raise ImportReportNoDiffData("no diff data")
    return diff_rows


def _count_change_types(diff_rows: list[dict]) -> dict[str, int]:
    return {
        "update": sum(1 for row in diff_rows if row.get("change_type") == "update"),
        "insert": sum(1 for row in diff_rows if row.get("change_type") == "insert"),
        "delete": sum(1 for row in diff_rows if row.get("change_type") == "delete"),
    }


def _write_simple_diff_sheet(worksheet, diff_rows: list[dict]) -> None:
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    fills = {
        "update": ("更新", PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")),
        "insert": ("新增", PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")),
        "delete": ("删除", PatternFill(start_color="FCE4EC", end_color="FCE4EC", fill_type="solid")),
    }
    headers = ["行号", "主键值", "字段名", "原值", "新值", "变更类型"]
    for col_idx, header in enumerate(headers, 1):
        cell = worksheet.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for row_idx, diff in enumerate(diff_rows, 2):
        change_type = diff.get("change_type", "update")
        type_text, row_fill = fills.get(change_type, fills["update"])
        _write_diff_row(worksheet, row_idx, diff, type_text, row_fill)

    for col_idx, width in enumerate([8, 20, 20, 25, 25, 12], 1):
        worksheet.column_dimensions[get_column_letter(col_idx)].width = width


def _generate_compare_excel(
    table_config: TableConfig,
    task: ImportTaskLog,
    diff_rows: list[dict],
    stats: dict[str, int],
    export_dir: str,
    operator_user: str,
) -> GeneratedReport:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "数据对比报告"

    title_font = Font(bold=True, size=14, color="1F4E79")
    subtitle_font = Font(bold=True, size=11, color="333333")
    header_fill = PatternFill(start_color="2F5496", end_color="2F5496", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    fills = {
        "update": ("更新", PatternFill(start_color="D6E4F0", end_color="D6E4F0", fill_type="solid")),
        "insert": ("新增", PatternFill(start_color="D5F5E3", end_color="D5F5E3", fill_type="solid")),
        "delete": ("删除", PatternFill(start_color="FADBD8", end_color="FADBD8", fill_type="solid")),
    }
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )
    center_align = Alignment(horizontal="center", vertical="center")

    worksheet.merge_cells("A1:F1")
    title_cell = worksheet.cell(row=1, column=1, value="数据对比报告")
    title_cell.font = title_font
    title_cell.alignment = center_align

    info_rows = [
        ("表名", table_config.table_alias or table_config.table_name),
        ("操作人", task.operator_user or operator_user),
        ("生成时间", _now_bjt().strftime("%Y-%m-%d %H:%M:%S")),
        ("变更统计", _format_stats(stats, len(diff_rows))),
    ]
    for row_idx, (label, value) in enumerate(info_rows, 2):
        worksheet.cell(row=row_idx, column=1, value=label).font = subtitle_font
        worksheet.merge_cells(start_row=row_idx, start_column=2, end_row=row_idx, end_column=6)
        worksheet.cell(row=row_idx, column=2, value=value)

    data_start = 7
    for col_idx, header in enumerate(["行号", "主键值", "字段名", "原值", "新值", "变更类型"], 1):
        cell = worksheet.cell(row=data_start, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border

    for row_idx, diff in enumerate(diff_rows, data_start + 1):
        change_type = diff.get("change_type", "update")
        type_text, row_fill = fills.get(change_type, fills["update"])
        _write_diff_row(worksheet, row_idx, diff, type_text, row_fill, thin_border, center_align)

    for col_idx, width in enumerate([8, 22, 22, 28, 28, 12], 1):
        worksheet.column_dimensions[get_column_letter(col_idx)].width = width

    report_name = "compare_report_%s_%d.xlsx" % (_now_bjt().strftime("%Y%m%d%H%M%S"), task.id)
    report_path = os.path.join(export_dir, report_name)
    workbook.save(report_path)
    return GeneratedReport(
        file_name=report_name,
        file_path=report_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _generate_compare_pdf(
    table_config: TableConfig,
    task: ImportTaskLog,
    diff_rows: list[dict],
    stats: dict[str, int],
    export_dir: str,
    operator_user: str,
) -> GeneratedReport:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError as exc:
        raise ImportReportDependencyError("PDF generation requires reportlab. Install it with: pip install reportlab") from exc

    cjk_font = _register_cjk_font(pdfmetrics, TTFont)
    report_name = "compare_report_%s_%d.pdf" % (_now_bjt().strftime("%Y%m%d%H%M%S"), task.id)
    report_path = os.path.join(export_dir, report_name)
    doc = SimpleDocTemplate(report_path, pagesize=landscape(A4), topMargin=15 * mm, bottomMargin=15 * mm)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title", parent=styles["Heading1"], fontName=cjk_font, fontSize=16, alignment=1)
    info_style = ParagraphStyle("Info", parent=styles["Normal"], fontName=cjk_font, fontSize=10)
    elements = [
        Paragraph("数据对比报告", title_style),
        Spacer(1, 6 * mm),
        Paragraph(
            "表名: %s　　操作人: %s　　生成时间: %s<br/>变更统计: %s" % (
                table_config.table_alias or table_config.table_name,
                task.operator_user or operator_user,
                _now_bjt().strftime("%Y-%m-%d %H:%M:%S"),
                _format_stats(stats, len(diff_rows)),
            ),
            info_style,
        ),
        Spacer(1, 4 * mm),
    ]

    table_data = [["行号", "主键值", "字段名", "原值", "新值", "变更类型"]]
    labels = {"update": "更新", "insert": "新增", "delete": "删除"}
    for diff in diff_rows[:500]:
        table_data.append([
            str(diff.get("row_num", "")),
            str(diff.get("pk_key", ""))[:30],
            str(diff.get("field_alias", diff.get("field_name", "")))[:20],
            str(diff.get("old_value", ""))[:40] if diff.get("old_value") is not None else "",
            str(diff.get("new_value", ""))[:40] if diff.get("new_value") is not None else "",
            labels.get(diff.get("change_type", "update"), diff.get("change_type", "update")),
        ])

    report_table = Table(table_data, colWidths=[35, 90, 80, 120, 120, 50], repeatRows=1)
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F5496")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), cjk_font),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("FONTSIZE", (0, 1), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("ALIGN", (0, 1), (0, -1), "CENTER"),
        ("ALIGN", (5, 1), (5, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
    ]
    color_map = {
        "update": colors.HexColor("#D6E4F0"),
        "insert": colors.HexColor("#D5F5E3"),
        "delete": colors.HexColor("#FADBD8"),
    }
    for row_idx, diff in enumerate(diff_rows[:500], 1):
        change_type = diff.get("change_type", "update")
        if change_type in color_map:
            style_cmds.append(("BACKGROUND", (0, row_idx), (-1, row_idx), color_map[change_type]))
    report_table.setStyle(TableStyle(style_cmds))
    elements.append(report_table)

    if len(diff_rows) > 500:
        elements.append(Spacer(1, 4 * mm))
        elements.append(Paragraph("（仅显示前 500 条，共 %d 条变更）" % len(diff_rows), info_style))

    doc.build(elements)
    return GeneratedReport(file_name=report_name, file_path=report_path, media_type="application/pdf")


def _write_diff_row(
    worksheet,
    row_idx: int,
    diff: dict,
    type_text: str,
    row_fill,
    border=None,
    center_align=None,
) -> None:
    values = [
        diff.get("row_num", ""),
        diff.get("pk_key", ""),
        diff.get("field_alias", diff.get("field_name", "")),
        diff.get("old_value") if diff.get("old_value") is not None else "",
        diff.get("new_value") if diff.get("new_value") is not None else "",
        type_text,
    ]
    for col_idx, value in enumerate(values, 1):
        cell = worksheet.cell(row=row_idx, column=col_idx, value=value)
        cell.fill = row_fill
        if border is not None:
            cell.border = border
        if col_idx == 6 and center_align is not None:
            cell.alignment = center_align


def _format_stats(stats: dict[str, int], total: int) -> str:
    return "更新 %d 处 | 新增 %d 处 | 删除 %d 处 | 合计 %d 处" % (
        stats.get("update", 0),
        stats.get("insert", 0),
        stats.get("delete", 0),
        total,
    )


def _register_cjk_font(pdfmetrics, TTFont) -> str:
    for font_path in (
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
    ):
        try:
            pdfmetrics.registerFont(TTFont("SimHei", font_path))
            return "SimHei"
        except Exception:
            pass
    return "Helvetica"
