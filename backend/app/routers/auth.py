"""Authentication endpoints: login, me, captcha, lockout management."""

import os
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from typing import Optional
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import UserAccount
from app.utils.auth import (
    verify_password, create_access_token, get_current_user,
    hash_password, needs_password_migration, require_role,
)
from app.utils.captcha import generate_captcha, verify_captcha
from app.utils.security_middleware import (
    login_lockout, check_rate_limit,
)
from app.i18n import t
from app.services.unified_auth import (
    AUTH_PLATFORM_BASE_URL,
    PUBLIC_KEY_CACHE_PATH,
    UnifiedAuthError,
    build_wechat_redirect_url,
    verify_token_online,
    check_plugin_license,
    download_public_key,
    verify_token_offline,
)

router = APIRouter(prefix="/api/auth", tags=["认证"])
bearer = HTTPBearer(auto_error=False)

# 微信扫码登录先作为可选联网认证能力保留，默认不启用。
# 后续如果改造成认证插件，可由插件注册这些路由或设置 WECHAT_LOGIN_ENABLED=true 暴露能力。
WECHAT_LOGIN_ENABLED = os.environ.get("WECHAT_LOGIN_ENABLED", "").lower() in {"1", "true", "yes", "on"}


def ensure_wechat_login_enabled():
    if not WECHAT_LOGIN_ENABLED:
        raise HTTPException(status_code=404, detail=t("auth.wechat_login_disabled"))


def ensure_unified_auth_enabled():
    """P0 安全: 统一认证(外部平台 RS256 验签/公钥下载/配置)默认关闭。
    与 utils.auth._UNIFIED_AUTH_ENABLED 同源,关闭时这些端点一律 404 —— 既消除信息泄露面,
    也杜绝‘外部可控写入认证公钥文件’的纵深隐患(public-key/refresh)。"""
    from app.utils.auth import _UNIFIED_AUTH_ENABLED
    if not _UNIFIED_AUTH_ENABLED:
        raise HTTPException(status_code=404, detail=t("auth.unified_auth_disabled"))


class LoginRequest(BaseModel):
    username: str
    password: str
    captcha_id: Optional[str] = None
    captcha_code: Optional[str] = None


class LoginResponse(BaseModel):
    token: str
    username: str
    role: str
    display_name: Optional[str]


class UserInfo(BaseModel):
    id: int
    username: str
    role: str
    display_name: Optional[str]
    status: str


class CaptchaResponse(BaseModel):
    captcha_id: str
    image: str  # base64 png


class UnifiedAuthRedirectResponse(BaseModel):
    redirect_url: str


@router.get("/wechat/redirect-url", response_model=UnifiedAuthRedirectResponse)
async def get_wechat_redirect_url(request: Request):
    ensure_wechat_login_enabled()
    callback_url = f"{request.base_url}auth/callback"
    redirect_url = await build_wechat_redirect_url(callback_url)
    return UnifiedAuthRedirectResponse(redirect_url=redirect_url)


class WechatQRParams(BaseModel):
    appid: str
    redirect_uri: str
    state: str
    scope: str = "snsapi_login"


@router.get("/wechat/qr-params")
async def get_wechat_qr_params(request: Request):
    """Return params for embedding WeChat QR login via WxLogin JS SDK."""
    ensure_wechat_login_enabled()
    callback_url = f"{request.base_url}auth/callback"
    try:
        redirect_url = await build_wechat_redirect_url(callback_url)
    except UnifiedAuthError:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=t("auth.platform_connect_failed", error=str(e)[:100]))
    # Parse state from the redirect URL returned by auth platform
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(redirect_url)
    qs = parse_qs(parsed.query)
    state = qs.get("state", [""])[0]
    appid = qs.get("appid", [""])[0]
    redirect_uri = qs.get("redirect_uri", [""])[0]
    if not appid:
        raise HTTPException(status_code=502, detail=t("auth.redirect_missing_appid"))
    return WechatQRParams(appid=appid, redirect_uri=redirect_uri, state=state)


@router.get("/network-check")
async def network_check():
    """Check if the unified auth platform is reachable."""
    if not WECHAT_LOGIN_ENABLED:
        return {"online": False, "wechat_login_enabled": False}

    import httpx
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.head(f"{AUTH_PLATFORM_BASE_URL}/api/auth/verify")
            return {"online": resp.status_code in (200, 401, 403), "wechat_login_enabled": True}
    except Exception:
        return {"online": False, "wechat_login_enabled": True}


@router.get("/check-update")
async def check_update():
    """Check for new version from Gitee releases. Manual trigger only."""
    import httpx
    import os

    current_version = "0.0.0"
    # Try DATA_OPS_BASE_DIR first (set by app_entry.py in packaged mode), then fallback to source layout
    base_dir = os.environ.get('DATA_OPS_BASE_DIR')
    if not base_dir:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    for candidate in [
        os.path.join(base_dir, "version.txt"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "version.txt"),
    ]:
        if os.path.exists(candidate):
            with open(candidate) as f:
                v = f.read().strip()
                if v:
                    current_version = v
                    break

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://gitee.com/api/v5/repos/dalimaoya/data-ops-workbench/releases/latest"
            )
            if resp.status_code == 200:
                data = resp.json()
                latest_version = (data.get("tag_name") or "").lstrip("v")
                return {
                    "current_version": current_version,
                    "latest_version": latest_version,
                    "has_update": latest_version > current_version if latest_version else False,
                    "release_name": data.get("name"),
                    "release_url": data.get("html_url"),
                    "release_body": data.get("body", "")[:500],
                    "published_at": data.get("created_at"),
                }
            return {
                "current_version": current_version,
                "latest_version": None,
                "has_update": False,
                "error": "无法获取版本信息",
            }
    except Exception as e:
        return {
            "current_version": current_version,
            "latest_version": None,
            "has_update": False,
            "error": f"网络不可用：{str(e)[:100]}",
        }


@router.get("/verify")
async def remote_verify(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
    ensure_unified_auth_enabled()
    if not credentials:
        raise HTTPException(status_code=401, detail=t("auth.token_missing"))
    return await verify_token_online(credentials.credentials)


@router.get("/offline-verify")
async def offline_verify(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
    ensure_unified_auth_enabled()
    if not credentials:
        raise HTTPException(status_code=401, detail=t("auth.token_missing"))
    return await verify_token_offline(credentials.credentials)


@router.post("/public-key/refresh")
async def refresh_public_key(user=Depends(require_role("superadmin"))):
    # P0 安全: 写认证公钥到磁盘是高敏感操作,既要统一认证启用、又要超管身份。
    ensure_unified_auth_enabled()
    key = await download_public_key(force=True)
    return {"cached": True, "path": PUBLIC_KEY_CACHE_PATH, "length": len(key)}


@router.get("/platform-config")
def get_unified_auth_platform_config(request: Request):
    ensure_unified_auth_enabled()
    return {
        "provider": "auth-platform",
        "base_url": AUTH_PLATFORM_BASE_URL,
        "callback_url": f"{request.base_url}auth/callback",
        "public_key_cache_path": PUBLIC_KEY_CACHE_PATH,
        "wechat_login_enabled": WECHAT_LOGIN_ENABLED,
    }


@router.get("/captcha", response_model=CaptchaResponse)
def get_captcha(request: Request):
    """Generate a captcha image for login."""
    # Rate limit captcha generation
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit("captcha", client_ip):
        raise HTTPException(status_code=429, detail=t("auth.rate_limited"))
    
    captcha_id, _code, b64_image = generate_captcha()
    return CaptchaResponse(captcha_id=captcha_id, image=b64_image)


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    # Rate limit login attempts by IP
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit("login", client_ip):
        raise HTTPException(status_code=429, detail=t("auth.rate_limited"))
    
    # Verify captcha first
    if not req.captcha_id or not req.captcha_code:
        raise HTTPException(status_code=400, detail=t("auth.captcha_required"))
    if not verify_captcha(req.captcha_id, req.captcha_code):
        raise HTTPException(status_code=400, detail=t("auth.captcha_invalid"))
    
    # Check if account is locked
    if login_lockout.is_locked(req.username):
        lock_info = login_lockout.get_lock_info(req.username)
        raise HTTPException(
            status_code=403,
            detail=t("auth.account_locked", minutes=lock_info.get("remaining_seconds", 900) // 60 + 1),
        )

    # P3 OA: 若启用了 LDAP/AD,先试外部认证;成功即映射到本地账号并签本地 JWT。
    # 未配置 LDAP → authenticate_via_ldap 立即返回 None(登录流不变,默认零回归)。
    # 外部不命中(本地账号如默认管理员、或密码不对)/服务器故障 → 回落下面的本地密码路径,避免锁死。
    from app.services.ldap_auth import authenticate_via_ldap, LdapAuthError
    try:
        ldap_user = authenticate_via_ldap(db, req.username, req.password)
    except LdapAuthError:
        ldap_user = None
    if ldap_user is not None:
        login_lockout.reset(req.username)
        from app.models import _now_bjt
        ldap_user.last_login_at = _now_bjt()
        db.commit()
        token = create_access_token({"sub": ldap_user.username, "role": ldap_user.role, "tv": ldap_user.token_version or 0})
        return LoginResponse(token=token, username=ldap_user.username, role=ldap_user.role, display_name=ldap_user.display_name)

    user = db.query(UserAccount).filter(
        UserAccount.username == req.username,
        UserAccount.status == "enabled",
    ).first()
    
    if not user or not verify_password(req.password, user.password_hash):
        # Record failure
        remaining = login_lockout.record_failure(req.username)
        if remaining == 0:
            raise HTTPException(
                status_code=403,
                detail=t("auth.account_locked", minutes=15),
            )
        raise HTTPException(
            status_code=401,
            detail=t("auth.credentials_invalid"),
        )
    
    # Successful login - reset lockout counter
    login_lockout.reset(req.username)
    
    # Auto-migrate legacy password hash to bcrypt
    if needs_password_migration(user.password_hash):
        user.password_hash = hash_password(req.password)
    
    # v3.6: Record last login time
    from app.models import _now_bjt
    user.last_login_at = _now_bjt()
    db.commit()
    
    token = create_access_token({"sub": user.username, "role": user.role, "tv": user.token_version or 0})
    return LoginResponse(
        token=token,
        username=user.username,
        role=user.role,
        display_name=user.display_name,
    )


@router.get("/me", response_model=UserInfo)
def get_me(user: UserAccount = Depends(get_current_user)):
    return UserInfo(
        id=user.id,
        username=user.username,
        role=user.role,
        display_name=user.display_name,
        status=user.status,
    )


@router.get("/me/permissions")
def get_my_permissions(
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户的权限点(动作上限)。供前端做菜单/按钮显隐(仅 UX,真鉴权仍在后端各路由)。
    is_admin=管理员域(通吃);否则返回该角色解析后的 action 集合(含自定义角色,db-aware)。
    前端应与 capability(功能开关)做 AND 组合。"""
    from app.services.project_permissions import (
        role_allowed_actions, is_admin_scope, PROJECT_PERMISSION_ACTIONS,
    )
    is_admin = is_admin_scope(user)
    actions = (
        sorted(PROJECT_PERMISSION_ACTIONS) if is_admin
        else sorted(role_allowed_actions(user.role, db))
    )
    return {"role": user.role, "is_admin": is_admin, "actions": actions}


# ─────────────────────────────────────────────
# Login Lockout Management (admin only)
# ─────────────────────────────────────────────

@router.get("/lockout/{username}")
def get_lockout_status(
    username: str,
    user: UserAccount = Depends(require_role("admin")),
):
    """Get lock status for a user account."""
    info = login_lockout.get_lock_info(username)
    return info


@router.post("/lockout/{username}/unlock")
def unlock_account(
    username: str,
    user: UserAccount = Depends(require_role("admin")),
):
    """Manually unlock a locked account."""
    login_lockout.unlock(username)
    return {"detail": f"账号 {username} 已解锁"}
