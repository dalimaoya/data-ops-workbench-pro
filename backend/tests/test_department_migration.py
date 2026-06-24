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
    _run_approval_graph_migration,
    _run_approval_task_assignee_migration,
    _run_org_department_migration,
)


def test_approval_graph_migration_adds_columns_and_backfills_idempotent():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        cur.execute("CREATE TABLE approval_flow_node (id INTEGER PRIMARY KEY, seq INTEGER, node_name TEXT)")
        cur.execute("INSERT INTO approval_flow_node (id, seq, node_name) VALUES (1, 0, 'a'), (2, 1, 'b')")
        cur.execute("CREATE TABLE approval_task (id INTEGER PRIMARY KEY, seq INTEGER, status TEXT)")
        cur.execute("INSERT INTO approval_task (id, seq, status) VALUES (1, 2, 'pending')")
        cur.execute("CREATE TABLE approval_instance (id INTEGER PRIMARY KEY, status TEXT)")
        _ensure_schema_migration_table(cur)
        _run_approval_graph_migration(cur)
        node_cols = {r[1] for r in cur.execute("PRAGMA table_info(approval_flow_node)")}
        assert {"node_key", "node_type"} <= node_cols
        inst_cols = {r[1] for r in cur.execute("PRAGMA table_info(approval_instance)")}
        assert {"edges_json", "runtime_json", "context_json"} <= inst_cols
        # backfill node_key='n{seq}'
        assert cur.execute("SELECT node_key FROM approval_flow_node WHERE seq = 1").fetchone()[0] == "n1"
        assert cur.execute("SELECT node_key FROM approval_task WHERE id = 1").fetchone()[0] == "n2"
        _run_approval_graph_migration(cur)  # idempotent
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'v6_approval_graph_columns'"
        ).fetchone()[0] == 1
    finally:
        conn.close()


def test_approval_task_assignee_migration_adds_column_idempotent():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        cur.execute("CREATE TABLE approval_task (id INTEGER PRIMARY KEY, instance_id INTEGER, status TEXT)")
        cur.execute("INSERT INTO approval_task (id, instance_id, status) VALUES (1, 1, 'pending')")
        _ensure_schema_migration_table(cur)
        _run_approval_task_assignee_migration(cur)
        cols = {r[1] for r in cur.execute("PRAGMA table_info(approval_task)")}
        assert "assignee_user_id" in cols
        assert cur.execute("SELECT assignee_user_id FROM approval_task WHERE id = 1").fetchone()[0] is None
        _run_approval_task_assignee_migration(cur)  # idempotent
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'v6_approval_task_assignee'"
        ).fetchone()[0] == 1
    finally:
        conn.close()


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
