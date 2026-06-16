"""Data scene snapshots for reception/demo data version management."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.utils.auth import require_role
from app.services.data_scene_catalog import (
    DataSceneCatalogError,
    get_data_scene_detail,
    list_data_scenes,
)
from app.services.data_scene_creation import (
    DataSceneCreationError,
    add_tables_to_data_scene,
    create_data_scene_snapshot,
    remove_table_from_data_scene,
)
from app.services.data_scene_copy_data import (
    DataSceneCopyDataError,
    bulk_adjust_scene_copy_date_field,
    get_scene_copy_rows,
    update_scene_copy_rows,
)
from app.services.data_scene_date_rules import (
    list_scene_date_rules,
    save_scene_date_rules,
    suggest_scene_date_rules,
)
from app.services.data_scene_lookup import (
    DataSceneLookupError,
    assert_scene_items_action_allowed,
    assert_scene_table_action_allowed,
    get_enabled_datasource,
    get_scene_item_or_error,
    get_scene_or_error,
    get_table_config_or_error,
    list_success_scene_items,
    query_scene_tables_for_scope,
)
from app.services.project_context import resolve_project_id
from app.services.data_scene_preview import DataScenePreviewError, preview_data_scene_restore
from app.services.data_scene_restore import (
    DataSceneRestoreError,
    build_restore_table_map,
    execute_data_scene_restore,
)
from app.i18n import t

router = APIRouter(prefix="/api/data-scenes", tags=["数据场景版本"])


class CreateSceneRequest(BaseModel):
    scene_name: str = Field(..., min_length=1, max_length=128)
    project_id: Optional[int] = None
    datasource_id: int
    scope_type: str = "selected"
    table_config_ids: List[int] = Field(default_factory=list)
    baseline_date: Optional[str] = None
    remark: Optional[str] = None


class AddSceneTablesRequest(BaseModel):
    table_config_ids: List[int] = Field(default_factory=list)


class RestoreSceneRequest(BaseModel):
    source_type: str = "scene"  # scene / snapshot
    confirm: bool = False
    force: bool = False
    apply_date: Optional[str] = None


class PreviewSceneRequest(BaseModel):
    source_type: str = "scene"  # scene / snapshot
    apply_date: Optional[str] = None


class SceneInlineChange(BaseModel):
    pk_values: Dict[str, Any]
    updates: Dict[str, Optional[Any]]


class SceneInlineUpdateRequest(BaseModel):
    changes: List[SceneInlineChange]


class SceneBulkDateAdjustRequest(BaseModel):
    field_name: str = Field(..., min_length=1, max_length=128)
    rule_type: str = "shift_by_apply_date"  # shift_by_apply_date / set_apply_date
    baseline_date: Optional[str] = None
    apply_date: Optional[str] = None
    offset_days: int = 0
    preserve_time: int = 1


class SceneDateRuleInput(BaseModel):
    scene_item_id: int
    table_config_id: int
    field_name: str
    rule_type: str = "shift_by_apply_date"  # shift_by_apply_date / set_apply_date / keep
    offset_days: int = 0
    preserve_time: int = 1
    enabled: int = 1
    remark: Optional[str] = None


class SaveDateRulesRequest(BaseModel):
    rules: List[SceneDateRuleInput] = Field(default_factory=list)


def _lookup_or_http(callable_obj, *args, **kwargs):
    try:
        return callable_obj(*args, **kwargs)
    except DataSceneLookupError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("")
def list_scenes(
    project_id: Optional[int] = None,
    datasource_id: Optional[int] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    return list_data_scenes(
        db,
        project_id=project_id,
        datasource_id=datasource_id,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
        user=user,
    )


@router.post("")
def create_scene(
    body: CreateSceneRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    ds = _lookup_or_http(get_enabled_datasource, db, body.datasource_id)
    project_id = resolve_project_id(db, body.project_id or ds.project_id)
    tables = _lookup_or_http(
        query_scene_tables_for_scope,
        db,
        project_id=project_id,
        datasource_id=body.datasource_id,
        scope_type=body.scope_type,
        table_ids=body.table_config_ids,
    )
    try:
        result = create_data_scene_snapshot(
            db,
            datasource=ds,
            tables=tables,
            project_id=project_id,
            scene_name=body.scene_name,
            scope_type=body.scope_type,
            baseline_date=body.baseline_date,
            remark=body.remark,
            operator_user=user.username,
        )
    except DataSceneCreationError as exc:
        raise HTTPException(400, str(exc))

    if result.status == "failed":
        raise HTTPException(500, result.error_message or t("data_scene.create_scene_version_failed"))
    return get_data_scene_detail(db, result.scene_id, user=user)


@router.get("/{scene_id}")
def get_scene_detail(
    scene_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        return get_data_scene_detail(db, scene_id, user=user)
    except DataSceneCatalogError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{scene_id}/items")
def add_scene_items(
    scene_id: int,
    body: AddSceneTablesRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    tables = _lookup_or_http(
        query_scene_tables_for_scope,
        db,
        project_id=scene.project_id,
        datasource_id=scene.datasource_id,
        scope_type="selected",
        table_ids=body.table_config_ids,
    )
    for table in tables:
        _lookup_or_http(
            assert_scene_table_action_allowed,
            db,
            user=user,
            project_id=scene.project_id or 1,
            table_config_id=table.id,
            action="edit",
        )
    try:
        add_tables_to_data_scene(
            db,
            scene=scene,
            datasource=ds,
            tables=tables,
            operator_user=user.username,
        )
        return get_data_scene_detail(db, scene_id, user=user)
    except DataSceneCreationError as exc:
        raise HTTPException(400, str(exc))


@router.delete("/{scene_id}/items/{item_id}")
def remove_scene_item(
    scene_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    item = _lookup_or_http(get_scene_item_or_error, db, scene_id, item_id)
    _lookup_or_http(
        assert_scene_table_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        table_config_id=item.table_config_id,
        action="edit",
    )
    try:
        remove_table_from_data_scene(
            db,
            scene=scene,
            datasource=ds,
            item=item,
            operator_user=user.username,
        )
        return get_data_scene_detail(db, scene_id, user=user)
    except DataSceneCreationError as exc:
        raise HTTPException(400, str(exc))


@router.get("/{scene_id}/items/{item_id}/data")
def get_scene_item_data(
    scene_id: int,
    item_id: int,
    keyword: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    item = _lookup_or_http(get_scene_item_or_error, db, scene_id, item_id)
    _lookup_or_http(
        assert_scene_table_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        table_config_id=item.table_config_id,
        action="view",
    )
    tc = _lookup_or_http(get_table_config_or_error, db, item.table_config_id)
    try:
        return get_scene_copy_rows(
            db,
            scene=scene,
            datasource=ds,
            item=item,
            table_config=tc,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
    except DataSceneCopyDataError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.put("/{scene_id}/items/{item_id}/data")
def update_scene_item_data(
    scene_id: int,
    item_id: int,
    body: SceneInlineUpdateRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    item = _lookup_or_http(get_scene_item_or_error, db, scene_id, item_id)
    _lookup_or_http(
        assert_scene_table_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        table_config_id=item.table_config_id,
        action="edit",
    )
    tc = _lookup_or_http(get_table_config_or_error, db, item.table_config_id)
    try:
        updated = update_scene_copy_rows(
            db,
            scene=scene,
            datasource=ds,
            item=item,
            table_config=tc,
            changes=body.changes,
            operator_user=user.username,
        )
    except DataSceneCopyDataError as exc:
        raise HTTPException(exc.status_code, str(exc))

    return {"updated": updated}


@router.post("/{scene_id}/items/{item_id}/date-adjust")
def bulk_adjust_scene_item_date(
    scene_id: int,
    item_id: int,
    body: SceneBulkDateAdjustRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    item = _lookup_or_http(get_scene_item_or_error, db, scene_id, item_id)
    _lookup_or_http(
        assert_scene_table_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        table_config_id=item.table_config_id,
        action="edit",
    )
    tc = _lookup_or_http(get_table_config_or_error, db, item.table_config_id)
    try:
        return bulk_adjust_scene_copy_date_field(
            db,
            scene=scene,
            datasource=ds,
            item=item,
            table_config=tc,
            field_name=body.field_name,
            rule_type=body.rule_type,
            baseline_date=body.baseline_date,
            apply_date=body.apply_date,
            offset_days=body.offset_days,
            preserve_time=body.preserve_time,
            operator_user=user.username,
        )
    except DataSceneCopyDataError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.get("/{scene_id}/date-rules")
def list_date_rules(
    scene_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    _lookup_or_http(
        assert_scene_items_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        items=list_success_scene_items(db, scene.id),
        action="view",
    )
    return list_scene_date_rules(db, scene_id)


@router.get("/{scene_id}/date-rules/suggestions")
def suggest_date_rules(
    scene_id: int,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    _lookup_or_http(
        assert_scene_items_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        items=list_success_scene_items(db, scene.id),
        action="view",
    )
    return suggest_scene_date_rules(db, scene_id)


@router.put("/{scene_id}/date-rules")
def save_date_rules(
    scene_id: int,
    body: SaveDateRulesRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    items = list_success_scene_items(db, scene.id)
    _lookup_or_http(
        assert_scene_items_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        items=items,
        action="edit",
    )
    return save_scene_date_rules(db, scene=scene, rules=body.rules, operator_user=user.username)


@router.post("/{scene_id}/preview")
def preview_scene_restore(
    scene_id: int,
    body: PreviewSceneRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    if body.source_type not in ("scene", "snapshot"):
        raise HTTPException(400, t("data_scene.restore_source_must_be_scene_or_snapshot"))

    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    if scene.status not in ("ready", "restored", "partial"):
        raise HTTPException(400, t("data_scene.scene_status_cannot_preview_restore", status=scene.status))

    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    items = list_success_scene_items(db, scene.id)
    if not items:
        raise HTTPException(400, t("data_scene.no_scene_tables_to_preview_restore"))
    _lookup_or_http(
        assert_scene_items_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        items=items,
        action="view",
    )
    try:
        return preview_data_scene_restore(
            db,
            scene=scene,
            datasource=ds,
            items=items,
            source_type=body.source_type,
            apply_date=body.apply_date,
        )
    except DataScenePreviewError as exc:
        raise HTTPException(500, str(exc))


@router.post("/{scene_id}/restore")
def restore_scene(
    scene_id: int,
    body: RestoreSceneRequest,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    if not body.confirm:
        raise HTTPException(400, t("data_scene.confirm_required_before_restore_real_tables"))
    if body.source_type not in ("scene", "snapshot"):
        raise HTTPException(400, t("data_scene.restore_source_must_be_scene_or_snapshot"))

    scene = _lookup_or_http(get_scene_or_error, db, scene_id)
    if scene.status not in ("ready", "restored", "partial"):
        raise HTTPException(400, t("data_scene.scene_status_cannot_restore", status=scene.status))
    ds = _lookup_or_http(get_enabled_datasource, db, scene.datasource_id)
    items = list_success_scene_items(db, scene.id)
    if not items:
        raise HTTPException(400, t("data_scene.no_scene_tables_to_restore"))
    _lookup_or_http(
        assert_scene_items_action_allowed,
        db,
        user=user,
        project_id=scene.project_id or 1,
        items=items,
        action="restore_scene",
    )

    table_map, mismatches = build_restore_table_map(db, items=items)
    if mismatches and not body.force:
        raise HTTPException(400, "；".join(mismatches))

    try:
        result = execute_data_scene_restore(
            db,
            scene=scene,
            datasource=ds,
            items=items,
            table_map=table_map,
            source_type=body.source_type,
            apply_date=body.apply_date,
            operator_user=user.username,
        )
        return result.to_response()
    except DataSceneRestoreError as exc:
        raise HTTPException(500, str(exc))
