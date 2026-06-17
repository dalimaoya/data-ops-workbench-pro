"""P1 form-design endpoints: define and activate versioned field designs for a form."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.services.form_fill import FormFillError
from app.services.form_design import (
    activate_design_version,
    create_design_version,
    get_active_design,
)
from app.utils.audit import log_operation
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/form-design", tags=["填报管理"])


class FieldDefRequest(BaseModel):
    field_key: str
    label: Optional[str] = None
    field_type: str = "string"
    db_mapping_field: str
    default_value: Optional[str] = None
    default_reuse_last: bool = False
    enum_values: Optional[list[Any]] = None
    display_order: Optional[int] = None
    is_required: bool = False
    is_readonly: bool = False
    is_visible: bool = True
    remark: Optional[str] = None  # P-B2: per-column 口径/说明 shown to fillers


class ValidationRuleRequest(BaseModel):
    field_key: Optional[str] = None
    rule_type: str
    config: dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    severity: str = "error"
    sort_no: int = 0


class CreateDesignVersionRequest(BaseModel):
    fields: list[FieldDefRequest]
    validations: list[ValidationRuleRequest] = Field(default_factory=list)
    design: dict[str, Any] = Field(default_factory=dict)


def _username(user: UserAccount) -> str:
    return user.username


def _raise(exc: FormFillError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/forms/{form_id}/active")
def api_get_active_design(
    form_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        return get_active_design(db, user=user, form_id=form_id)
    except FormFillError as exc:
        _raise(exc)


@router.post("/forms/{form_id}/versions")
def api_create_design_version(
    form_id: int,
    body: CreateDesignVersionRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        version = create_design_version(
            db,
            user=user,
            form_id=form_id,
            fields=[f.model_dump() for f in body.fields],
            validations=[v.model_dump() for v in body.validations],
            design=body.design,
        )
        log_operation(
            db, "填报管理", "创建表单设计版本", "success",
            target_id=version.id, target_name=f"form#{form_id} v{version.version_no}",
            message=f"创建表单设计版本 v{version.version_no}（{len(body.fields)} 字段）",
            operator=_username(user), project_id=version.project_id,
        )
        db.commit()
        return {"id": version.id, "form_id": version.form_id, "version_no": version.version_no, "status": version.status}
    except FormFillError as exc:
        db.rollback()
        _raise(exc)


@router.post("/versions/{version_id}/activate")
def api_activate_design_version(
    version_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(get_current_user),
):
    try:
        version = activate_design_version(db, user=user, version_id=version_id)
        log_operation(
            db, "填报管理", "激活表单设计版本", "success",
            target_id=version.id, target_name=f"form#{version.form_id} v{version.version_no}",
            message=f"激活表单设计版本 v{version.version_no}，表单切换为 designer 模式",
            operator=_username(user), project_id=version.project_id,
        )
        db.commit()
        return {"id": version.id, "form_id": version.form_id, "version_no": version.version_no, "status": version.status}
    except FormFillError as exc:
        db.rollback()
        _raise(exc)
