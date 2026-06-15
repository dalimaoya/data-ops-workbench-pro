"""Project memory APIs."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ProjectMemoryEntry, UserAccount
from app.services.project_memory import (
    ProjectMemoryError,
    build_project_memory_context,
    create_project_memory_entry,
    delete_project_memory_entry,
    ensure_project_memory_permission,
    list_project_memory_entries,
    project_memory_to_item,
    update_project_memory_entry,
    upsert_project_memory_entry,
)
from app.utils.audit import log_operation
from app.utils.auth import get_current_user, require_role

router = APIRouter(prefix="/api/project-memory", tags=["项目记忆"])


class ProjectMemoryPayload(BaseModel):
    project_id: Optional[int] = None
    folder_id: Optional[int] = None
    memory_type: str
    key: str = Field(..., min_length=1, max_length=255)
    value: str = Field(..., min_length=1)
    aliases: List[str] = Field(default_factory=list)
    source_type: str = "manual"
    confidence: float = Field(1.0, ge=0, le=1)
    status: str = "confirmed"
    remark: Optional[str] = None


class ProjectMemoryUpdatePayload(BaseModel):
    project_id: Optional[int] = None
    folder_id: Optional[int] = None
    memory_type: Optional[str] = None
    key: Optional[str] = Field(None, min_length=1, max_length=255)
    value: Optional[str] = Field(None, min_length=1)
    aliases: Optional[List[str]] = None
    source_type: Optional[str] = None
    confidence: Optional[float] = Field(None, ge=0, le=1)
    status: Optional[str] = None
    remark: Optional[str] = None


def _username(user: UserAccount) -> str:
    return user.username if user else "system"


@router.get("")
def list_project_memory(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    memory_type: Optional[str] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return list_project_memory_entries(
            db,
            project_id=project_id,
            folder_id=folder_id,
            memory_type=memory_type,
            status=status,
            keyword=keyword,
            page=page,
            page_size=page_size,
            user=user,
        )
    except ProjectMemoryError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/context")
def get_project_memory_context(
    project_id: Optional[int] = None,
    folder_id: Optional[int] = None,
    memory_type: Optional[List[str]] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return build_project_memory_context(
            db,
            project_id=project_id,
            folder_id=folder_id,
            memory_types=memory_type,
            limit=limit,
            user=user,
        )
    except ProjectMemoryError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("")
def create_project_memory(
    body: ProjectMemoryPayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    try:
        ensure_project_memory_permission(
            db,
            user=user,
            project_id=body.project_id,
            folder_id=body.folder_id,
        )
        row = create_project_memory_entry(
            db,
            project_id=body.project_id,
            folder_id=body.folder_id,
            memory_type=body.memory_type,
            key=body.key,
            value=body.value,
            aliases=body.aliases,
            source_type=body.source_type,
            confidence=body.confidence,
            status=body.status,
            remark=body.remark,
            operator=_username(user),
        )
        log_operation(
            db,
            "项目记忆",
            "创建记忆",
            "success",
            target_id=row.id,
            target_code=row.memory_type,
            target_name=row.memory_key,
            message=f"创建项目记忆：{row.memory_key}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return project_memory_to_item(row)
    except ProjectMemoryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc))


@router.post("/upsert")
def upsert_project_memory(
    body: ProjectMemoryPayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    try:
        ensure_project_memory_permission(
            db,
            user=user,
            project_id=body.project_id,
            folder_id=body.folder_id,
        )
        row, created, action = upsert_project_memory_entry(
            db,
            project_id=body.project_id,
            folder_id=body.folder_id,
            memory_type=body.memory_type,
            key=body.key,
            value=body.value,
            aliases=body.aliases,
            source_type=body.source_type,
            confidence=body.confidence,
            status=body.status,
            remark=body.remark,
            operator=_username(user),
        )
        log_operation(
            db,
            "项目记忆",
            "采纳记忆",
            "success",
            target_id=row.id,
            target_code=row.memory_type,
            target_name=row.memory_key,
            message=f"采纳项目记忆：{row.memory_key}（{action}）",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return {
            "item": project_memory_to_item(row),
            "created": created,
            "action": action,
        }
    except ProjectMemoryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc))


@router.put("/{entry_id}")
def update_project_memory(
    entry_id: int,
    body: ProjectMemoryUpdatePayload,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    try:
        current = _get_memory_row_or_none(db, entry_id)
        if current:
            ensure_project_memory_permission(
                db,
                user=user,
                project_id=current.project_id,
                folder_id=current.folder_id,
            )
            if body.project_id is not None or "folder_id" in body.model_fields_set:
                ensure_project_memory_permission(
                    db,
                    user=user,
                    project_id=body.project_id or current.project_id,
                    folder_id=body.folder_id if "folder_id" in body.model_fields_set else current.folder_id,
                )
        row = update_project_memory_entry(
            db,
            entry_id=entry_id,
            project_id=body.project_id,
            folder_id=body.folder_id,
            folder_id_provided="folder_id" in body.model_fields_set,
            memory_type=body.memory_type,
            key=body.key,
            value=body.value,
            aliases=body.aliases,
            source_type=body.source_type,
            confidence=body.confidence,
            status=body.status,
            remark=body.remark,
            operator=_username(user),
        )
        log_operation(
            db,
            "项目记忆",
            "更新记忆",
            "success",
            target_id=row.id,
            target_code=row.memory_type,
            target_name=row.memory_key,
            message=f"更新项目记忆：{row.memory_key}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return project_memory_to_item(row)
    except ProjectMemoryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc))


@router.delete("/{entry_id}")
def delete_project_memory(
    entry_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin", "operator")),
):
    try:
        current = _get_memory_row_or_none(db, entry_id)
        if current:
            ensure_project_memory_permission(
                db,
                user=user,
                project_id=current.project_id,
                folder_id=current.folder_id,
            )
        row = delete_project_memory_entry(db, entry_id=entry_id, operator=_username(user))
        log_operation(
            db,
            "项目记忆",
            "删除记忆",
            "success",
            target_id=row.id,
            target_code=row.memory_type,
            target_name=row.memory_key,
            message=f"删除项目记忆：{row.memory_key}",
            operator=_username(user),
            project_id=row.project_id,
        )
        db.commit()
        return {"success": True}
    except ProjectMemoryError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc))


def _get_memory_row_or_none(db: Session, entry_id: int):
    return db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.id == entry_id,
        ProjectMemoryEntry.is_deleted == 0,
    ).first()
