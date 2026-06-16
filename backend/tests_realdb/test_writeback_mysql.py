"""Real-MySQL single-row writeback safety chain (P5-0).

Exercises the actual online_write_ops path (connect -> table_backup -> exec ->
record -> commit/rollback) against a real MySQL test table. This is what the
SQLite suite cannot validate: dialect SQL (backtick quoting, %s placeholders),
real backup copy tables, and real transaction rollback.
"""
from app.services import online_write_ops as owo
from app.services.online_write_ops import OnlineWriteError
from app.services import db_ops


def _insert(p, **row):
    return owo.execute_inline_insert(
        p["db"], table_config=p["tc"], datasource=p["ds"], fields=p["fields"],
        datasource_password=p["pw"], row_data={k: str(v) for k, v in row.items()},
        primary_key_fields=["id"], operator_user="rt")


def test_inline_insert_update_delete(platform_db, mysql_table):
    p, m = platform_db, mysql_table

    r = _insert(p, id=1, name="alpha", amount=100)
    assert m.get(1) == (1, "alpha", 100)
    assert r.writeback_batch_no and r.backup_table  # a real backup table was made

    owo.execute_inline_update(
        p["db"], table_config=p["tc"], datasource=p["ds"], fields=p["fields"], datasource_password=p["pw"],
        changes=[{"pk_values": {"id": "1"}, "updates": {"amount": "250"}}],
        primary_key_fields=["id"], operator_user="rt", user_role="admin")
    assert m.get(1) == (1, "alpha", 250)

    owo.execute_delete_rows(
        p["db"], table_config=p["tc"], datasource=p["ds"], fields=p["fields"], datasource_password=p["pw"],
        pk_values=["1"], primary_key_fields=["id"], operator_user="rt")
    assert m.count() == 0


def test_backup_captures_pre_state(platform_db, mysql_table):
    """The backup made before an update must contain the PRE-update row."""
    p, m = platform_db, mysql_table
    _insert(p, id=7, name="g", amount=100)
    before_backups = set(m.backup_tables())

    owo.execute_inline_update(
        p["db"], table_config=p["tc"], datasource=p["ds"], fields=p["fields"], datasource_password=p["pw"],
        changes=[{"pk_values": {"id": "7"}, "updates": {"amount": "999"}}],
        primary_key_fields=["id"], operator_user="rt", user_role="admin")

    assert m.get(7) == (7, "g", 999)  # live table updated
    new_backups = [b for b in m.backup_tables() if b not in before_backups]
    assert new_backups, "update should have created a backup copy table"
    # the newest backup holds the pre-update snapshot (amount=100)
    assert (7, "g", 100) in m.rows_of(new_backups[-1])


def test_rollback_and_backup_cleanup_on_failure(platform_db, mysql_table):
    """A failing insert (duplicate PK) must leave the live table unchanged and not
    leak an unrecorded backup table."""
    p, m = platform_db, mysql_table
    _insert(p, id=3, name="x", amount=10)
    backups_after_ok = set(m.backup_tables())
    assert m.count() == 1

    try:
        _insert(p, id=3, name="dup", amount=20)  # duplicate PK -> must fail + rollback
        assert False, "duplicate-PK insert should have raised"
    except OnlineWriteError:
        pass

    assert m.count() == 1                       # no phantom row
    assert m.get(3) == (3, "x", 10)             # original intact
    leaked = [b for b in m.backup_tables() if b not in backups_after_ok]
    assert not leaked, f"failed writeback leaked backup tables: {leaked}"


def test_db_ops_dialect_and_txn(platform_db, mysql_table, creds):
    """Low-level db_ops primitives + real MySQL transaction rollback."""
    from app.utils.remote_db import _get_mysql_conn
    conn = _get_mysql_conn(creds["host"], creds["port"], creds["user"], creds["pw"], creds["schema"])
    try:
        cur = conn.cursor()
        qt = db_ops.qualified_table("mysql", mysql_table.table, None)
        ph = db_ops.placeholder("mysql")
        cols = ", ".join(db_ops.quote_col("mysql", c) for c in ("id", "name", "amount"))
        db_ops.exec_sql(cur, "mysql", f"INSERT INTO {qt} ({cols}) VALUES ({ph}, {ph}, {ph})", ["5", "e", "50"])
        conn.commit()
        assert mysql_table.get(5) == (5, "e", 50)

        # uncommitted insert + rollback -> must vanish
        db_ops.exec_sql(cur, "mysql", f"INSERT INTO {qt} ({cols}) VALUES ({ph}, {ph}, {ph})", ["6", "f", "60"])
        conn.rollback()
        assert mysql_table.get(6) is None
        assert mysql_table.get(5) == (5, "e", 50)  # committed row survived
    finally:
        conn.close()
