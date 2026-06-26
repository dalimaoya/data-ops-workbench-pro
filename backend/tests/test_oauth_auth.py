"""P3 通用 OAuth2/OIDC 适配器测试:用注入的假 HTTP 覆盖 换token/拉userinfo/字段映射/账号映射/配置,
外加无状态 state 签名(CSRF)校验。无网络、无凭证。
"""

import os
import sys
import json
import tempfile
import contextlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.models  # noqa: F401
from app.models import UserAccount, SystemSetting
from app.services.oauth_auth import (
    OAuthConfig, OAuthError, OAUTH_CONFIG_PREFIX,
    build_authorize_url, exchange_code, fetch_userinfo, map_userinfo,
    authenticate_oauth, get_oauth_config, authenticate_via_oauth, is_redirect_uri_allowed,
)
from app.services.external_identity import safe_role
from app.routers.oauth_login import make_state, check_state

_RURI = "https://app/callback"


@contextlib.contextmanager
def _session():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close(); engine.dispose(); os.remove(path)


def _cfg(**over):
    base = dict(enabled=True, provider="oidc", authorize_url="https://idp/authorize",
                token_url="https://idp/token", userinfo_url="https://idp/userinfo",
                client_id="cid", client_secret="sec", scope="openid profile",
                token_field="access_token", id_field="sub", username_field="preferred_username",
                display_name_field="name", email_field="email", department_field="department",
                default_role="viewer")
    base.update(over)
    return OAuthConfig.from_dict(base)


def _post_ok(token="TKN", field="access_token"):
    return lambda url, data: {field: token}


def _get_ok(**info):
    base = {"sub": "S1", "preferred_username": "alice", "name": "Alice A", "email": "a@x.com", "department": "IT"}
    base.update(info)
    return lambda url, tok: base


class TestExchangeAndUserinfo:
    def test_exchange_code_returns_token(self):
        assert exchange_code(_cfg(), "code1", "https://cb", http_post=_post_ok("ABC")) == "ABC"

    def test_exchange_code_custom_token_field(self):
        cfg = _cfg(token_field="accessToken")
        assert exchange_code(cfg, "c", "cb", http_post=_post_ok("X", field="accessToken")) == "X"

    def test_exchange_code_missing_token_raises(self):
        with pytest.raises(OAuthError):
            exchange_code(_cfg(), "c", "cb", http_post=lambda u, d: {"nope": 1})

    def test_fetch_userinfo_non_dict_raises(self):
        with pytest.raises(OAuthError):
            fetch_userinfo(_cfg(), "tok", http_get=lambda u, t: ["not", "a", "dict"])

    def test_map_userinfo_maps_fields_and_username_fallback(self):
        idn = map_userinfo(_cfg(), {"sub": "S9", "name": "Bob", "email": "b@x"})
        assert idn.external_id == "S9"
        assert idn.username == "S9"  # 无 preferred_username → 回落 sub
        assert idn.display_name == "Bob"
        assert idn.external_idp == "oidc"


class TestAuthenticateOauth:
    def test_success_returns_identity(self):
        idn = authenticate_oauth(_cfg(), "code1", "cb", http_post=_post_ok(), http_get=_get_ok())
        assert idn is not None and idn.external_id == "S1" and idn.username == "alice"

    def test_disabled_config_returns_none(self):
        assert authenticate_oauth(_cfg(enabled=False), "c", "cb", http_post=_post_ok(), http_get=_get_ok()) is None

    def test_no_code_returns_none(self):
        assert authenticate_oauth(_cfg(), "", "cb", http_post=_post_ok(), http_get=_get_ok()) is None

    def test_blank_external_id_returns_none(self):
        idn = authenticate_oauth(_cfg(), "c", "cb", http_post=_post_ok(), http_get=_get_ok(sub=""))
        assert idn is None

    def test_build_authorize_url_has_params(self):
        url = build_authorize_url(_cfg(), state="ST", redirect_uri="https://cb")
        assert "client_id=cid" in url and "state=ST" in url and "response_type=code" in url


class TestConfigAndEndToEnd:
    def _set(self, db, provider="oidc", **over):
        d = dict(enabled=True, provider=provider, authorize_url="https://idp/a", token_url="https://idp/t",
                 userinfo_url="https://idp/u", client_id="cid", client_secret="sec",
                 id_field="sub", username_field="preferred_username", default_role="operator")
        d.update(over)
        db.add(SystemSetting(setting_key=f"{OAUTH_CONFIG_PREFIX}{provider}", setting_value=json.dumps(d)))
        db.commit()

    def test_get_config_absent_none(self):
        with _session() as db:
            assert get_oauth_config(db, "oidc") is None

    def test_get_config_disabled_none(self):
        with _session() as db:
            self._set(db, enabled=False)
            assert get_oauth_config(db, "oidc") is None

    def test_get_config_enabled_provider_from_arg(self):
        with _session() as db:
            self._set(db, provider="dingtalk")
            cfg = get_oauth_config(db, "dingtalk")
            assert cfg is not None and cfg.provider == "dingtalk"

    def test_end_to_end_creates_account_nonadmin(self):
        with _session() as db:
            self._set(db, default_role="operator")
            user = authenticate_via_oauth(db, "oidc", "code1", "cb", http_post=_post_ok(), http_get=_get_ok())
            assert user is not None
            assert user.role == "operator" and user.external_idp == "oidc" and user.external_id == "S1"

    def test_end_to_end_disabled_provider_none(self):
        with _session() as db:
            assert authenticate_via_oauth(db, "oidc", "code1", "cb", http_post=_post_ok(), http_get=_get_ok()) is None

    def test_default_role_admin_clamped(self):
        with _session() as db:
            self._set(db, default_role="admin")
            user = authenticate_via_oauth(db, "oidc", "c", "cb", http_post=_post_ok(), http_get=_get_ok())
            assert user.role == "viewer"  # 外部身份永不直接成管理员


class TestStateCsrf:
    def test_valid_state_round_trip(self):
        s = make_state("dingtalk", _RURI, 1000)
        assert check_state(s, "dingtalk", _RURI, 1001) is True

    def test_expired_state_rejected(self):
        s = make_state("oidc", _RURI, 1000)
        assert check_state(s, "oidc", _RURI, 1000 + 10_000) is False

    def test_wrong_provider_rejected(self):
        s = make_state("oidc", _RURI, 1000)
        assert check_state(s, "wecom", _RURI, 1001) is False

    def test_redirect_uri_mismatch_rejected(self):
        # 回调期掉包 redirect_uri → state 绑定不符 → 拒绝
        s = make_state("oidc", _RURI, 1000)
        assert check_state(s, "oidc", "https://attacker/cb", 1001) is False

    def test_tampered_signature_rejected(self):
        s = make_state("oidc", _RURI, 1000)
        payload, _, _sig = s.rpartition(".")
        assert check_state(payload + ".deadbeef", "oidc", _RURI, 1001) is False

    def test_garbage_rejected(self):
        assert check_state("not-a-state", "oidc", _RURI, 1) is False
        assert check_state("", "oidc", _RURI, 1) is False


class TestRedirectUriAllowlist:
    def test_allowed_when_in_list(self):
        assert is_redirect_uri_allowed(_cfg(allowed_redirect_uris=[_RURI]), _RURI) is True

    def test_rejected_when_not_in_list(self):
        assert is_redirect_uri_allowed(_cfg(allowed_redirect_uris=[_RURI]), "https://evil/cb") is False

    def test_empty_allowlist_rejects_all(self):
        assert is_redirect_uri_allowed(_cfg(allowed_redirect_uris=[]), _RURI) is False
        assert is_redirect_uri_allowed(_cfg(), _RURI) is False  # 默认空 → fail-closed


class TestSafeRoleHardening:
    def test_casefold_and_whitespace_clamped(self):
        for r in ("admin", "Admin", "ADMIN", " admin ", "superadmin", "SuperAdmin"):
            assert safe_role(r) == "viewer"

    def test_normal_role_preserved(self):
        assert safe_role("operator") == "operator"
        assert safe_role("  auditor ") == "auditor"
        assert safe_role("") == "viewer"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
