"""P6: enforce_capacity(db,"projects") 接入校验(此前只 users 接了,projects 未接)。

直接 monkeypatch gate.get_license_state 注入各 license 态,验证项目数容量门禁;
对应 routers/projects.create_project 里新接的 enforce_capacity(db,"projects")。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  注册主表
from app.database import Base
from app.models import ProjectSpace
from app.domains.license import gate
from app.domains.license.gate import LicenseState


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(ProjectSpace(project_code="P1", project_name="甲", is_deleted=0))
    db.add(ProjectSpace(project_code="P2", project_name="乙", is_deleted=0))
    db.commit()  # 现存 2 个项目
    return db


def test_enforce_capacity_projects_paths():
    db = _db()
    orig = gate.get_license_state
    try:
        # active, max_projects=2 → 2 >= 2 → 拦新建(402)
        gate.get_license_state = lambda d: LicenseState(present=True, status="active", max_projects=2)
        with pytest.raises(HTTPException) as ei:
            gate.enforce_capacity(db, "projects")
        assert ei.value.status_code == 402

        # 提高上限 → 放行
        gate.get_license_state = lambda d: LicenseState(present=True, status="active", max_projects=5)
        gate.enforce_capacity(db, "projects")

        # 无上限(None)→ 放行
        gate.get_license_state = lambda d: LicenseState(present=True, status="active", max_projects=None)
        gate.enforce_capacity(db, "projects")

        # 无 license → no-op(IRON RULE)
        gate.get_license_state = lambda d: LicenseState(present=False, status="active")
        gate.enforce_capacity(db, "projects")

        # 过期 → 一律拦新建(402)
        gate.get_license_state = lambda d: LicenseState(present=True, status="expired", max_projects=99)
        with pytest.raises(HTTPException) as ei2:
            gate.enforce_capacity(db, "projects")
        assert ei2.value.status_code == 402
    finally:
        gate.get_license_state = orig


if __name__ == "__main__":
    test_enforce_capacity_projects_paths()
    print("ok")
