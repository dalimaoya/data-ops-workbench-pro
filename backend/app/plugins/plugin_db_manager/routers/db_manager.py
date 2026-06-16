"""DB Table Manager — view/create/alter/drop tables with SQL generation (v3.2)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.utils.auth import require_role
from app.services.db_manager_ddl import (
    add_column_action,
    create_index_action,
    create_table_action,
    drop_column_action,
    drop_index_action,
    drop_table_action,
    modify_column_action,
    rename_table_action,
    update_table_comment_action,
)
from app.services.db_manager_core import (
    DBManagerError,
    get_datasource_or_error,
)
from app.services.db_manager_inspection import (
    export_db_manager_table_ddl,
    get_db_manager_table_structure,
    list_db_manager_indexes,
    list_db_manager_tables,
    preview_db_manager_table_data,
)
from app.i18n import t

router = APIRouter(prefix="/api/db-manager", tags=["库表管理"])


# ── Schemas ──

class ColumnDef(BaseModel):
    name: str
    type: str
    is_primary_key: bool = False
    is_nullable: bool = True
    default_value: Optional[str] = None
    comment: Optional[str] = None


class CreateTableRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    columns: List[ColumnDef]
    comment: Optional[str] = None
    execute: bool = False  # False = preview SQL only; True = execute


class AddColumnRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    column: ColumnDef
    after_column: Optional[str] = None
    execute: bool = False


class DropColumnRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    column_name: str
    execute: bool = False


class ModifyColumnRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    column_name: str
    new_type: Optional[str] = None
    new_name: Optional[str] = None
    new_default: Optional[str] = None
    new_comment: Optional[str] = None
    is_nullable: Optional[bool] = None
    execute: bool = False


class DropTableRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    confirm: bool = False
    backup_first: bool = True


class CreateIndexRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    index_name: str
    columns: List[str]
    unique: bool = False
    execute: bool = False


class DropIndexRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    index_name: str
    execute: bool = False


# ── Helper ──

def _manager_or_http(callable_obj, *args, **kwargs):
    try:
        return callable_obj(*args, **kwargs)
    except DBManagerError as exc:
        raise HTTPException(exc.status_code, str(exc))


def _datasource_context(ds, db_name: Optional[str] = None, schema_name: Optional[str] = None):
    """Return a request-scoped datasource copy with an optional database/schema override."""
    if not db_name and not schema_name:
        return ds
    data = {attr.key: getattr(ds, attr.key) for attr in ds.__mapper__.column_attrs}
    data["database_name"] = db_name or ds.database_name
    data["schema_name"] = schema_name or ds.schema_name
    return SimpleNamespace(**data)


def _get_context_datasource(
    db: Session,
    datasource_id: int,
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
):
    ds = _manager_or_http(get_datasource_or_error, db, datasource_id)
    return _datasource_context(ds, db_name, schema_name)


# ── GET /api/db-manager/tables ── List all tables in a datasource

@router.get("/tables")
def list_tables(
    datasource_id: int = Query(...),
    keyword: str = Query("", description="Filter tables by name (case-insensitive)"),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """List all tables in the given datasource with optional keyword filter and row count estimates."""
    ds = _get_context_datasource(db, datasource_id, db_name, schema_name)
    return list_db_manager_tables(ds, keyword=keyword)


# ── GET /api/db-manager/table-structure ── View table structure

@router.get("/table-structure")
def get_table_structure(
    datasource_id: int = Query(...),
    table_name: str = Query(...),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Get columns, primary keys, and indexes for a table."""
    ds = _get_context_datasource(db, datasource_id, db_name, schema_name)
    return get_db_manager_table_structure(ds, table_name)


# ── POST /api/db-manager/create-table ── Generate & optionally execute CREATE TABLE

@router.post("/create-table")
def create_table(
    req: CreateTableRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return _manager_or_http(
        create_table_action,
        db,
        ds,
        user,
        table_name=req.table_name,
        columns=req.columns,
        comment=req.comment,
        execute=req.execute,
    )


# ── POST /api/db-manager/add-column ──

@router.post("/add-column")
def add_column(
    req: AddColumnRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return add_column_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        column=req.column,
        after_column=req.after_column,
        execute=req.execute,
    )


# ── POST /api/db-manager/drop-column ──

@router.post("/drop-column")
def drop_column(
    req: DropColumnRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return drop_column_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        column_name=req.column_name,
        execute=req.execute,
    )


# ── POST /api/db-manager/modify-column ──

@router.post("/modify-column")
def modify_column(
    req: ModifyColumnRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return modify_column_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        column_name=req.column_name,
        new_type=req.new_type,
        new_name=req.new_name,
        new_default=req.new_default,
        new_comment=req.new_comment,
        execute=req.execute,
    )


# ── POST /api/db-manager/drop-table ──

@router.post("/drop-table")
def drop_table(
    req: DropTableRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    if not req.confirm:
        raise HTTPException(400, t("db_manager.confirm_drop_required"))

    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    try:
        return drop_table_action(db, ds, user, table_name=req.table_name, backup_first=req.backup_first)
    except Exception as e:
        raise HTTPException(500, t("db_manager.drop_table_failed", err=str(e)))


# ── GET /api/db-manager/indexes ── List indexes for a table

@router.get("/indexes")
def list_indexes(
    datasource_id: int = Query(...),
    table_name: str = Query(...),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """List all indexes for a table."""
    ds = _get_context_datasource(db, datasource_id, db_name, schema_name)
    return list_db_manager_indexes(ds, table_name)


# ── POST /api/db-manager/create-index ── Create an index

@router.post("/create-index")
def create_index(
    req: CreateIndexRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)

    if not req.columns:
        raise HTTPException(400, t("db_manager.select_at_least_one_column"))

    return create_index_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        index_name=req.index_name,
        columns=req.columns,
        unique=req.unique,
        execute=req.execute,
    )


# ── POST /api/db-manager/drop-index ── Drop an index

@router.post("/drop-index")
def drop_index(
    req: DropIndexRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return drop_index_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        index_name=req.index_name,
        execute=req.execute,
    )


# ── Schemas for new endpoints ──

class RenameTableRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    old_name: str
    new_name: str
    execute: bool = False


class UpdateTableCommentRequest(BaseModel):
    datasource_id: int
    db_name: Optional[str] = None
    schema_name: Optional[str] = None
    table_name: str
    comment: str
    execute: bool = False


# ── GET /api/db-manager/table-data ── Preview table data

@router.get("/table-data")
def get_table_data(
    datasource_id: int = Query(...),
    table_name: str = Query(...),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    limit: int = Query(100, le=1000, ge=1),
    offset: int = Query(0, ge=0),
    order_by: Optional[str] = Query(None),
    order_dir: str = Query("ASC"),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Preview table data (read-only, limit max 1000 rows)."""
    ds = _get_context_datasource(db, datasource_id, db_name, schema_name)
    return _manager_or_http(
        preview_db_manager_table_data,
        ds,
        table_name=table_name,
        limit=limit,
        offset=offset,
        order_by=order_by,
        order_dir=order_dir,
    )


# ── GET /api/db-manager/export-ddl ── Export CREATE TABLE DDL

@router.get("/export-ddl")
def export_ddl(
    datasource_id: int = Query(...),
    table_name: str = Query(...),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    include_indexes: bool = Query(True),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """Export the CREATE TABLE DDL for a table."""
    ds = _get_context_datasource(db, datasource_id, db_name, schema_name)
    return _manager_or_http(
        export_db_manager_table_ddl,
        ds,
        table_name=table_name,
        include_indexes=include_indexes,
    )


# ── POST /api/db-manager/rename-table ──

@router.post("/rename-table")
def rename_table(
    req: RenameTableRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return rename_table_action(
        db,
        ds,
        user,
        old_name=req.old_name,
        new_name=req.new_name,
        execute=req.execute,
    )


# ── POST /api/db-manager/update-table-comment ──

@router.post("/update-table-comment")
def update_table_comment(
    req: UpdateTableCommentRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _get_context_datasource(db, req.datasource_id, req.db_name, req.schema_name)
    return update_table_comment_action(
        db,
        ds,
        user,
        table_name=req.table_name,
        comment=req.comment,
        execute=req.execute,
    )
