"""Real-DB writeback test net (P5-0 / P4 safety prerequisite).

These tests exercise the ACTUAL writeback safety chain (connect -> table backup
-> insert/update/delete -> activity recording -> commit/rollback) against a REAL
external database, which the SQLite suite cannot cover. They are the prerequisite
safety net for P4 (writeback consolidation) and P5 (multi-row/batch writeback).

SAFETY + GATING:
  - This directory is NOT under backend/tests, so the normal gate
    (`pytest backend/tests`) never collects it (no network in CI).
  - The whole module is SKIPPED unless env REALDB_WRITEBACK=1 is set.
  - Every test works ONLY against an isolated throwaway table it creates
    (FF_WB_TEST_TABLE, default `ff_wb_test`) and drops afterwards, plus the
    backup copy tables the writeback path makes. It never touches any other
    table in the schema.

RUN:
  REALDB_WRITEBACK=1 backend/.venv/bin/python -m pytest backend/tests_realdb -q
  (datasource read from data/platform.db id=$REALDB_DATASOURCE_ID, default 1;
   override the platform db path with REALDB_PLATFORM_DB.)
"""
import os
import sqlite3
import sys

# NOTE: abspath is REQUIRED — a non-normalized entry (".../tests_realdb/..") makes
# app.utils.crypto.__file__ contain "/../", which mis-resolves _KEY_FILE to an
# auto-generated tests_realdb/data/.fernet_key instead of the real data/.fernet_key,
# so the stored datasource password can't be decrypted.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

ENABLED = os.environ.get("REALDB_WRITEBACK") == "1"
FF_WB_TEST_TABLE = os.environ.get("FF_WB_TEST_TABLE", "ff_wb_test")
DS_ID = int(os.environ.get("REALDB_DATASOURCE_ID", "1"))
PLATFORM_DB = os.environ.get(
    "REALDB_PLATFORM_DB",
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "platform.db"),
)

pytestmark = pytest.mark.skipif(not ENABLED, reason="set REALDB_WRITEBACK=1 to run real-DB writeback tests")


@pytest.fixture(scope="session")
def creds():
    """Connection params for the configured datasource (decrypted, never logged)."""
    if not os.path.exists(PLATFORM_DB):
        pytest.skip(f"platform db not found: {PLATFORM_DB}")
    from app.utils.crypto import decrypt_password
    c = sqlite3.connect(PLATFORM_DB)
    row = c.execute(
        "select host,port,username,password_encrypted,charset,db_type,database_name "
        "from datasource_config where id=?", (DS_ID,)).fetchone()
    c.close()
    if not row:
        pytest.skip(f"datasource id={DS_ID} not found")
    host, port, user, pwenc, charset, db_type, database_name = row
    if db_type != "mysql":
        pytest.skip(f"real-DB writeback test net currently targets mysql; got {db_type}")
    schema = database_name or user  # config db_name may be null; mysql schema == user here
    return {
        "host": host, "port": int(port), "user": user, "pw": decrypt_password(pwenc),
        "pwenc": pwenc, "charset": charset or "utf8", "db_type": db_type, "schema": schema,
    }


@pytest.fixture(scope="session")
def raw(creds):
    """Raw pymysql connection for setup/teardown/verification (separate from the writeback path)."""
    from app.utils.remote_db import _get_mysql_conn
    try:
        conn = _get_mysql_conn(creds["host"], creds["port"], creds["user"], creds["pw"], creds["schema"])
    except Exception as exc:  # network / auth — skip rather than fail the net
        pytest.skip(f"cannot reach real datasource: {type(exc).__name__}: {exc}")
    yield conn
    conn.close()


@pytest.fixture()
def mysql_table(raw):
    """Fresh isolated test table; dropped (with its backup copies) after each test."""
    cur = raw.cursor()

    def drop_artifacts():
        cur.execute("SHOW TABLES LIKE %s", (FF_WB_TEST_TABLE + "%",))
        for (tn,) in cur.fetchall():
            cur.execute(f"DROP TABLE IF EXISTS `{tn}`")
        raw.commit()

    drop_artifacts()
    cur.execute(f"CREATE TABLE `{FF_WB_TEST_TABLE}` (id INT PRIMARY KEY, name VARCHAR(64), amount INT)")
    raw.commit()

    class Helper:
        table = FF_WB_TEST_TABLE
        def count(self):
            raw.commit()  # refresh the InnoDB REPEATABLE-READ snapshot before reading
            cur.execute(f"SELECT COUNT(*) FROM `{FF_WB_TEST_TABLE}`"); return cur.fetchone()[0]
        def get(self, rid):
            raw.commit()  # refresh read view
            cur.execute(f"SELECT id,name,amount FROM `{FF_WB_TEST_TABLE}` WHERE id=%s", (rid,)); return cur.fetchone()
        def backup_tables(self):
            cur.execute("SHOW TABLES LIKE %s", (FF_WB_TEST_TABLE + "\\_bak%",))
            return [r[0] for r in cur.fetchall()]
        def rows_of(self, tn):
            cur.execute(f"SELECT id,name,amount FROM `{tn}` ORDER BY id"); return cur.fetchall()

    try:
        yield Helper()
    finally:
        drop_artifacts()


@pytest.fixture()
def platform_db(creds, mysql_table, tmp_path):
    """File-backed platform session + ORM datasource/table_config/field_config for the test
    table. File-backed (NOT in-memory) so that record_writeback_activity's
    inspect(bind).has_table(...) opens an independent connection like production, instead of
    churning the session's transaction (an in-memory SingletonThreadPool artifact)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import DatasourceConfig, TableConfig, FieldConfig
    eng = create_engine(f"sqlite:///{tmp_path}/platform.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    ds = DatasourceConfig(project_id=1, datasource_code="RTDS", datasource_name="realdb-test", db_type="mysql",
        host=creds["host"], port=creds["port"], username=creds["user"], password_encrypted=creds["pwenc"],
        charset=creds["charset"], connect_timeout_seconds=10, status="enabled", created_by="rt", updated_by="rt")
    db.add(ds); db.flush()
    tc = TableConfig(project_id=1, table_config_code="RTTC", datasource_id=ds.id, table_name=mysql_table.table,
        table_alias="回写测试表", db_name=creds["schema"], schema_name=None, primary_key_fields="id", config_version=1,
        allow_export_current=1, allow_export_all=1, allow_import_writeback=1, allow_insert_rows=1, allow_delete_rows=1,
        template_reserved_blank_rows=0, backup_keep_count=5, strict_template_version=0, strict_field_order=0,
        status="enabled", created_by="rt", updated_by="rt")
    db.add(tc); db.flush()

    def mkf(name, order, pk=0):
        return FieldConfig(table_config_id=tc.id, field_name=name,
            db_data_type=("int" if name in ("id", "amount") else "varchar"), field_order_no=order,
            is_displayed=1, is_editable=1, is_required=0, is_primary_key=pk, is_unique_key=0,
            is_system_field=0, include_in_export=1, include_in_import=1, created_by="rt", updated_by="rt")
    fields = [mkf("id", 1, 1), mkf("name", 2), mkf("amount", 3)]
    for f in fields:
        db.add(f)
    db.commit()
    yield {"db": db, "ds": ds, "tc": tc, "fields": fields, "pw": creds["pw"]}
    db.close()
