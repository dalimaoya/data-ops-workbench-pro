"""认证/身份源配置管理(P3 增量2:让超管在 console 里配 LDAP / OAuth,而非手改数据库)。

配置存 SystemSetting:LDAP → 'ldap_config';OAuth → 'oauth_config:{provider}'。仅超管可读写。
密钥(bind_password / client_secret)读取时一律不回传明文,只回 *_set 布尔;写入时留空=保留原值
(改其它字段不会清掉已配密钥)。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SystemSetting, UserAccount
from app.utils.auth import require_role
from app.services.ldap_auth import LdapConfig, LDAP_CONFIG_KEY
from app.services.oauth_auth import OAuthConfig, OAUTH_CONFIG_PREFIX
from app.i18n import t

router = APIRouter(prefix="/api/auth/config", tags=["认证配置"])

_LDAP_SECRETS = {"bind_password"}
_OAUTH_SECRETS = {"client_secret"}
_LDAP_FIELDS = set(LdapConfig.__dataclass_fields__)   # type: ignore[attr-defined]
_OAUTH_FIELDS = set(OAuthConfig.__dataclass_fields__)  # type: ignore[attr-defined]
_PROVIDER_OK = {"oidc", "dingtalk", "wecom", "feishu"}


def _read(db: Session, key: str) -> Dict[str, Any]:
    row = db.query(SystemSetting).filter(SystemSetting.setting_key == key).first()
    if not row or not row.setting_value:
        return {}
    try:
        d = json.loads(row.setting_value)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write(db: Session, key: str, data: Dict[str, Any]) -> None:
    val = json.dumps(data, ensure_ascii=False)
    row = db.query(SystemSetting).filter(SystemSetting.setting_key == key).first()
    if row:
        row.setting_value = val
    else:
        db.add(SystemSetting(setting_key=key, setting_value=val))
    db.commit()


def _mask(data: Dict[str, Any], secrets: set, defaults: Dict[str, Any]) -> Dict[str, Any]:
    """合并默认值,密钥不回传明文(只给 *_set),其余字段照常返回。"""
    out = dict(defaults)
    out.update(data)
    for s in secrets:
        out[f"{s}_set"] = bool(out.get(s))
        out[s] = ""  # 永不回传明文
    return out


def _merge_for_save(body: Dict[str, Any], existing: Dict[str, Any], fields: set, secrets: set) -> Dict[str, Any]:
    """只保留已知字段;密钥留空=沿用原值(避免编辑别的字段把密钥清空)。"""
    cleaned = {k: v for k, v in (body or {}).items() if k in fields}
    for s in secrets:
        if not str(cleaned.get(s) or "").strip():
            if existing.get(s):
                cleaned[s] = existing[s]
            else:
                cleaned.pop(s, None)
    return cleaned


# ── LDAP ──

@router.get("/ldap")
def get_ldap(db: Session = Depends(get_db), user: UserAccount = Depends(require_role("superadmin"))):
    from dataclasses import asdict
    return _mask(_read(db, LDAP_CONFIG_KEY), _LDAP_SECRETS, asdict(LdapConfig()))


@router.put("/ldap")
def put_ldap(
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("superadmin")),
):
    existing = _read(db, LDAP_CONFIG_KEY)
    cleaned = _merge_for_save(body, existing, _LDAP_FIELDS, _LDAP_SECRETS)
    if cleaned.get("enabled") and "{username}" not in str(cleaned.get("user_filter") or ""):
        raise HTTPException(400, t("auth.ldap_filter_needs_placeholder"))
    _write(db, LDAP_CONFIG_KEY, cleaned)
    from dataclasses import asdict
    return _mask(cleaned, _LDAP_SECRETS, asdict(LdapConfig()))


# ── OAuth(多 provider)──

@router.get("/oauth")
def list_oauth(db: Session = Depends(get_db), user: UserAccount = Depends(require_role("superadmin"))) -> List[dict]:
    from dataclasses import asdict
    defaults = asdict(OAuthConfig())
    rows = db.query(SystemSetting).filter(SystemSetting.setting_key.like(f"{OAUTH_CONFIG_PREFIX}%")).all()
    result = []
    for r in rows:
        provider = r.setting_key[len(OAUTH_CONFIG_PREFIX):]
        try:
            data = json.loads(r.setting_value) if r.setting_value else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        cfg = _mask(data, _OAUTH_SECRETS, defaults)
        cfg["provider"] = provider
        result.append(cfg)
    result.sort(key=lambda c: c.get("provider", ""))
    return result


@router.put("/oauth/{provider}")
def put_oauth(
    provider: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("superadmin")),
):
    if provider not in _PROVIDER_OK:
        raise HTTPException(400, t("auth.oauth_provider_unknown"))
    key = f"{OAUTH_CONFIG_PREFIX}{provider}"
    existing = _read(db, key)
    cleaned = _merge_for_save(body, existing, _OAUTH_FIELDS, _OAUTH_SECRETS)
    cleaned["provider"] = provider  # 以 URL provider 为准
    if cleaned.get("enabled") and not (cleaned.get("allowed_redirect_uris") or []):
        raise HTTPException(400, t("auth.oauth_need_redirect_allowlist"))
    _write(db, key, cleaned)
    from dataclasses import asdict
    out = _mask(cleaned, _OAUTH_SECRETS, asdict(OAuthConfig()))
    out["provider"] = provider
    return out


@router.delete("/oauth/{provider}")
def delete_oauth(
    provider: str,
    db: Session = Depends(get_db),
    user: UserAccount = Depends(require_role("superadmin")),
):
    key = f"{OAUTH_CONFIG_PREFIX}{provider}"
    row = db.query(SystemSetting).filter(SystemSetting.setting_key == key).first()
    if row:
        db.delete(row)
        db.commit()
    return {"detail": t("auth.oauth_config_deleted")}
