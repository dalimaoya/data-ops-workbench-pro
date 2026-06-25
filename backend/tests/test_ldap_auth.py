"""P3 LDAP/AD 认证测试:用假 connector(无需真实服务器或 ldap3)覆盖认证核心 + 身份映射 + 配置读取。
真实 AD 端到端需现场维护窗口,本测试只验"接线"正确(对齐 SSH 隧道的单测策略)。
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
from app.models import UserAccount, SystemSetting, Department
from app.services.ldap_auth import (
    LdapConfig, LdapIdentity, LdapAuthError, LDAP_CONFIG_KEY,
    ldap_authenticate, map_identity_to_account, get_ldap_config, authenticate_via_ldap,
    build_user_filter,
)


class TestLdapInjectionEscaping:
    def test_filter_escapes_injection_metachars(self):
        # 注入尝试:* 和 )( 必须被转义,过滤器结构不被篡改
        f = build_user_filter("(uid={username})", "a*)(uid=*")
        assert "*" not in f.replace("\\2a", "") and ")(" not in f.replace("\\29\\28", "")
        assert f == "(uid=a\\2a\\29\\28uid=\\2a)"

    def test_filter_normal_username_unchanged(self):
        assert build_user_filter("(sAMAccountName={username})", "alice") == "(sAMAccountName=alice)"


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


class FakeConnector:
    """users: {login_username: {dn, password, attrs}}"""
    def __init__(self, users):
        self.users = users

    def search_user(self, username):
        u = self.users.get(username)
        return None if not u else {"dn": u["dn"], "attrs": u["attrs"]}

    def verify_password(self, user_dn, password):
        return any(u["dn"] == user_dn and u["password"] == password for u in self.users.values())


def _cfg(**over):
    base = dict(enabled=True, server_uri="ldap://x", bind_dn="cn=svc", bind_password="p",
                user_search_base="dc=x", user_filter="(uid={username})",
                attr_username="uid", attr_display_name="cn", attr_email="mail",
                attr_department="department", id_attr="entryUUID", default_role="viewer")
    base.update(over)
    return LdapConfig.from_dict(base)


def _conn_one(username="alice", dn="uid=alice,dc=x", password="pw",
              uid="alice", cn="Alice A", mail="a@x.com", dept="IT", uuid="UUID-1"):
    attrs = {"uid": [uid], "cn": [cn], "mail": [mail], "department": [dept], "entryUUID": [uuid]}
    return FakeConnector({username: {"dn": dn, "password": password, "attrs": attrs}})


class TestLdapAuthenticate:
    def test_success_maps_attributes(self):
        idn = ldap_authenticate(_cfg(), "alice", "pw", connector=_conn_one())
        assert idn is not None
        assert idn.external_id == "UUID-1"
        assert idn.username == "alice"
        assert idn.display_name == "Alice A"
        assert idn.email == "a@x.com"
        assert idn.department_code == "IT"

    def test_wrong_password_returns_none(self):
        assert ldap_authenticate(_cfg(), "alice", "BAD", connector=_conn_one()) is None

    def test_unknown_user_returns_none(self):
        assert ldap_authenticate(_cfg(), "ghost", "pw", connector=_conn_one()) is None

    def test_empty_credentials_returns_none(self):
        assert ldap_authenticate(_cfg(), "", "pw", connector=_conn_one()) is None
        assert ldap_authenticate(_cfg(), "alice", "", connector=_conn_one()) is None

    def test_disabled_config_returns_none(self):
        assert ldap_authenticate(_cfg(enabled=False), "alice", "pw", connector=_conn_one()) is None

    def test_filter_without_placeholder_raises(self):
        with pytest.raises(LdapAuthError):
            ldap_authenticate(_cfg(user_filter="(uid=fixed)"), "alice", "pw", connector=_conn_one())

    def test_external_id_falls_back_to_dn_when_idattr_absent(self):
        # id_attr 指向不存在的属性 → external_id 回落到 DN
        idn = ldap_authenticate(_cfg(id_attr="objectGUID"), "alice", "pw", connector=_conn_one())
        assert idn.external_id == "uid=alice,dc=x"


class TestMapIdentityToAccount:
    def _idn(self, **over):
        base = dict(external_id="UUID-1", username="alice", display_name="Alice A", email="a@x.com", department_code=None)
        base.update(over)
        return LdapIdentity(**base)

    def test_jit_creates_nonadmin_with_external_anchor(self):
        with _session() as db:
            acc = map_identity_to_account(db, self._idn(), default_role="operator")
            assert acc.id is not None
            assert acc.role == "operator"
            assert acc.external_idp == "ldap" and acc.external_id == "UUID-1"
            assert acc.status == "enabled"
            assert acc.password_hash and acc.password_hash.startswith("$2")  # 不可用随机 bcrypt

    def test_default_role_admin_is_clamped_to_viewer(self):
        with _session() as db:
            for r in ("superadmin", "admin"):
                acc = map_identity_to_account(db, self._idn(external_id=f"U-{r}", username=f"u_{r}"), default_role=r)
                assert acc.role == "viewer"  # 外部身份永不直接成管理员

    def test_existing_by_external_id_returns_and_updates_display(self):
        with _session() as db:
            db.add(UserAccount(username="alice", password_hash="$2b$x", role="operator", status="enabled",
                               external_idp="ldap", external_id="UUID-1", display_name="old"))
            db.commit()
            acc = map_identity_to_account(db, self._idn(display_name="Alice A"), default_role="viewer")
            assert acc.role == "operator"          # 本地角色不被覆盖
            assert acc.display_name == "Alice A"   # 显示名同步

    def test_existing_disabled_returns_none(self):
        with _session() as db:
            db.add(UserAccount(username="alice", password_hash="$2b$x", role="operator", status="disabled",
                               external_idp="ldap", external_id="UUID-1"))
            db.commit()
            assert map_identity_to_account(db, self._idn(), default_role="viewer") is None

    def test_blank_external_id_refused(self):
        with _session() as db:
            assert map_identity_to_account(db, self._idn(external_id="", username="noid"), default_role="viewer") is None
            assert db.query(UserAccount).filter(UserAccount.username == "noid").first() is None  # 不建号

    def test_username_clash_with_local_account_refused(self):
        with _session() as db:
            db.add(UserAccount(username="alice", password_hash="$2b$x", role="admin", status="enabled"))  # 本地账号
            db.commit()
            # 同名但不同源 → 拒绝顶替
            assert map_identity_to_account(db, self._idn(), default_role="viewer") is None

    def test_department_code_resolved_to_id(self):
        with _session() as db:
            db.add(Department(dept_name="信息中心", dept_code="IT", path="/it/", status="enabled"))
            db.commit()
            acc = map_identity_to_account(db, self._idn(department_code="IT"), default_role="viewer")
            assert acc.department_id is not None


class TestGetLdapConfigAndOrchestration:
    def _set_cfg(self, db, **over):
        d = dict(enabled=True, server_uri="ldap://x", bind_dn="cn=svc", bind_password="p",
                 user_search_base="dc=x", user_filter="(uid={username})", attr_username="uid",
                 attr_display_name="cn", attr_email="mail", attr_department="department",
                 id_attr="entryUUID", default_role="viewer")
        d.update(over)
        db.add(SystemSetting(setting_key=LDAP_CONFIG_KEY, setting_value=json.dumps(d)))
        db.commit()

    def test_absent_config_is_none(self):
        with _session() as db:
            assert get_ldap_config(db) is None

    def test_disabled_config_is_none(self):
        with _session() as db:
            self._set_cfg(db, enabled=False)
            assert get_ldap_config(db) is None

    def test_enabled_config_parsed(self):
        with _session() as db:
            self._set_cfg(db)
            cfg = get_ldap_config(db)
            assert cfg is not None and cfg.enabled and cfg.user_filter == "(uid={username})"

    def test_authenticate_via_ldap_disabled_returns_none(self):
        with _session() as db:
            assert authenticate_via_ldap(db, "alice", "pw", connector=_conn_one()) is None

    def test_authenticate_via_ldap_end_to_end_creates_account(self):
        with _session() as db:
            self._set_cfg(db, default_role="operator")
            acc = authenticate_via_ldap(db, "alice", "pw", connector=_conn_one())
            assert acc is not None and acc.role == "operator" and acc.external_idp == "ldap"

    def test_authenticate_via_ldap_wrong_password_none(self):
        with _session() as db:
            self._set_cfg(db)
            assert authenticate_via_ldap(db, "alice", "BAD", connector=_conn_one()) is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
