"""OA OAuth2/OIDC 登录端点(P3:钉钉/企微/飞书/客户 IdP 通用)。

两步:authorize-url(前端拿去发起扫码/跳转)→ callback(上游回调带 code,后端换 token+拉 userinfo→
映射本地账号→签本地 JWT)。provider 未配置/关闭 → 404(零攻击面)。

CSRF:state 用 HMAC(SECRET_KEY) 无状态签名(含 provider + nonce + 过期),回调强校验,防伪造回调。
注:callback 当前返回 token JSON;真实浏览器跳转的"回前端页"封装属增量2(前端集成)。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import _now_bjt
from app.utils.auth import SECRET_KEY, create_access_token
from app.services.oauth_auth import (
    get_oauth_config, build_authorize_url, authenticate_via_oauth, OAuthError,
    is_redirect_uri_allowed,
)
from app.i18n import t

router = APIRouter(prefix="/api/auth/oauth", tags=["OA 登录"])

_STATE_TTL = 600  # state 有效期 10 分钟


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(payload_b64: str) -> str:
    return hmac.new(SECRET_KEY.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()


def _ruri_hash(redirect_uri: str) -> str:
    return hashlib.sha256((redirect_uri or "").encode()).hexdigest()[:16]


def make_state(provider: str, redirect_uri: str, now_ts: int) -> str:
    payload = _b64e(json.dumps({
        "p": provider, "r": _ruri_hash(redirect_uri), "n": secrets.token_urlsafe(8), "e": now_ts + _STATE_TTL,
    }).encode())
    return f"{payload}.{_sign(payload)}"


def check_state(state: str, provider: str, redirect_uri: str, now_ts: int) -> bool:
    if not state or "." not in state:
        return False
    payload, _, sig = state.rpartition(".")
    if not hmac.compare_digest(sig, _sign(payload)):
        return False  # 签名不符 → 伪造/篡改
    try:
        data = json.loads(_b64d(payload))
    except Exception:
        return False
    exp = data.get("e")
    # provider 绑定 + 未过期 + redirect_uri 与授权时一致(防回调期掉包)
    return (
        data.get("p") == provider
        and data.get("r") == _ruri_hash(redirect_uri)
        and isinstance(exp, (int, float)) and exp >= now_ts
    )


@router.get("/{provider}/authorize-url")
def authorize_url(provider: str, redirect_uri: str = Query(...), db: Session = Depends(get_db)):
    cfg = get_oauth_config(db, provider)
    if cfg is None:
        raise HTTPException(status_code=404, detail=t("auth.oauth_provider_disabled"))
    if not is_redirect_uri_allowed(cfg, redirect_uri):
        raise HTTPException(status_code=400, detail=t("auth.oauth_redirect_uri_invalid"))
    state = make_state(provider, redirect_uri, int(time.time()))
    return {"authorize_url": build_authorize_url(cfg, state=state, redirect_uri=redirect_uri), "state": state}


@router.get("/{provider}/callback")
def callback(
    provider: str,
    code: str = Query(...),
    state: str = Query(...),
    redirect_uri: str = Query(...),
    db: Session = Depends(get_db),
):
    cfg = get_oauth_config(db, provider)
    if cfg is None:
        raise HTTPException(status_code=404, detail=t("auth.oauth_provider_disabled"))
    if not is_redirect_uri_allowed(cfg, redirect_uri):
        raise HTTPException(status_code=400, detail=t("auth.oauth_redirect_uri_invalid"))
    if not check_state(state, provider, redirect_uri, int(time.time())):
        raise HTTPException(status_code=400, detail=t("auth.oauth_state_invalid"))
    try:
        user = authenticate_via_oauth(db, provider, code, redirect_uri)
    except OAuthError:
        raise HTTPException(status_code=502, detail=t("auth.oauth_upstream_error"))
    if user is None:
        raise HTTPException(status_code=401, detail=t("auth.oauth_login_failed"))
    user.last_login_at = _now_bjt()
    db.commit()
    token = create_access_token({"sub": user.username, "role": user.role, "tv": user.token_version or 0})
    return {"token": token, "username": user.username, "role": user.role, "display_name": user.display_name}
