"""Table config management: CRUD, remote table listing, structure check."""

from __future__ import annotations
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.table_config import (
    TableConfigCreate, TableConfigUpdate, TableConfigOut,
    RemoteTablesResponse,
    StructureCheckResponse, SampleDataResponse,
)
from app.services.table_config_actions import (
    check_managed_table_structure,
    diff_managed_table_structure,
    create_managed_table,
    delete_managed_table,
    sync_managed_table_fields,
    update_managed_table,
)
from app.services.table_config_common import get_table_datasource
from app.services.table_config_listing import (
    count_managed_tables,
    get_managed_table,
    get_managed_table_sample_data,
    list_managed_tables,
)
from app.services.table_config_remote import (
    get_remote_table_list,
    preview_remote_table_columns,
)
from app.utils.auth import get_current_user, require_role
from app.models import UserAccount

router = APIRouter(prefix="/api/table-config", tags=["纳管表配置"])


# ── List remote tables ──
@router.get("/remote-tables/{ds_id}", response_model=RemoteTablesResponse)
def get_remote_tables(
    ds_id: int,
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """获取远程数据库的库表清单。"""
    ds = get_table_datasource(db, ds_id, user)
    return get_remote_table_list(ds, ds_id=ds_id, db_name=db_name, schema_name=schema_name)


# ── Preview remote table columns + sample data (for create wizard) ──
@router.get("/remote-preview/{ds_id}")
def preview_remote_table(
    ds_id: int,
    table_name: str = Query(...),
    db_name: Optional[str] = None,
    schema_name: Optional[str] = None,
    sample_limit: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    """获取远程表的字段列表和示例数据（用于新增纳管表向导）。"""
    ds = get_table_datasource(db, ds_id, user)
    return preview_remote_table_columns(
        ds,
        table_name=table_name,
        db_name=db_name,
        schema_name=schema_name,
        sample_limit=sample_limit,
    )


# ── List table configs ──
@router.get("", response_model=List[TableConfigOut])
def list_table_configs(
    datasource_id: Optional[int] = None,
    project_id: Optional[int] = None,
    db_name: Optional[str] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    return list_managed_tables(
        db,
        user,
        project_id=project_id,
        datasource_id=datasource_id,
        db_name=db_name,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )


@router.get("/count")
def count_table_configs(
    datasource_id: Optional[int] = None,
    project_id: Optional[int] = None,
    db_name: Optional[str] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    return count_managed_tables(
        db,
        user,
        project_id=project_id,
        datasource_id=datasource_id,
        db_name=db_name,
        status=status,
        keyword=keyword,
    )


# ── Get single table config ──
@router.get("/{tc_id}", response_model=TableConfigOut)
def get_table_config(tc_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    return get_managed_table(db, user, tc_id)


# ── Create table config ──
@router.post("", response_model=TableConfigOut)
def create_table_config(body: TableConfigCreate, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    return create_managed_table(body, db, user)


# ── Update table config ──
@router.put("/{tc_id}", response_model=TableConfigOut)
def update_table_config(tc_id: int, body: TableConfigUpdate, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    return update_managed_table(tc_id, body, db, user)


# ── Delete table config ──
@router.delete("/{tc_id}")
def delete_table_config(tc_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    return delete_managed_table(tc_id, db, user)


# ── Structure check ──
@router.post("/{tc_id}/check-structure", response_model=StructureCheckResponse)
def check_structure(tc_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    """检测表结构变化：对比远程当前结构 hash 与已保存 hash。"""
    return check_managed_table_structure(tc_id, db, user)


# ── Structure diff (column-level: live vs saved field config) ──
@router.get("/{tc_id}/structure-diff")
def structure_diff(tc_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    """列级结构差异:远程实时列 vs 已保存字段配置,返回新增/删除/类型变更明细(只读)。"""
    return diff_managed_table_structure(tc_id, db, user)


# ── Sync fields (re-pull from remote) ──
@router.post("/{tc_id}/sync-fields")
def sync_fields(tc_id: int, db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    """重新从远程数据库拉取字段并更新字段配置。"""
    return sync_managed_table_fields(tc_id, db, user)


# ── Sample data preview ──
@router.get("/{tc_id}/sample-data", response_model=SampleDataResponse)
def get_sample_data(
    tc_id: int,
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    return get_managed_table_sample_data(db, user, tc_id=tc_id, limit=limit)
