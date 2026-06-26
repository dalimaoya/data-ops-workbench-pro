"""P3 增量2 认证配置管理 API 测试:密钥脱敏(读不回明文)、留空保留密钥、启用校验。
直接调用端点函数(传 in-memory db + 假超管),不经 FastAPI 依赖注入。
"""

import os
import sys
import tempfile
import contextlib

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.models  # noqa: F401
from app.models import UserAccount
from app.routers.auth_config import (
    get_ldap, put_ldap, list_oauth, put_oauth, delete_oauth, _mask, _merge_for_save,
)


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


_su = UserAccount(id=1, username="root", password_hash="h", role="superadmin", status="enabled")


class TestMaskAndMerge:
    def test_mask_hides_secret_and_sets_flag(self):
        out = _mask({"bind_password": "s3cr3t", "server_uri": "ldap://x"}, {"bind_password"}, {"server_uri": ""})
        assert out["bind_password"] == "" and out["bind_password_set"] is True
        assert out["server_uri"] == "ldap://x"

    def test_mask_flag_false_when_absent(self):
        out = _mask({}, {"bind_password"}, {})
        assert out["bind_password_set"] is False

    def test_merge_drops_unknown_keys(self):
        cleaned = _merge_for_save({"server_uri": "u", "evil": 1}, {}, {"server_uri", "bind_password"}, {"bind_password"})
        assert "evil" not in cleaned and cleaned["server_uri"] == "u"

    def test_merge_blank_secret_keeps_existing(self):
        cleaned = _merge_for_save({"bind_password": ""}, {"bind_password": "old"}, {"bind_password"}, {"bind_password"})
        assert cleaned["bind_password"] == "old"

    def test_merge_new_secret_overrides(self):
        cleaned = _merge_for_save({"bind_password": "new"}, {"bind_password": "old"}, {"bind_password"}, {"bind_password"})
        assert cleaned["bind_password"] == "new"


class TestLdapConfigEndpoints:
    def test_put_then_get_masks_secret(self):
        with _session() as db:
            put_ldap(body={"enabled": True, "server_uri": "ldap://h", "bind_password": "pw",
                           "user_filter": "(uid={username})"}, db=db, user=_su)
            got = get_ldap(db=db, user=_su)
            assert got["server_uri"] == "ldap://h"
            assert got["bind_password"] == "" and got["bind_password_set"] is True

    def test_edit_other_field_preserves_secret(self):
        with _session() as db:
            put_ldap(body={"enabled": True, "server_uri": "ldap://h", "bind_password": "pw",
                           "user_filter": "(uid={username})"}, db=db, user=_su)
            # 第二次保存不带密码(前端编辑别的字段)→ 密钥保留
            put_ldap(body={"enabled": True, "server_uri": "ldap://h2", "bind_password": "",
                           "user_filter": "(uid={username})"}, db=db, user=_su)
            got = get_ldap(db=db, user=_su)
            assert got["server_uri"] == "ldap://h2" and got["bind_password_set"] is True

    def test_enabled_without_placeholder_rejected(self):
        with _session() as db:
            with pytest.raises(HTTPException) as e:
                put_ldap(body={"enabled": True, "user_filter": "(uid=fixed)"}, db=db, user=_su)
            assert e.value.status_code == 400


class TestOauthConfigEndpoints:
    def test_put_list_delete_roundtrip_masks_secret(self):
        with _session() as db:
            put_oauth(provider="dingtalk", body={"enabled": True, "client_id": "cid", "client_secret": "sec",
                      "authorize_url": "https://a", "token_url": "https://t", "userinfo_url": "https://u",
                      "allowed_redirect_uris": ["https://cb"]}, db=db, user=_su)
            lst = list_oauth(db=db, user=_su)
            assert len(lst) == 1 and lst[0]["provider"] == "dingtalk"
            assert lst[0]["client_secret"] == "" and lst[0]["client_secret_set"] is True
            delete_oauth(provider="dingtalk", db=db, user=_su)
            assert list_oauth(db=db, user=_su) == []

    def test_unknown_provider_rejected(self):
        with _session() as db:
            with pytest.raises(HTTPException) as e:
                put_oauth(provider="myspace", body={"enabled": True}, db=db, user=_su)
            assert e.value.status_code == 400

    def test_enabled_without_redirect_allowlist_rejected(self):
        with _session() as db:
            with pytest.raises(HTTPException) as e:
                put_oauth(provider="oidc", body={"enabled": True, "allowed_redirect_uris": []}, db=db, user=_su)
            assert e.value.status_code == 400


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
