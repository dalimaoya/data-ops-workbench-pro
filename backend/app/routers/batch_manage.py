"""Batch manage API — batch table onboarding + AI suggest + batch confirm + batch export."""

import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database import get_db
from app.models import TableConfig
from app.services.batch_manage_common import get_batch_datasource
from app.services.batch_manage_export import export_batch_tables
from app.services.batch_manage_import import (
    BatchImportConfirmRequest,
    confirm_batch_import,
    validate_batch_import,
)
from app.services.batch_manage_onboarding import confirm_batch_tables, process_single_table
from app.utils.auth import require_role
from app.models import UserAccount
from app.i18n import t

router = APIRouter(prefix="/api/batch-manage", tags=["多表纳管"])


# ── Schemas ──

class BatchManageTablesRequest(BaseModel):
    project_id: Optional[int] = None
    folder_id: Optional[int] = None
    datasource_id: int
    db_name: Optional[str] = None
    table_names: List[str]
    auto_ai_suggest: bool = True
    sample_count: int = 50


class FieldConfigItem(BaseModel):
    field_name: str
    field_alias: Optional[str] = None
    db_data_type: str
    field_order_no: int = 0
    is_primary_key: int = 0
    is_editable: int = 1
    is_required: int = 0
    is_system_field: int = 0
    is_displayed: int = 1
    include_in_export: int = 1
    include_in_import: int = 1
    enum_options_json: Optional[str] = None
    sample_value: Optional[str] = None
    editable_roles: Optional[str] = None
    remark: Optional[str] = None


class TableConfirmItem(BaseModel):
    table_name: str
    display_name: Optional[str] = None
    primary_key: str
    fields: List[FieldConfigItem]


class BatchConfirmRequest(BaseModel):
    project_id: Optional[int] = None
    folder_id: Optional[int] = None
    datasource_id: int
    db_name: Optional[str] = None
    tables: List[TableConfirmItem]


class BatchExportRequest(BaseModel):
    datasource_id: int
    table_ids: List[int]
    format: str = "zip"  # "zip", "multi_sheet", append "_unlocked" to skip protection



# ── Endpoints ──

@router.post("/tables")
async def batch_manage_tables(
    body: BatchManageTablesRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Batch table onboarding with AI field suggestions."""
    start = time.time()
    ds = get_batch_datasource(db, body.datasource_id, user)

    # Find already-managed tables for this datasource
    managed = db.query(TableConfig.table_name).filter(
        TableConfig.datasource_id == body.datasource_id,
        TableConfig.is_deleted == 0,
    ).all()
    managed_tables = {row[0] for row in managed}

    # Filter out already-managed tables
    tables_to_process = [tn for tn in body.table_names if tn not in managed_tables]
    if not tables_to_process:
        raise HTTPException(400, t("batch_manage.all_managed"))

    results = []
    use_db = body.db_name or ds.database_name
    for table_name in tables_to_process:
        result = await process_single_table(
            ds,
            table_name,
            body.sample_count,
            db,
            body.auto_ai_suggest,
            managed_tables,
            use_db,
            body.project_id,
            body.folder_id,
        )
        results.append(result)

    elapsed = int((time.time() - start) * 1000)
    return {
        "success": True,
        "data": {
            "total": len(tables_to_process),
            "results": results,
            "elapsed_ms": elapsed,
        },
    }


@router.post("/confirm")
def batch_confirm(
    body: BatchConfirmRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Batch save table configs and field configs."""
    ds = get_batch_datasource(db, body.datasource_id, user)
    return confirm_batch_tables(body, db, user, ds)


# ── Batch Export ──

@router.post("/export")
def batch_export(
    body: BatchExportRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    """Batch export multiple managed tables as ZIP or multi-sheet xlsx."""
    ds = get_batch_datasource(db, body.datasource_id, user)
    return export_batch_tables(body, db, user, ds)


# ── Batch Import ──

@router.post("/import/validate")
async def batch_import_validate(
    file: UploadFile = File(...),
    datasource_id: int = Form(...),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Upload a zip or xlsx file, validate table matching for batch import."""
    return await validate_batch_import(file, datasource_id, db, operator_user=user.username)


@router.post("/import/confirm")
async def batch_import_confirm(
    body: BatchImportConfirmRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Confirm batch import: execute import for each selected table."""
    return await confirm_batch_import(body, db, user)
