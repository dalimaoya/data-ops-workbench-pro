import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LicenseGrant, ProjectSpace, UserAccount, _now_bjt
from app.services.unified_auth import check_plugin_license
from app.utils.auth import require_role, get_current_user
from app.utils.audit import log_operation
from app.domains.license import fingerprint as fp
from app.domains.license import gate
from app.domains.license.verify import PRODUCT, verify_license_signature
from app.i18n import t

router = APIRouter(prefix="/api/license", tags=["统一认证授权"])
bearer = HTTPBearer(auto_error=False)


@router.get("/check")
async def license_check(
    plugin: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
):
    if not credentials:
        raise HTTPException(status_code=401, detail=t("license.missing_token"))
    return await check_plugin_license(credentials.credentials, plugin)


# ── P6: offline license admin (status / import / fingerprint) ──

def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _status_payload(db: Session) -> dict:
    state = gate.get_license_state(db)
    current_fp = fp.compute_fingerprint()
    row = gate.get_active_license(db)
    bound_fp = row.fingerprint if row else None
    return {
        "state": "none" if not state.present else state.status,
        "stage": state.stage,
        "license_no": state.license_no,
        "fingerprint_current": current_fp,
        "fingerprint_bound": bound_fp,
        "fingerprint_match": True if bound_fp == "*" else ((bound_fp == current_fp) if bound_fp else None),
        "issued_at": row.issued_at.isoformat() if row and row.issued_at else None,
        "expires_at": state.expires_at.isoformat() if state.expires_at else None,
        "grace_until": state.grace_until.isoformat() if state.grace_until else None,
        "grace_days": row.grace_days if row else None,
        "modules": sorted(state.modules),
        "plugin_keys": sorted(state.plugin_keys),
        "feature_flags": state.feature_flags,
        "quota": {
            "projects": {
                "used": db.query(ProjectSpace).filter(ProjectSpace.is_deleted == 0).count(),
                "limit": state.max_projects,
            },
            "users": {"used": db.query(UserAccount).count(), "limit": state.max_users},
        },
    }


@router.get("/status")
def license_status(db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    return _status_payload(db)


@router.get("/fingerprint")
def license_fingerprint(db: Session = Depends(get_db), user: UserAccount = Depends(require_role("admin"))):
    info = fp.describe_fingerprint()
    return info


@router.get("/state-lite")
def license_state_lite(db: Session = Depends(get_db), user: UserAccount = Depends(get_current_user)):
    """全局横幅用:任意登录用户可读的最小非敏感授权态(无指纹/配额/模块明细)。"""
    st = gate.get_license_state(db)
    return {
        "state": "none" if not st.present else st.status,
        "stage": st.stage,
        "expires_at": st.expires_at.isoformat() if st.expires_at else None,
        "grace_until": st.grace_until.isoformat() if st.grace_until else None,
    }


def import_license_doc(db: Session, *, user, doc: dict) -> dict:
    """Verify + persist a parsed license document. Raises HTTPException on bad input."""
    body = doc.get("body")
    signature = doc.get("signature")
    if not isinstance(body, dict) or not signature:
        raise HTTPException(400, t("license.file_missing_body_or_signature"))
    if body.get("product") != PRODUCT:
        raise HTTPException(400, t("license.product_mismatch"))
    if not verify_license_signature(body, signature):
        log_operation(db, "授权管理", "verify_fail", "failed",
                      target_code=str(body.get("license_no") or ""),
                      message=t("license.signature_failed"), operator=user.username)
        db.commit()
        raise HTTPException(400, t("license.signature_failed"))

    license_no = str(body.get("license_no") or "")
    fp_ok = gate.fingerprint_ok_for(body)  # 含通配 '*' / servers[] 多机 / 标量

    # supersede other active licenses of this product (keep history soft-deleted)
    for old in db.query(LicenseGrant).filter(
        LicenseGrant.product == body["product"],
        LicenseGrant.license_no != license_no,
        LicenseGrant.is_deleted == 0,
    ).all():
        old.is_deleted = 1

    row = db.query(LicenseGrant).filter(LicenseGrant.license_no == license_no).first()
    op_type = "reimport" if row is not None else "import"
    if row is None:
        row = LicenseGrant(license_no=license_no)
        db.add(row)
    row.product = body["product"]
    # 绑定指纹列(单值,供 /status 展示):标量优先;v2 多机命中则存本机指纹
    row.fingerprint = body.get("machine_fingerprint") or (fp.compute_fingerprint() if fp_ok else "")
    row.max_projects = body.get("max_projects")
    row.max_users = body.get("max_users")
    row.modules_json = json.dumps(body.get("modules") or [])
    row.plugin_keys = json.dumps(body.get("plugin_keys") or [])
    row.feature_flags_json = json.dumps(body.get("feature_flags") or {})
    row.issued_at = _parse_dt(body.get("issued_at")) or _now_bjt()
    row.expires_at = _parse_dt(body.get("expires_at"))
    row.grace_days = int(body.get("grace_days") or 7)
    row.signature = signature
    row.status = "active" if fp_ok else "invalid"
    row.raw_payload_json = json.dumps(body, ensure_ascii=False)
    row.is_deleted = 0
    row.imported_by = user.username
    row.updated_by = user.username

    log_operation(
        db, "授权管理", op_type if fp_ok else "fingerprint_mismatch",
        "success" if fp_ok else "blocked", target_code=license_no,
        message=f"导入 license（指纹{'匹配' if fp_ok else '不符'}）", operator=user.username,
    )
    db.commit()
    gate.clear_license_cache()
    state = gate.get_license_state(db)
    return {
        "success": True,
        "state": "none" if not state.present else state.status,
        "license_no": license_no,
        "fingerprint_match": fp_ok,
        "expires_at": state.expires_at.isoformat() if state.expires_at else None,
    }


@router.post("/import")
def license_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("admin")),
):
    try:
        doc = json.loads(file.file.read())
    except Exception:
        raise HTTPException(400, t("license.file_format_invalid"))
    return import_license_doc(db, user=user, doc=doc)
