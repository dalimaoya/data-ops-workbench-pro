"""JWT authentication, bcrypt password hashing, and role-based access control."""

import os
import sys
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.database import get_db, DATA_DIR
from app.models import UserAccount, _now_bjt
from app.i18n import t

# ─────────────────────────────────────────────
# JWT Secret Key Management
# ─────────────────────────────────────────────

_DEFAULT_SECRET = "data-ops-workbench-secret-key-2026"
_JWT_KEY_FILE = os.path.join(DATA_DIR, "jwt_secret.key")


def _load_jwt_secret() -> str:
    """Load JWT secret with priority: env var > file > auto-generate > default."""
    # 1. Environment variable takes highest priority
    env_secret = os.environ.get("JWT_SECRET")
    if env_secret and env_secret != _DEFAULT_SECRET:
        return env_secret
    
    # 2. Try to load from file
    if os.path.exists(_JWT_KEY_FILE):
        try:
            with open(_JWT_KEY_FILE, "r") as f:
                key = f.read().strip()
            if key and key != _DEFAULT_SECRET:
                return key
        except Exception:
            pass
    
    # 3. Auto-generate and save
    try:
        key = secrets.token_urlsafe(64)
        os.makedirs(os.path.dirname(_JWT_KEY_FILE), exist_ok=True)
        with open(_JWT_KEY_FILE, "w") as f:
            f.write(key)
        os.chmod(_JWT_KEY_FILE, 0o600)
        print(f"[安全] JWT 密钥已自动生成并保存到 {_JWT_KEY_FILE}")
        return key
    except Exception as e:
        # P0 安全: 绝不回落到硬编码默认密钥(否则任何人可伪造 superadmin token)。
        # 无法获取/持久化密钥时直接 fail-fast,让部署方显式注入 JWT_SECRET 或修好密钥文件目录。
        raise RuntimeError(
            f"无法获取或持久化 JWT 密钥:请设置环境变量 JWT_SECRET,或确保 {_JWT_KEY_FILE} 所在目录可写。"
            f"(已拒绝使用硬编码默认密钥以防 token 伪造) 原始错误: {e}"
        ) from e


SECRET_KEY = _load_jwt_secret()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24

# P0 安全: 仅当显式启用统一认证(老 data-ops 微信扫码 SaaS)时,才接受外部平台 RS256 token。
# 默认关闭 —— 否则磁盘上一旦存在 data/auth/jwt_public.pem,任何被该公钥验签的外部 token
# 都能无密码登录为 superadmin(get_current_user 的 unified-auth 分支)。与 WECHAT_LOGIN_ENABLED 同源语义:
# 微信扫码登录本就默认关,接受其 RS256 token 自然也应默认关。
_UNIFIED_AUTH_ENABLED = os.environ.get("UNIFIED_AUTH_ENABLED", "").lower() in {"1", "true", "yes", "on"}

security = HTTPBearer(auto_error=False)

# ─────────────────────────────────────────────
# Password Hashing with bcrypt
# ─────────────────────────────────────────────

# Legacy salt for SHA256 migration
_LEGACY_SALT = "data-ops-workbench-salt"


def _bcrypt_secret(password: str) -> bytes:
    """bcrypt 单次最多处理 72 字节;超长按字节截断(与历史 passlib 行为一致,
    保证旧 hash 仍可校验)。"""
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    """Hash a password using bcrypt (rounds=12)."""
    return bcrypt.hashpw(_bcrypt_secret(password), bcrypt.gensalt(rounds=12)).decode("utf-8")


def _legacy_hash(password: str) -> str:
    """Compute legacy SHA256 hash for migration check."""
    return hashlib.sha256(f"{_LEGACY_SALT}{password}".encode()).hexdigest()


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a password against a hash.

    Supports both bcrypt and legacy SHA256 hashes.
    For legacy hashes, returns True but the caller should trigger migration.
    """
    # Try bcrypt first (bcrypt hashes start with $2b$ or $2a$)
    if hashed.startswith(("$2b$", "$2a$", "$2y$")):
        try:
            return bcrypt.checkpw(_bcrypt_secret(plain), hashed.encode("utf-8"))
        except (ValueError, TypeError):
            return False

    # Legacy SHA256 check
    return _legacy_hash(plain) == hashed


def needs_password_migration(hashed: str) -> bool:
    """Check if a password hash needs to be migrated to bcrypt."""
    return not hashed.startswith(("$2b$", "$2a$", "$2y$"))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = _now_bjt() + (expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def _load_unified_auth_public_key() -> Optional[str]:
    """Load the unified auth platform's RS256 public key for verifying platform JWT tokens.

    P0 安全: 统一认证未显式启用时一律返回 None —— 即便磁盘上存在公钥文件,decode_token 也不会
    走 RS256 旁路,杜绝外部 token 免密登录为 superadmin。需要老微信扫码/统一认证时设 UNIFIED_AUTH_ENABLED=1。
    """
    if not _UNIFIED_AUTH_ENABLED:
        return None
    key_path = os.path.join(DATA_DIR, "auth", "jwt_public.pem")
    if os.path.exists(key_path):
        try:
            with open(key_path, "r") as f:
                return f.read().strip()
        except Exception:
            pass
    return None


def decode_token(token: str) -> dict:
    # Try local HS256 token first
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        payload["_auth_source"] = "local"
        return payload
    except JWTError:
        pass

    # Try unified auth platform RS256 token
    public_key = _load_unified_auth_public_key()
    if public_key:
        try:
            payload = jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                audience="data-ops-workbench",
                options={"verify_iss": False},
            )
            payload["_auth_source"] = "unified-auth"
            return payload
        except JWTError:
            pass

    raise HTTPException(status_code=401, detail=t("auth.token_invalid_expired"))


def _ensure_trial_activation_on_wechat_bind(db: Session, account_id: str | None) -> None:
    """Create a 30-day trial activation on first WeChat bind, if none exists."""
    from app.models import TrialActivation, _now_bjt
    from datetime import timedelta
    try:
        now = _now_bjt()
        now_naive = now.replace(tzinfo=None)
        existing = db.query(TrialActivation).filter(
            TrialActivation.expires_at > now_naive
        ).first()
        if not existing:
            trial = TrialActivation(
                activation_type="wechat",
                activated_at=now_naive,
                expires_at=now_naive + timedelta(days=30),
                account_id=str(account_id) if account_id else None,
            )
            db.add(trial)
            db.commit()
    except Exception:
        pass


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> UserAccount:
    """Extract current user from JWT token. Supports local and unified auth tokens."""
    if not credentials:
        raise HTTPException(status_code=401, detail=t("auth.no_credentials"))
    payload = decode_token(credentials.credentials)
    auth_source = payload.get("_auth_source", "local")

    if auth_source == "unified-auth":
        # Unified auth token: bind first WeChat scan to superadmin, then verify subsequent scans
        unionid = payload.get("unionid")
        account_id = payload.get("account_id") or payload.get("sub") or payload.get("openid") or payload.get("user_id")
        superadmin = db.query(UserAccount).filter(
            UserAccount.role == "superadmin",
            UserAccount.status == "enabled",
        ).first()
        if not superadmin:
            raise HTTPException(status_code=401, detail=t("auth.user_not_found_disabled"))

        if not superadmin.wechat_unionid:
            # First scan: bind this WeChat to superadmin and trigger trial
            superadmin.wechat_unionid = unionid
            db.commit()
            _ensure_trial_activation_on_wechat_bind(db, account_id)
        elif unionid and superadmin.wechat_unionid != unionid:
            # Different WeChat trying to login as superadmin
            raise HTTPException(status_code=403, detail=t("auth.wechat_not_bound_admin"))

        return superadmin

    # Local token
    username = payload.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail=t("auth.token_invalid"))
    user = db.query(UserAccount).filter(
        UserAccount.username == username,
        UserAccount.status == "enabled",
    ).first()
    if not user:
        raise HTTPException(status_code=401, detail=t("auth.user_not_found_disabled"))
    # P0 安全: token 携带签发时的 token_version,与库中当前值不一致即失效(改密/强制下线生效)。
    # 旧 token 无 tv → 视为 0,与默认 0 相符,不会误伤存量会话。
    if (payload.get("tv") or 0) != (user.token_version or 0):
        raise HTTPException(status_code=401, detail=t("auth.token_invalid_expired"))
    return user


def require_role(*roles: str):
    """Dependency: require user has one of the given roles.
    superadmin passes any role check automatically."""
    def checker(user: UserAccount = Depends(get_current_user)):
        if user.role == "superadmin":
            return user
        if user.role not in roles:
            raise HTTPException(status_code=403, detail=t("auth.insufficient_role", roles=', '.join(roles)))
        return user
    return checker


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[UserAccount]:
    """Get user if token present, else None (for backward compat)."""
    if not credentials:
        return None
    try:
        return get_current_user(credentials, db)
    except HTTPException:
        return None


def get_current_user_optional(request: Request, db: Session) -> Optional[UserAccount]:
    """Extract current user from request Authorization header without FastAPI Depends.
    Returns None if no token or invalid token."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[7:]
    try:
        payload = decode_token(token)
    except Exception:
        return None
    auth_source = payload.get("_auth_source", "local")
    if auth_source == "unified-auth":
        superadmin = db.query(UserAccount).filter(
            UserAccount.role == "superadmin",
            UserAccount.status == "enabled",
        ).first()
        return superadmin
    username = payload.get("sub")
    if not username:
        return None
    user = db.query(UserAccount).filter(
        UserAccount.username == username,
        UserAccount.status == "enabled",
    ).first()
    if user and (payload.get("tv") or 0) != (user.token_version or 0):
        return None
    return user


def init_default_admin(db: Session):
    """Create default superadmin user if not exists. Migrate existing admin→superadmin."""
    existing = db.query(UserAccount).filter(UserAccount.username == "admin").first()
    if not existing:
        admin = UserAccount(
            username="admin",
            password_hash=hash_password("dalimaoya"),
            role="superadmin",
            display_name="超级管理员",
            status="enabled",
        )
        db.add(admin)
        db.commit()
    elif existing.role == "admin":
        # Migrate existing admin to superadmin
        existing.role = "superadmin"
        db.commit()
