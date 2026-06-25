"""P1 角色可管理化测试:role_allowed_actions db-aware + 回落、is_known_role、
自定义角色作为 folder 授权主体、users 的 valid/manageable 角色 db-aware。

用独立临时 sqlite,绝不写真实 platform.db。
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
import app.models  # noqa: F401  注册所有模型(含 Role)
from app.models import Role, UserAccount
from app.services.project_permissions import (
    role_allowed_actions, is_known_role, PROJECT_PERMISSION_ACTIONS, ROLE_ACTION_LIMITS,
)


@contextlib.contextmanager
def _session():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()
        os.remove(path)


def _add_role(db, role_key, actions=None, is_admin=0, status="enabled"):
    db.add(Role(role_key=role_key, name=role_key, is_admin=is_admin, is_system=0,
                data_scope="custom", status=status,
                actions_json=json.dumps(actions or [], ensure_ascii=False)))
    db.commit()


class TestRoleAllowedActions:
    def test_system_role_falls_back_to_hardcoded_without_row(self):
        with _session() as db:
            assert role_allowed_actions("operator", db) == set(ROLE_ACTION_LIMITS["operator"])
            assert role_allowed_actions("viewer", db) == set(ROLE_ACTION_LIMITS["viewer"])

    def test_no_db_uses_hardcoded(self):
        # db=None 保持改造前纯函数行为
        assert role_allowed_actions("operator") == set(ROLE_ACTION_LIMITS["operator"])

    def test_custom_role_uses_its_actions(self):
        with _session() as db:
            _add_role(db, "auditor", actions=["view", "export"])
            assert role_allowed_actions("auditor", db) == {"view", "export"}

    def test_custom_role_actions_filtered_to_known_vocab(self):
        with _session() as db:
            _add_role(db, "weird", actions=["view", "not_a_real_action", "approve"])
            assert role_allowed_actions("weird", db) == {"view", "approve"}

    def test_system_role_override_row_beats_hardcoded(self):
        with _session() as db:
            _add_role(db, "operator", actions=["view"])  # 覆盖:只剩 view
            assert role_allowed_actions("operator", db) == {"view"}

    def test_disabled_role_falls_back(self):
        with _session() as db:
            _add_role(db, "auditor", actions=["view", "export"], status="disabled")
            # 停用 → 不取 DB 行 → 未知角色回落空集
            assert role_allowed_actions("auditor", db) == set()


class TestIsKnownRole:
    def test_system_roles_known(self):
        with _session() as db:
            for k in ("superadmin", "admin", "operator", "filler", "viewer"):
                assert is_known_role(db, k) is True

    def test_enabled_custom_known_disabled_and_unknown_not(self):
        with _session() as db:
            _add_role(db, "auditor", actions=["view"])
            _add_role(db, "ghost", actions=["view"], status="disabled")
            assert is_known_role(db, "auditor") is True
            assert is_known_role(db, "ghost") is False
            assert is_known_role(db, "nope") is False


class TestUsersValidAndManageableRoles:
    def test_all_valid_roles_includes_system_and_custom(self):
        from app.routers.users import _all_valid_roles, VALID_ROLES
        with _session() as db:
            _add_role(db, "auditor", actions=["view"])
            valid = _all_valid_roles(db)
            assert set(VALID_ROLES).issubset(valid)
            assert "auditor" in valid

    def test_manageable_roles_db_aware_for_admin_scope(self):
        from app.routers.users import _manageable_roles_for
        with _session() as db:
            _add_role(db, "auditor", actions=["view"])
            _add_role(db, "shadow_admin", actions=["view"], is_admin=1)  # is_admin 自定义不应可指派
            superadmin = UserAccount(id=1, username="s", password_hash="h", role="superadmin", status="enabled")
            mgr = _manageable_roles_for(superadmin, db)
            assert "auditor" in mgr            # 非管理员域自定义角色可指派
            assert "shadow_admin" not in mgr   # is_admin 自定义角色不进可指派集
            assert "operator" in mgr           # 系统层级仍在

    def test_manageable_roles_without_db_is_base_only(self):
        from app.routers.users import _manageable_roles_for
        admin = UserAccount(id=2, username="a", password_hash="h", role="admin", status="enabled")
        base = _manageable_roles_for(admin)  # db=None
        assert base == {"operator", "filler", "viewer"}


class TestIsAdminDataGuard:
    """防御纵深:只有系统 admin 键(superadmin/admin)的 is_admin 行才放全开。"""

    def test_custom_is_admin_row_does_not_full_open(self):
        with _session() as db:
            _add_role(db, "shadow_admin", actions=["view", "export"], is_admin=1)
            # 即便 is_admin=1,自定义键也只拿到其 actions_json,不全开
            assert role_allowed_actions("shadow_admin", db) == {"view", "export"}

    def test_system_admin_key_is_admin_row_full_opens(self):
        with _session() as db:
            _add_role(db, "admin", actions=["view"], is_admin=1)
            assert role_allowed_actions("admin", db) == set(PROJECT_PERMISSION_ACTIONS)


class TestRoleReferenced:
    def test_detects_all_reference_kinds(self):
        from app.routers.roles import _role_referenced
        from app.models import ProjectFolderPermission, FieldConfig, ApprovalFlowNode

        # 用户主角色
        with _session() as db:
            db.add(UserAccount(username="u", password_hash="h", role="auditor", status="enabled"))
            db.commit()
            assert _role_referenced(db, "auditor") is True
            assert _role_referenced(db, "nobody") is False

        # 文件夹授权(role 主体)
        with _session() as db:
            db.add(ProjectFolderPermission(project_id=1, folder_id=None, subject_type="role",
                                           subject_id="auditor", actions_json='["view"]', status="enabled"))
            db.commit()
            assert _role_referenced(db, "auditor") is True

        # 字段级 editable_roles CSV —— 精确成员,不被子串误判
        with _session() as db:
            db.add(FieldConfig(table_config_id=1, field_name="f", db_data_type="varchar",
                               field_order_no=1, editable_roles="admin,auditor"))
            db.commit()
            assert _role_referenced(db, "auditor") is True
            assert _role_referenced(db, "audit") is False  # 子串不误判

        # 审批节点 role 来源
        with _session() as db:
            db.add(ApprovalFlowNode(flow_id=1, node_name="n", approver_source="role",
                                    approver_value_json='["auditor"]'))
            db.commit()
            assert _role_referenced(db, "auditor") is True


class TestShouldScopeListing:
    def test_scoping_matrix(self):
        from app.routers.projects import _should_scope_listing

        def u(role):
            return UserAccount(id=1, username="x", password_hash="h", role=role, status="enabled")

        # 系统低信任角色:收窄(不变)
        assert _should_scope_listing(u("filler")) is True
        assert _should_scope_listing(u("viewer")) is True
        # 系统高信任角色:全量(逐位不变)
        assert _should_scope_listing(u("operator")) is False
        assert _should_scope_listing(u("admin")) is False
        assert _should_scope_listing(u("superadmin")) is False
        # 自定义角色:收窄(回归修复)
        assert _should_scope_listing(u("auditor")) is True
        assert _should_scope_listing(None) is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
