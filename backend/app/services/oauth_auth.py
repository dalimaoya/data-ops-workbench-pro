"""通用 OAuth2 / OIDC 授权码登录适配器(P3 OA:钉钉 / 企微 / 飞书 / 客户既有 IdP 共用一套)。

一个适配器按配置覆盖所有 OAuth2 上游:授权码换 token → 拉 userinfo → 字段映射成 ExternalIdentity →
复用 external_identity 的安全映射建/登本地账号 → 本地签 JWT。下游鉴权全不变。

凭证后填:配置存 SystemSetting('oauth_config:{provider}'),未配置 → 该 provider 关闭(端点 404)。
可测试:HTTP 调用经 http_post/http_get 注入(测试给假响应),真实走 httpx(lazy import)。
厂商差异(钉钉 accessToken 驼峰、userinfo 嵌套等)用 token_field + 字段名配置吸收;更深的非标准
形态留待各家凭证到位时按 provider 增薄适配(框架已就位)。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, List, Optional
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from app.models import UserAccount, SystemSetting
from app.services.external_identity import (
    ExternalIdentity, map_external_identity_to_account, safe_role,
)

OAUTH_CONFIG_PREFIX = "oauth_config:"


class OAuthError(Exception):
    """token 交换 / userinfo 拉取等基础设施故障(区别于"没拿到身份"=返回 None)。"""


@dataclass
class OAuthConfig:
    enabled: bool = False
    provider: str = "oidc"                 # oidc / dingtalk / wecom / feishu
    authorize_url: str = ""
    token_url: str = ""
    userinfo_url: str = ""
    client_id: str = ""
    client_secret: str = ""
    scope: str = "openid profile"
    token_field: str = "access_token"      # 厂商差异:钉钉 v1.0 用 accessToken
    id_field: str = "sub"                  # userinfo 中的稳定 id 字段
    username_field: str = "preferred_username"
    display_name_field: str = "name"
    email_field: str = "email"
    department_field: str = "department"
    default_role: str = "viewer"
    allowed_redirect_uris: List[str] = field(default_factory=list)  # 精确白名单;为空=拒绝所有(fail-closed)

    @staticmethod
    def from_dict(d: dict) -> "OAuthConfig":
        known = {f for f in OAuthConfig.__dataclass_fields__}  # noqa
        return OAuthConfig(**{k: v for k, v in (d or {}).items() if k in known})

    @property
    def safe_default_role(self) -> str:
        return safe_role(self.default_role)


def is_redirect_uri_allowed(config: OAuthConfig, redirect_uri: str) -> bool:
    """redirect_uri 必须命中配置的精确白名单(防授权码被引导到攻击者站点)。白名单为空=拒绝所有。"""
    return bool(redirect_uri) and redirect_uri in (config.allowed_redirect_uris or [])


HttpPost = Callable[[str, dict], dict]          # (token_url, form_data) -> json dict
HttpGet = Callable[[str, str], dict]            # (userinfo_url, access_token) -> json dict


def build_authorize_url(config: OAuthConfig, *, state: str, redirect_uri: str) -> str:
    params = {
        "client_id": config.client_id,
        "response_type": "code",
        "scope": config.scope,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    sep = "&" if "?" in (config.authorize_url or "") else "?"
    return f"{config.authorize_url}{sep}{urlencode(params)}"


def exchange_code(config: OAuthConfig, code: str, redirect_uri: str, *, http_post: Optional[HttpPost] = None) -> str:
    post = http_post or _default_post
    resp = post(config.token_url, {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": config.client_id,
        "client_secret": config.client_secret,
        "redirect_uri": redirect_uri,
    })
    token = (resp or {}).get(config.token_field) or (resp or {}).get("access_token")
    if not token:
        raise OAuthError(f"token 响应缺少 {config.token_field}")
    return str(token)


def fetch_userinfo(config: OAuthConfig, access_token: str, *, http_get: Optional[HttpGet] = None) -> dict:
    get = http_get or _default_get
    info = get(config.userinfo_url, access_token)
    if not isinstance(info, dict):
        raise OAuthError("userinfo 响应不是 JSON 对象")
    return info


def map_userinfo(config: OAuthConfig, info: dict) -> ExternalIdentity:
    def f(key: str) -> Optional[str]:
        v = info.get(key)
        return None if v is None else str(v)

    external_id = f(config.id_field) or ""
    username = f(config.username_field) or external_id
    return ExternalIdentity(
        external_idp=config.provider,
        external_id=external_id,
        username=username,
        display_name=f(config.display_name_field),
        email=f(config.email_field),
        department_code=f(config.department_field),
        raw=info,
    )


def authenticate_oauth(
    config: OAuthConfig, code: str, redirect_uri: str, *,
    http_post: Optional[HttpPost] = None, http_get: Optional[HttpGet] = None,
) -> Optional[ExternalIdentity]:
    """授权码 → ExternalIdentity。配置关闭 / 无 code / 拿不到稳定 id → None;HTTP 故障抛 OAuthError。"""
    if not config or not config.enabled:
        return None
    if not code:
        return None
    token = exchange_code(config, code, redirect_uri, http_post=http_post)
    info = fetch_userinfo(config, token, http_get=http_get)
    identity = map_userinfo(config, info)
    if not (identity.external_id or "").strip():
        return None
    return identity


def get_oauth_config(db: Session, provider: str) -> Optional[OAuthConfig]:
    """读 SystemSetting('oauth_config:{provider}') JSON;不存在/未启用 → None。"""
    if not provider:
        return None
    row = db.query(SystemSetting.setting_value).filter(
        SystemSetting.setting_key == f"{OAUTH_CONFIG_PREFIX}{provider}",
    ).first()
    if not row or not row[0]:
        return None
    try:
        cfg = OAuthConfig.from_dict(json.loads(row[0]))
    except Exception:
        return None
    cfg.provider = provider  # 以 URL 上的 provider 为准,避免配置内外不一致
    return cfg if cfg.enabled else None


def authenticate_via_oauth(
    db: Session, provider: str, code: str, redirect_uri: str, *,
    http_post: Optional[HttpPost] = None, http_get: Optional[HttpGet] = None,
) -> Optional[UserAccount]:
    """回调入口:provider 未配置/关闭 → None;拿到身份 → 映射本地账号(JIT 最小权限,复用安全规则)。"""
    config = get_oauth_config(db, provider)
    if config is None:
        return None
    identity = authenticate_oauth(config, code, redirect_uri, http_post=http_post, http_get=http_get)
    if identity is None:
        return None
    return map_external_identity_to_account(db, identity, default_role=config.safe_default_role)


def _default_post(url: str, data: dict) -> dict:  # pragma: no cover - 需真实上游
    import httpx
    try:
        r = httpx.post(url, data=data, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        raise OAuthError(f"token 交换失败:{e}") from e


def _default_get(url: str, access_token: str) -> dict:  # pragma: no cover - 需真实上游
    import httpx
    try:
        r = httpx.get(url, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        raise OAuthError(f"userinfo 拉取失败:{e}") from e
