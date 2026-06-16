"""Project memory CRUD and AI context helpers."""

from __future__ import annotations

import json
from typing import Iterable, Optional

from sqlalchemy import false, or_
from sqlalchemy.orm import Session

from app.models import ProjectMemoryEntry, UserAccount, _now_bjt
from app.services.project_context import resolve_folder_id, resolve_project_id
from app.services.project_permissions import (
    get_project_root_folder_id,
    has_folder_permission,
    is_admin_scope,
    list_permitted_folder_ids,
)
from app.i18n import t

MEMORY_TYPES = {
    "business_term",
    "table_alias",
    "field_alias",
    "department_alias",
    "enum_dict",
    "date_rule",
    "import_mapping",
    "validation_rule",
    "project_doc",
}

MEMORY_STATUSES = {"draft", "confirmed", "disabled"}
SOURCE_TYPES = {"manual", "accepted_ai", "import_doc", "db_comment", "system"}

MEMORY_TYPE_LABELS = {
    "business_term": "业务术语",
    "table_alias": "表别名",
    "field_alias": "字段别名",
    "department_alias": "部门别名",
    "enum_dict": "枚举字典",
    "date_rule": "日期规则",
    "import_mapping": "导入映射",
    "validation_rule": "校验规则",
    "project_doc": "项目文档",
}


class ProjectMemoryError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def ensure_project_memory_permission(
    db: Session,
    *,
    user: Optional[UserAccount],
    project_id: Optional[int],
    folder_id: Optional[int],
) -> tuple[int, Optional[int]]:
    resolved_project_id = resolve_project_id(db, project_id)
    resolved_folder_id = resolve_folder_id(db, resolved_project_id, folder_id) if folder_id else None
    if not has_folder_permission(
        db,
        user=user,
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        action="manage_memory",
    ):
        raise ProjectMemoryError(t("project_memory.no_permission_manage"), status_code=403)
    return resolved_project_id, resolved_folder_id


def list_project_memory_entries(
    db: Session,
    *,
    project_id: Optional[int],
    folder_id: Optional[int] = None,
    memory_type: Optional[str] = None,
    status: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    user: Optional[UserAccount] = None,
) -> dict:
    resolved_project_id = resolve_project_id(db, project_id)
    query = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == resolved_project_id,
        ProjectMemoryEntry.is_deleted == 0,
    )
    if folder_id:
        query = query.filter(or_(
            ProjectMemoryEntry.folder_id == folder_id,
            ProjectMemoryEntry.folder_id.is_(None),
        ))
    if memory_type:
        _validate_memory_type(memory_type)
        query = query.filter(ProjectMemoryEntry.memory_type == memory_type)
    if status:
        _validate_status(status)
        query = query.filter(ProjectMemoryEntry.status == status)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.filter(or_(
            ProjectMemoryEntry.memory_key.like(like),
            ProjectMemoryEntry.memory_value.like(like),
            ProjectMemoryEntry.aliases_json.like(like),
            ProjectMemoryEntry.remark.like(like),
        ))
    query = _apply_memory_permission_filter(
        db,
        query,
        user=user,
        project_id=resolved_project_id,
        action="manage_memory",
        requested_folder_id=folder_id,
        include_project_scope_for_folder=bool(folder_id),
    )

    total = query.count()
    rows = (
        query
        .order_by(
            ProjectMemoryEntry.status.asc(),
            ProjectMemoryEntry.memory_type.asc(),
            ProjectMemoryEntry.confidence.desc(),
            ProjectMemoryEntry.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "total": total,
        "items": [project_memory_to_item(row) for row in rows],
    }


def create_project_memory_entry(
    db: Session,
    *,
    project_id: Optional[int],
    folder_id: Optional[int],
    memory_type: str,
    key: str,
    value: str,
    aliases: Optional[Iterable[str]] = None,
    source_type: str = "manual",
    confidence: float = 1.0,
    status: str = "confirmed",
    remark: Optional[str] = None,
    operator: str = "system",
) -> ProjectMemoryEntry:
    resolved_project_id = resolve_project_id(db, project_id)
    resolved_folder_id = resolve_folder_id(db, resolved_project_id, folder_id) if folder_id else None
    memory_key = _clean_required(key, "记忆键")
    memory_value = _clean_required(value, "记忆值")
    _validate_memory_type(memory_type)
    _validate_status(status)
    _validate_source_type(source_type)
    confidence = _normalize_confidence(confidence)

    existing = _find_active_entry(
        db,
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        memory_type=memory_type,
        key=memory_key,
    )
    if existing:
        raise ProjectMemoryError(t("project_memory.duplicate_type_key"))

    row = ProjectMemoryEntry(
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        memory_type=memory_type,
        memory_key=memory_key,
        memory_value=memory_value,
        aliases_json=json.dumps(_normalize_aliases(aliases), ensure_ascii=False),
        source_type=source_type,
        confidence=confidence,
        status=status,
        remark=remark,
        created_by=operator,
        updated_by=operator,
    )
    db.add(row)
    db.flush()
    return row


def upsert_project_memory_entry(
    db: Session,
    *,
    project_id: Optional[int],
    folder_id: Optional[int],
    memory_type: str,
    key: str,
    value: str,
    aliases: Optional[Iterable[str]] = None,
    source_type: str = "accepted_ai",
    confidence: float = 1.0,
    status: str = "confirmed",
    remark: Optional[str] = None,
    operator: str = "system",
) -> tuple[ProjectMemoryEntry, bool, str]:
    """Create or refresh a project memory item from an accepted user action.

    Manual memory is treated as curated knowledge and is not overwritten by
    accepted-AI feedback. The caller still receives the existing entry so the
    main business action can continue without duplicate-key failures.
    """
    resolved_project_id = resolve_project_id(db, project_id)
    resolved_folder_id = resolve_folder_id(db, resolved_project_id, folder_id) if folder_id else None
    memory_key = _clean_required(key, "记忆键")
    memory_value = _clean_required(value, "记忆值")
    _validate_memory_type(memory_type)
    _validate_status(status)
    _validate_source_type(source_type)
    confidence = _normalize_confidence(confidence)

    existing = _find_active_entry(
        db,
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        memory_type=memory_type,
        key=memory_key,
    )
    if existing:
        if existing.source_type == "manual" and source_type == "accepted_ai":
            return existing, False, "kept_manual"
        existing.memory_value = memory_value
        existing.aliases_json = json.dumps(_normalize_aliases(aliases), ensure_ascii=False)
        existing.source_type = source_type
        existing.confidence = confidence
        existing.status = status
        existing.remark = remark
        existing.updated_by = operator
        existing.updated_at = _now_bjt()
        db.flush()
        return existing, False, "updated"

    row = ProjectMemoryEntry(
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        memory_type=memory_type,
        memory_key=memory_key,
        memory_value=memory_value,
        aliases_json=json.dumps(_normalize_aliases(aliases), ensure_ascii=False),
        source_type=source_type,
        confidence=confidence,
        status=status,
        remark=remark,
        created_by=operator,
        updated_by=operator,
    )
    db.add(row)
    db.flush()
    return row, True, "created"


def update_project_memory_entry(
    db: Session,
    *,
    entry_id: int,
    project_id: Optional[int],
    folder_id: Optional[int],
    memory_type: Optional[str],
    key: Optional[str],
    value: Optional[str],
    aliases: Optional[Iterable[str]],
    source_type: Optional[str],
    confidence: Optional[float],
    status: Optional[str],
    remark: Optional[str],
    folder_id_provided: bool = False,
    operator: str = "system",
) -> ProjectMemoryEntry:
    row = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.id == entry_id,
        ProjectMemoryEntry.is_deleted == 0,
    ).first()
    if not row:
        raise ProjectMemoryError(t("project_memory.entry_not_found"), status_code=404)

    resolved_project_id = resolve_project_id(db, project_id or row.project_id)
    if folder_id_provided:
        resolved_folder_id = resolve_folder_id(db, resolved_project_id, folder_id) if folder_id else None
    else:
        resolved_folder_id = row.folder_id
    next_type = memory_type or row.memory_type
    next_key = _clean_required(key if key is not None else row.memory_key, "记忆键")
    _validate_memory_type(next_type)

    duplicate = _find_active_entry(
        db,
        project_id=resolved_project_id,
        folder_id=resolved_folder_id,
        memory_type=next_type,
        key=next_key,
        exclude_id=row.id,
    )
    if duplicate:
        raise ProjectMemoryError(t("project_memory.duplicate_type_key"))

    row.project_id = resolved_project_id
    row.folder_id = resolved_folder_id
    row.memory_type = next_type
    row.memory_key = next_key
    if value is not None:
        row.memory_value = _clean_required(value, "记忆值")
    if aliases is not None:
        row.aliases_json = json.dumps(_normalize_aliases(aliases), ensure_ascii=False)
    if source_type is not None:
        _validate_source_type(source_type)
        row.source_type = source_type
    if confidence is not None:
        row.confidence = _normalize_confidence(confidence)
    if status is not None:
        _validate_status(status)
        row.status = status
    row.remark = remark
    row.updated_by = operator
    row.updated_at = _now_bjt()
    db.flush()
    return row


def delete_project_memory_entry(
    db: Session,
    *,
    entry_id: int,
    operator: str = "system",
) -> ProjectMemoryEntry:
    row = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.id == entry_id,
        ProjectMemoryEntry.is_deleted == 0,
    ).first()
    if not row:
        raise ProjectMemoryError(t("project_memory.entry_not_found"), status_code=404)
    row.is_deleted = 1
    row.updated_by = operator
    row.updated_at = _now_bjt()
    db.flush()
    return row


def build_project_memory_context(
    db: Session,
    *,
    project_id: Optional[int],
    folder_id: Optional[int] = None,
    memory_types: Optional[Iterable[str]] = None,
    limit: int = 100,
    user: Optional[UserAccount] = None,
) -> dict:
    resolved_project_id = resolve_project_id(db, project_id)
    query = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == resolved_project_id,
        ProjectMemoryEntry.is_deleted == 0,
        ProjectMemoryEntry.status == "confirmed",
    )
    if folder_id:
        query = query.filter(or_(
            ProjectMemoryEntry.folder_id == folder_id,
            ProjectMemoryEntry.folder_id.is_(None),
        ))
    selected_types = [item for item in (memory_types or []) if item]
    for memory_type in selected_types:
        _validate_memory_type(memory_type)
    if selected_types:
        query = query.filter(ProjectMemoryEntry.memory_type.in_(selected_types))
    query = _apply_memory_permission_filter(
        db,
        query,
        user=user,
        project_id=resolved_project_id,
        action="manage_memory",
        requested_folder_id=folder_id,
        include_project_scope_for_folder=True,
    )

    rows = (
        query
        .order_by(
            ProjectMemoryEntry.folder_id.desc(),
            ProjectMemoryEntry.confidence.desc(),
            ProjectMemoryEntry.usage_count.desc(),
            ProjectMemoryEntry.id.desc(),
        )
        .limit(max(1, min(limit, 500)))
        .all()
    )
    items = [project_memory_to_item(row) for row in rows]
    return {
        "project_id": resolved_project_id,
        "items": items,
        "context_text": format_project_memory_context(items),
    }


def _apply_memory_permission_filter(
    db: Session,
    query,
    *,
    user: Optional[UserAccount],
    project_id: int,
    action: str,
    requested_folder_id: Optional[int],
    include_project_scope_for_folder: bool = False,
):
    if user is None or is_admin_scope(user):
        return query
    permitted_folder_ids = list_permitted_folder_ids(
        db,
        user=user,
        project_id=project_id,
        action=action,
    )
    can_manage_project_scope = has_folder_permission(
        db,
        user=user,
        project_id=project_id,
        folder_id=None,
        action=action,
    )
    root_folder_id = get_project_root_folder_id(db, project_id)
    include_unfoldered = can_manage_project_scope or (
        root_folder_id is not None and root_folder_id in permitted_folder_ids
    )
    if include_project_scope_for_folder and requested_folder_id in permitted_folder_ids:
        include_unfoldered = True
    if not permitted_folder_ids and not include_unfoldered:
        return query.filter(false())
    conditions = []
    if permitted_folder_ids:
        conditions.append(ProjectMemoryEntry.folder_id.in_(permitted_folder_ids))
    if include_unfoldered:
        conditions.append(ProjectMemoryEntry.folder_id.is_(None))
    return query.filter(or_(*conditions))


def find_project_memory_match(
    db: Session,
    *,
    project_id: Optional[int],
    folder_id: Optional[int] = None,
    memory_type: str,
    key: str,
    limit: int = 500,
    include_value: bool = False,
) -> Optional[dict]:
    """Find a confirmed project memory item by key or alias.

    Folder memory has priority over project-level memory. When folder_id is not
    provided, only project-level memory is used to avoid leaking another
    department folder's context into the current AI suggestion.
    """
    resolved_project_id = resolve_project_id(db, project_id)
    _validate_memory_type(memory_type)
    normalized_key = _normalize_lookup_key(key)
    if not normalized_key:
        return None

    query = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == resolved_project_id,
        ProjectMemoryEntry.is_deleted == 0,
        ProjectMemoryEntry.status == "confirmed",
        ProjectMemoryEntry.memory_type == memory_type,
    )
    if folder_id:
        query = query.filter(or_(
            ProjectMemoryEntry.folder_id == folder_id,
            ProjectMemoryEntry.folder_id.is_(None),
        ))
    else:
        query = query.filter(ProjectMemoryEntry.folder_id.is_(None))

    rows = (
        query
        .order_by(
            ProjectMemoryEntry.folder_id.desc(),
            ProjectMemoryEntry.confidence.desc(),
            ProjectMemoryEntry.usage_count.desc(),
            ProjectMemoryEntry.id.desc(),
        )
        .limit(max(1, min(limit, 1000)))
        .all()
    )
    for row in rows:
        item = project_memory_to_item(row)
        candidates = [item["key"], *(item.get("aliases") or [])]
        if include_value:
            candidates.append(item["value"])
        if normalized_key in {_normalize_lookup_key(candidate) for candidate in candidates}:
            return item
    return None


def project_memory_to_recommendation(item: dict, *, property_name: str = "display_name") -> dict:
    """Convert a project memory item to an AI recommendation payload."""
    confidence = max(float(item.get("confidence") or 0), 0.9)
    return {
        "property": property_name,
        "value": item["value"],
        "reason": f"来自项目记忆：{item['key']}",
        "confidence": min(confidence, 1.0),
        "source": "project_memory",
        "memory_id": item.get("id"),
    }


def format_project_memory_context(items: list[dict]) -> str:
    lines = []
    for item in items:
        type_label = MEMORY_TYPE_LABELS.get(item["memory_type"], item["memory_type"])
        alias_text = ""
        if item.get("aliases"):
            alias_text = "；别名：" + "、".join(item["aliases"])
        lines.append(f"- [{type_label}] {item['key']} => {item['value']}{alias_text}")
    return "\n".join(lines)


def project_memory_to_item(row: ProjectMemoryEntry) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "folder_id": row.folder_id,
        "memory_type": row.memory_type,
        "key": row.memory_key,
        "value": row.memory_value,
        "aliases": _decode_aliases(row.aliases_json),
        "source_type": row.source_type,
        "confidence": row.confidence,
        "status": row.status,
        "usage_count": row.usage_count,
        "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        "remark": row.remark,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _find_active_entry(
    db: Session,
    *,
    project_id: int,
    folder_id: Optional[int],
    memory_type: str,
    key: str,
    exclude_id: Optional[int] = None,
) -> Optional[ProjectMemoryEntry]:
    query = db.query(ProjectMemoryEntry).filter(
        ProjectMemoryEntry.project_id == project_id,
        ProjectMemoryEntry.memory_type == memory_type,
        ProjectMemoryEntry.memory_key == key,
        ProjectMemoryEntry.is_deleted == 0,
    )
    if folder_id is None:
        query = query.filter(ProjectMemoryEntry.folder_id.is_(None))
    else:
        query = query.filter(ProjectMemoryEntry.folder_id == folder_id)
    if exclude_id:
        query = query.filter(ProjectMemoryEntry.id != exclude_id)
    return query.first()


def _clean_required(value: str, label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ProjectMemoryError(t("project_memory.field_required", label=label))
    return cleaned


def _normalize_lookup_key(value: object) -> str:
    return str(value or "").strip().lower()


def _normalize_aliases(aliases: Optional[Iterable[str]]) -> list[str]:
    result = []
    for alias in aliases or []:
        cleaned = str(alias).strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def _decode_aliases(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(item) for item in data if str(item).strip()]
    except Exception:
        return []
    return []


def _normalize_confidence(value: float) -> float:
    numeric = float(value if value is not None else 1.0)
    if numeric < 0 or numeric > 1:
        raise ProjectMemoryError(t("project_memory.confidence_out_of_range"))
    return numeric


def _validate_memory_type(memory_type: str) -> None:
    if memory_type not in MEMORY_TYPES:
        raise ProjectMemoryError(t("project_memory.unsupported_type"))


def _validate_status(status: str) -> None:
    if status not in MEMORY_STATUSES:
        raise ProjectMemoryError(t("project_memory.unsupported_status"))


def _validate_source_type(source_type: str) -> None:
    if source_type not in SOURCE_TYPES:
        raise ProjectMemoryError(t("project_memory.unsupported_source"))
