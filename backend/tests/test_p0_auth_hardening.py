"""P0 安全加固测试:token_version 失效、RS256 旁路默认关、JWT 密钥不回落默认值、主部门校验。

刻意用纯函数 + 轻量 fake db,与现有 test_security.py / test_user_management_permissions.py 风格一致,
不依赖真实 DB / TestClient 登录链路。
"""

import os
import sys

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models import UserAccount


class _FakeQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._result


class _FakeDB:
    """最小 fake:query(...).filter(...).first() 始终返回构造时给定的对象。"""

    def __init__(self, result):
        self._result = result

    def query(self, *args, **kwargs):
        return _FakeQuery(self._result)


def _creds(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


# ─────────────────────────────────────────────
# 1. token_version:改密/强制下线后旧 token 立即失效
# ─────────────────────────────────────────────

class TestTokenVersionInvalidation:
    def test_token_carries_tv_through_roundtrip(self):
        from app.utils.auth import create_access_token, decode_token
        token = create_access_token({"sub": "u", "role": "admin", "tv": 7})
        assert decode_token(token)["tv"] == 7

    def test_matching_tv_is_accepted(self):
        from app.utils.auth import create_access_token, get_current_user
        user = UserAccount(id=1, username="u", password_hash="h",
                           role="admin", status="enabled", token_version=5)
        token = create_access_token({"sub": "u", "role": "admin", "tv": 5})
        assert get_current_user(_creds(token), _FakeDB(user)).id == 1

    def test_stale_tv_is_rejected(self):
        """库中 token_version 自增后,旧 token(tv 较小)必须 401。"""
        from app.utils.auth import create_access_token, get_current_user
        user = UserAccount(id=1, username="u", password_hash="h",
                           role="admin", status="enabled", token_version=6)
        stale = create_access_token({"sub": "u", "role": "admin", "tv": 5})
        with pytest.raises(HTTPException) as exc:
            get_current_user(_creds(stale), _FakeDB(user))
        assert exc.value.status_code == 401

    def test_legacy_token_without_tv_treated_as_zero(self):
        """存量 token 无 tv → 视为 0,对 token_version=0 的用户仍有效,不误伤。"""
        from app.utils.auth import create_access_token, get_current_user
        user = UserAccount(id=2, username="u0", password_hash="h",
                           role="admin", status="enabled", token_version=0)
        legacy = create_access_token({"sub": "u0", "role": "admin"})  # no tv claim
        assert get_current_user(_creds(legacy), _FakeDB(user)).id == 2

    def test_optional_user_returns_none_on_stale_tv(self):
        from app.utils.auth import create_access_token, get_current_user_optional
        from starlette.requests import Request

        user = UserAccount(id=3, username="u3", password_hash="h",
                           role="admin", status="enabled", token_version=9)
        stale = create_access_token({"sub": "u3", "role": "admin", "tv": 1})
        scope = {"type": "http", "headers": [(b"authorization", f"Bearer {stale}".encode())]}
        assert get_current_user_optional(Request(scope), _FakeDB(user)) is None


# ─────────────────────────────────────────────
# 2. RS256 外部 token 旁路:默认关闭(堵 superadmin 免密登录)
# ─────────────────────────────────────────────

class TestUnifiedAuthRS256Gating:
    def test_disabled_by_default(self):
        from app.utils.auth import _UNIFIED_AUTH_ENABLED
        # 未显式设 UNIFIED_AUTH_ENABLED 时必须为关
        assert _UNIFIED_AUTH_ENABLED is False

    def test_public_key_loader_returns_none_when_disabled(self):
        """即便磁盘上存在 jwt_public.pem,未启用统一认证时也不暴露公钥 → decode_token 不走 RS256。"""
        import app.utils.auth as auth_mod
        assert auth_mod._UNIFIED_AUTH_ENABLED is False
        assert auth_mod._load_unified_auth_public_key() is None


# ─────────────────────────────────────────────
# 3. JWT 密钥:绝不回落到硬编码默认值
# ─────────────────────────────────────────────

class TestJWTSecretNoDefaultFallback:
    def test_active_secret_is_not_the_hardcoded_default(self):
        from app.utils.auth import SECRET_KEY, _DEFAULT_SECRET
        assert SECRET_KEY != _DEFAULT_SECRET

    def test_loader_does_not_return_default_in_writable_env(self):
        """可写环境下 _load_jwt_secret 走 env/文件/自动生成,不会返回默认密钥。"""
        from app.utils.auth import _load_jwt_secret, _DEFAULT_SECRET
        assert _load_jwt_secret() != _DEFAULT_SECRET


# ─────────────────────────────────────────────
# 4. 主部门写入:必须指向存在且启用的部门
# ─────────────────────────────────────────────

class TestDepartmentBinding:
    def test_none_is_allowed(self):
        from app.routers.users import _ensure_department_exists
        _ensure_department_exists(_FakeDB(None), None)  # 不查库、不抛错

    def test_existing_department_passes(self):
        from app.routers.users import _ensure_department_exists
        _ensure_department_exists(_FakeDB((1,)), 1)

    def test_missing_department_rejected(self):
        from app.routers.users import _ensure_department_exists
        with pytest.raises(HTTPException) as exc:
            _ensure_department_exists(_FakeDB(None), 999)
        assert exc.value.status_code == 400


# ─────────────────────────────────────────────
# 5. token_version 迁移:ALTER + 回填 0 + 幂等(覆盖真实 sqlite 路径)
# ─────────────────────────────────────────────

class TestTokenVersionMigration:
    def _col_count(self, cur, table, col):
        return sum(1 for r in cur.execute(f"PRAGMA table_info({table})") if r[1] == col)

    def test_alter_backfill_and_idempotent(self):
        import sqlite3
        import tempfile
        from app.services.project_context import (
            _run_auth_token_version_migration,
            _ensure_schema_migration_table,
            _migration_applied,
        )

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            conn = sqlite3.connect(path)
            cur = conn.cursor()
            # 模拟存量库:user_account 无 token_version 列 + 两行历史数据
            cur.execute(
                "CREATE TABLE user_account (id INTEGER PRIMARY KEY, username TEXT, "
                "password_hash TEXT, role TEXT, status TEXT)"
            )
            cur.execute("INSERT INTO user_account (username, password_hash, role, status) "
                        "VALUES ('alice', 'h', 'operator', 'enabled')")
            cur.execute("INSERT INTO user_account (username, password_hash, role, status) "
                        "VALUES ('bob', 'h', 'viewer', 'enabled')")
            _ensure_schema_migration_table(cur)

            # run 1: 加列 + 回填 0 + 记 ledger
            _run_auth_token_version_migration(cur)
            conn.commit()
            assert self._col_count(cur, "user_account", "token_version") == 1
            rows = cur.execute("SELECT token_version FROM user_account").fetchall()
            assert len(rows) == 2 and all(r[0] == 0 for r in rows)  # 存量行回填 0
            assert _migration_applied(cur, "p0_auth_token_version") is True

            # run 2: 幂等 —— 列不重复、行不变
            _run_auth_token_version_migration(cur)
            conn.commit()
            assert self._col_count(cur, "user_account", "token_version") == 1
            rows2 = cur.execute("SELECT token_version FROM user_account").fetchall()
            assert len(rows2) == 2 and all(r[0] == 0 for r in rows2)
            conn.close()
        finally:
            os.remove(path)

    def test_skips_when_table_absent(self):
        """无 user_account 表时安全跳过(与文件内其它迁移一致),仍记 ledger。"""
        import sqlite3
        import tempfile
        from app.services.project_context import (
            _run_auth_token_version_migration,
            _ensure_schema_migration_table,
            _migration_applied,
        )

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            conn = sqlite3.connect(path)
            cur = conn.cursor()
            _ensure_schema_migration_table(cur)
            _run_auth_token_version_migration(cur)  # 不抛错
            conn.commit()
            assert _migration_applied(cur, "p0_auth_token_version") is True
            conn.close()
        finally:
            os.remove(path)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
