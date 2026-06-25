"""P2 数据范围 data_scope 测试:仅 'all' 被强制(全局,绕过文件夹授权但受动作上限约束);
'custom' 及未强制档一律回落文件夹授权(限制性安全默认,逐位等价改造前)。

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
import app.models  # noqa: F401
from app.models import Role, UserAccount, ProjectFolder
from app.services.project_permissions import (
    get_role_data_scope, has_global_data_scope,
    resolve_user_folder_actions, list_permitted_folder_ids,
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


def _add_role(db, role_key, actions, data_scope="custom", status="enabled", is_admin=0):
    db.add(Role(role_key=role_key, name=role_key, is_admin=is_admin, is_system=0,
                data_scope=data_scope, status=status,
                actions_json=json.dumps(actions, ensure_ascii=False)))
    db.commit()


def _add_folders(db, project_id=1, n=3):
    for i in range(n):
        db.add(ProjectFolder(project_id=project_id, parent_id=None, folder_name=f"f{i}",
                             folder_type="data", path=("/" if i == 0 else f"/f{i}/"), sort_no=i))
    db.commit()


def _user(role):
    return UserAccount(id=1, username="u", password_hash="h", role=role, status="enabled")


class TestGetRoleDataScope:
    def test_default_custom_without_row(self):
        with _session() as db:
            assert get_role_data_scope("operator", db) == "custom"

    def test_reads_all(self):
        with _session() as db:
            _add_role(db, "auditor", ["view"], data_scope="all")
            assert get_role_data_scope("auditor", db) == "all"

    def test_disabled_falls_back_to_custom(self):
        with _session() as db:
            _add_role(db, "auditor", ["view"], data_scope="all", status="disabled")
            assert get_role_data_scope("auditor", db) == "custom"

    def test_no_db_is_custom(self):
        assert get_role_data_scope("operator") == "custom"


class TestHasGlobalDataScope:
    def test_all_nonadmin_true(self):
        with _session() as db:
            _add_role(db, "auditor", ["view"], data_scope="all")
            assert has_global_data_scope(_user("auditor"), db) is True

    def test_custom_false(self):
        with _session() as db:
            _add_role(db, "clerk", ["view"], data_scope="custom")
            assert has_global_data_scope(_user("clerk"), db) is False

    def test_admin_never_global(self):
        # 管理员走 is_admin_scope,不计入 global(即便构造一个 admin 键的 all 行也不算)
        with _session() as db:
            assert has_global_data_scope(_user("admin"), db) is False
            assert has_global_data_scope(_user("superadmin"), db) is False

    def test_none_user_false(self):
        assert has_global_data_scope(None) is False


class TestResolveWithDataScope:
    def test_all_scope_grants_full_ceiling_without_any_grant(self):
        with _session() as db:
            _add_role(db, "auditor", ["view", "export"], data_scope="all")
            _add_folders(db)
            # 没有任何 ProjectFolderPermission 授权,'all' 仍拿到完整上限
            got = resolve_user_folder_actions(db, user=_user("auditor"), project_id=1, folder_id=None)
            assert got == {"view", "export"}

    def test_custom_scope_without_grant_is_empty(self):
        """回归护栏:'custom'(默认)无授权时仍为空,与改造前一致。"""
        with _session() as db:
            _add_role(db, "clerk", ["view", "export"], data_scope="custom")
            _add_folders(db)
            got = resolve_user_folder_actions(db, user=_user("clerk"), project_id=1, folder_id=None)
            assert got == set()

    def test_all_scope_lists_all_folders_for_in_ceiling_action(self):
        with _session() as db:
            _add_role(db, "auditor", ["view"], data_scope="all")
            _add_folders(db, n=3)
            ids = list_permitted_folder_ids(db, user=_user("auditor"), project_id=1, action="view")
            assert len(ids) == 3  # 全部文件夹

    def test_all_scope_denies_action_outside_ceiling(self):
        with _session() as db:
            _add_role(db, "auditor", ["view"], data_scope="all")
            _add_folders(db, n=3)
            # 'export' 不在上限 → 即便 all 也拿不到任何文件夹
            ids = list_permitted_folder_ids(db, user=_user("auditor"), project_id=1, action="export")
            assert ids == []


class TestApproveNotConferredByGlobalScope:
    """SoD:审批权(approve)绝不随 data_scope='all' 下放,须显式 folder 授权。"""

    def test_global_all_excludes_approve_without_grant(self):
        with _session() as db:
            _add_role(db, "super_op", ["view", "edit", "approve"], data_scope="all")
            _add_folders(db, n=2)
            got = resolve_user_folder_actions(db, user=_user("super_op"), project_id=1, folder_id=None)
            assert "view" in got and "edit" in got   # 非权威类全局放行
            assert "approve" not in got              # 审批权不随数据范围下放

    def test_global_all_approve_listing_not_all_folders(self):
        with _session() as db:
            _add_role(db, "super_op", ["view", "approve"], data_scope="all")
            _add_folders(db, n=3)
            assert len(list_permitted_folder_ids(db, user=_user("super_op"), project_id=1, action="view")) == 3
            assert list_permitted_folder_ids(db, user=_user("super_op"), project_id=1, action="approve") == []

    def test_global_all_approve_still_honored_with_explicit_grant(self):
        with _session() as db:
            from app.models import ProjectFolder, ProjectFolderPermission
            _add_role(db, "super_op", ["view", "approve"], data_scope="all")
            _add_folders(db, n=2)
            fid = db.query(ProjectFolder.id).filter(ProjectFolder.project_id == 1).order_by(ProjectFolder.id).first()[0]
            db.add(ProjectFolderPermission(project_id=1, folder_id=fid, subject_type="role",
                                           subject_id="super_op", actions_json='["approve"]', status="enabled"))
            db.commit()
            got = resolve_user_folder_actions(db, user=_user("super_op"), project_id=1, folder_id=fid)
            assert "approve" in got  # 显式授权的 approve 仍生效
            assert "view" in got     # 非权威类仍全局放行


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
