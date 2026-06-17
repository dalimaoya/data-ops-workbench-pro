"""Real-MySQL e2e for 填报核心重构 P-A2b/c: create a 采集表 from a form's business
columns, onboard it, and verify the physical table + TableConfig(origin) +
FieldConfig(label->alias). Drops the test table (and any backup copies) after.

Gated by REALDB_WRITEBACK=1; only ever touches its own throwaway `fb_collect_test_e2e*`
table — never any business table. Reuses the `creds`/`raw` session fixtures from
conftest.py.

RUN: REALDB_WRITEBACK=1 backend/.venv/bin/python -m pytest backend/tests_realdb/test_collection_table_mysql.py -q
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

ENABLED = os.environ.get("REALDB_WRITEBACK") == "1"
pytestmark = pytest.mark.skipif(not ENABLED, reason="set REALDB_WRITEBACK=1 to run real-DB tests")

COLLECT_TABLE = "fb_collect_test_e2e"


@pytest.fixture()
def collect_cleanup(raw):
    """Drop the e2e collect table (+ any backup copies) before and after."""
    cur = raw.cursor()

    def drop():
        cur.execute("SHOW TABLES LIKE %s", (COLLECT_TABLE + "%",))
        for (tn,) in cur.fetchall():
            cur.execute(f"DROP TABLE IF EXISTS `{tn}`")
        raw.commit()

    drop()
    yield raw
    drop()


@pytest.fixture()
def plat(creds, tmp_path):
    """File-backed platform session with the real MySQL as the 采集库 + an admin user."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import DatasourceConfig, UserAccount
    from app.services.project_context import ensure_default_project, ensure_project_root_folder

    eng = create_engine(f"sqlite:///{tmp_path}/platform.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    proj = ensure_default_project(db)
    ensure_project_root_folder(db, proj.id)
    ds = DatasourceConfig(
        project_id=proj.id, datasource_code="RTDS", datasource_name="realdb-collect", db_type="mysql",
        host=creds["host"], port=creds["port"], username=creds["user"], password_encrypted=creds["pwenc"],
        charset=creds["charset"], database_name=creds["schema"], connect_timeout_seconds=10,
        status="enabled", is_collection_store=1, created_by="rt", updated_by="rt",
    )
    db.add(ds)
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.commit()
    yield {"db": db, "ds": ds, "admin": admin, "project_id": proj.id}
    db.close()


def test_create_collection_table_e2e(plat, collect_cleanup):
    from app.models import FieldConfig
    from app.services.form_fill.collection_table import create_collection_table

    db, ds, admin = plat["db"], plat["ds"], plat["admin"]
    fields = [
        {"name": "biz_code", "type": "string", "required": True, "label": "业务编码"},
        {"name": "qty", "type": "number", "label": "数量"},
        {"name": "done_date", "type": "date", "label": "办结日期"},
    ]
    tc = create_collection_table(
        db, datasource=ds, user=admin, table_name=COLLECT_TABLE,
        table_alias="办件采集", table_comment="e2e测试采集表", fields=fields,
        project_id=plat["project_id"], folder_id=None, origin="collection",
    )

    # 1. TableConfig created, marked as a platform collection table
    assert tc is not None
    assert tc.origin == "collection"
    assert tc.table_name == COLLECT_TABLE
    assert tc.primary_key_fields == "id"

    # 2. the physical table really exists with the synthetic id PK + 3 business cols
    cur = collect_cleanup.cursor()
    cur.execute(f"SHOW COLUMNS FROM `{COLLECT_TABLE}`")
    rows = cur.fetchall()
    cols = {r[0] for r in rows}
    assert {"id", "biz_code", "qty", "done_date"} <= cols
    pk_cols = {r[0] for r in rows if r[3] == "PRI"}  # SHOW COLUMNS: col[3] = Key
    assert pk_cols == {"id"}

    # 3. FieldConfig onboarded, with the Chinese label carried into field_alias
    fcs = db.query(FieldConfig).filter(
        FieldConfig.table_config_id == tc.id, FieldConfig.is_deleted == 0,
    ).all()
    by = {f.field_name: f for f in fcs}
    assert {"id", "biz_code", "qty", "done_date"} <= set(by)
    assert by["biz_code"].field_alias == "业务编码"
    assert by["qty"].field_alias == "数量"
