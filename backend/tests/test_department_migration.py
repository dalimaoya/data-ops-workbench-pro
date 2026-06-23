"""Migration tests for v6 审批管理 P1: user_account.department_id + department table.

Mirrors test_form_design_migration.py: (a) a legacy on-disk DB gets the new column added
idempotently via the ledger step; (b) a fresh create_all DB has both the new table and column.
"""

from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Department, UserAccount
from app.services.project_context import (
    _ensure_schema_migration_table,
    _run_org_department_migration,
)


def test_org_department_migration_adds_column_idempotent():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        # legacy user_account WITHOUT department_id, with an existing row
        cur.execute("CREATE TABLE user_account (id INTEGER PRIMARY KEY, username TEXT, role TEXT)")
        cur.execute("INSERT INTO user_account (id, username, role) VALUES (1, 'admin', 'superadmin')")
        _ensure_schema_migration_table(cur)

        _run_org_department_migration(cur)
        cols = {r[1] for r in cur.execute("PRAGMA table_info(user_account)")}
        assert "department_id" in cols
        # default-preserving: existing row keeps NULL department
        assert cur.execute("SELECT department_id FROM user_account WHERE id = 1").fetchone()[0] is None

        # idempotent rerun — ledger records the key exactly once, no duplicate ALTER
        _run_org_department_migration(cur)
        applied = cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'v6_org_department_columns'"
        ).fetchone()[0]
        assert applied == 1
    finally:
        conn.close()


def test_department_table_and_column_on_fresh_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)  # no migration code needed for new tables
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        dept = Department(dept_name="财政局", path="/abc/")
        db.add(dept)
        db.flush()
        user = UserAccount(id=1, username="a", password_hash="x", role="operator",
                           status="enabled", department_id=dept.id)
        db.add(user)
        db.commit()
        assert db.get(UserAccount, 1).department_id == dept.id
    finally:
        db.close()
