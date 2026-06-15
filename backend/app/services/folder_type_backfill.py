"""One-time backfill of project folder_type for the v6 role-projected IA.

Existing folders were all created with folder_type="data". The fill workbench
tree does NOT depend on folder_type (it filters by fill permission), but
folder_type drives display classification/sorting, so we mark folders that
actually carry form-fill resources as "business".

Conservative by design: only folders still at the default "data" are upgraded;
folders explicitly set to fill/department/business/etc. are never overwritten.
Idempotent — running twice changes nothing the second time.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models import FormFillTask, ProjectFolder, ProjectForm, ProjectResourceBinding

DEFAULT_FOLDER_TYPE = "data"
FILL_FOLDER_TYPE = "business"
_FORM_BINDING_TYPES = ("form", "form_task")


def _fill_bearing_folder_ids(db: Session) -> set[int]:
    """Folder ids that carry any form-fill resource (form / form-task / binding)."""
    ids: set[int] = set()

    for (fid,) in db.query(ProjectForm.folder_id).filter(ProjectForm.folder_id.isnot(None)).all():
        ids.add(int(fid))

    for (fid,) in (
        db.query(ProjectResourceBinding.folder_id)
        .filter(
            ProjectResourceBinding.is_deleted == 0,
            ProjectResourceBinding.resource_type.in_(_FORM_BINDING_TYPES),
            ProjectResourceBinding.folder_id.isnot(None),
        )
        .all()
    ):
        ids.add(int(fid))

    for (raw,) in (
        db.query(FormFillTask.target_folder_ids_json)
        .filter(FormFillTask.target_folder_ids_json.isnot(None))
        .all()
    ):
        try:
            for fid in json.loads(raw):
                ids.add(int(fid))
        except (ValueError, TypeError):
            continue

    return ids


def backfill_folder_types(db: Session, *, dry_run: bool = False) -> Dict[str, Any]:
    """Upgrade default-typed folders that bear form-fill resources to 'business'.

    Returns a report; commits only when something changed and dry_run is False.
    """
    folders = db.query(ProjectFolder).all()
    fill_ids = _fill_bearing_folder_ids(db)

    changes = []
    for folder in folders:
        if folder.id in fill_ids and folder.folder_type == DEFAULT_FOLDER_TYPE:
            changes.append({
                "id": folder.id,
                "name": folder.folder_name,
                "path": getattr(folder, "path", None),
            })
            if not dry_run:
                folder.folder_type = FILL_FOLDER_TYPE

    if changes and not dry_run:
        db.commit()

    return {
        "dry_run": dry_run,
        "scanned": len(folders),
        "fill_bearing": len(fill_ids),
        "updated": len(changes),
        "changes": changes,
    }
