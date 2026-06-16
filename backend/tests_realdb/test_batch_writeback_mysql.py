"""P5-2 S2/S3/S4 (real MySQL): execute_batch_writeback transaction + partial-policy semantics
that SQLite cannot validate — one-backup-per-batch, all_or_nothing whole-batch rollback,
allow_partial per-row commit/rollback, batch/row counters + status + audit anchor."""

import json
import types

from app.models import FieldChangeLog, FormSubmissionBatch, FormSubmissionRow, WritebackLog
from app.services.form_fill import FormFillError
from app.services.form_fill.batch_writeback import execute_batch_writeback

SCHEMA = {"fields": [{"field_name": "id"}, {"field_name": "name"}, {"field_name": "amount"}]}
FORM = types.SimpleNamespace(form_name="批量测试表单")


def _mk_batch(db, policy):
    b = FormSubmissionBatch(project_id=1, form_id=1, batch_code=f"BWB-{policy}", submitter_user="rt",
                            partial_policy=policy, status="approved")
    db.add(b)
    db.flush()
    return b


def _mk_row(db, batch, n, data, pk=None, op=None):
    r = FormSubmissionRow(project_id=1, batch_id=batch.id, row_no=n, row_uid=f"u{n}",
                          row_pk_value=pk, operation_type=op, data_json=json.dumps(data),
                          row_status="submitted")
    db.add(r)
    db.flush()
    return r


def _call(p, batch, rows):
    return execute_batch_writeback(
        p["db"], batch=batch, rows=rows, form=FORM, table_config=p["tc"], datasource=p["ds"],
        datasource_password=p["pw"], fields=p["fields"], schema=SCHEMA, operator_user="rt")


def test_batch_all_or_nothing_happy(platform_db, mysql_table):
    p, m = platform_db, mysql_table
    # pre-insert id=10 directly on MySQL so the update row has a target
    from app.utils.remote_db import _get_mysql_conn
    raw = _get_mysql_conn(p["ds"].host, p["ds"].port, p["ds"].username, p["pw"], p["tc"].db_name)
    rc = raw.cursor(); rc.execute(f"INSERT INTO `{m.table}` (id,name,amount) VALUES (10,'old',5)"); raw.commit(); raw.close()

    batch = _mk_batch(p["db"], "all_or_nothing")
    rows = [_mk_row(p["db"], batch, 1, {"id": "1", "name": "a", "amount": "100"}),
            _mk_row(p["db"], batch, 2, {"id": "2", "name": "b", "amount": "200"}),
            _mk_row(p["db"], batch, 3, {"id": "10", "name": "upd", "amount": "9"}, pk="10")]
    p["db"].commit()

    _call(p, batch, rows)

    assert m.get(1) == (1, "a", 100) and m.get(2) == (2, "b", 200)
    assert m.get(10) == (10, "upd", 9)                 # update applied
    assert batch.status == "written_back"
    assert batch.row_written_back == 3 and batch.row_failed == 0
    assert rows[0].row_status == "written_back" and rows[0].writeback_log_id
    assert rows[0].row_pk_value == "1"                 # insert pk backfilled
    wl = p["db"].query(WritebackLog).filter(WritebackLog.writeback_batch_no == batch.writeback_batch_no).one()
    assert wl.writeback_status == "success"
    anchors = {c.submission_row_id for c in p["db"].query(FieldChangeLog).filter(
        FieldChangeLog.writeback_log_id == wl.id)}
    assert anchors == {r.id for r in rows}             # every field_change_log carries its row anchor


def test_batch_all_or_nothing_rolls_back_whole_batch(platform_db, mysql_table):
    p, m = platform_db, mysql_table
    backups_before = set(m.backup_tables())
    batch = _mk_batch(p["db"], "all_or_nothing")
    rows = [_mk_row(p["db"], batch, 1, {"id": "1", "name": "a", "amount": "100"}),
            # this update targets a non-existent pk -> writeback_record_not_found -> aborts batch
            _mk_row(p["db"], batch, 2, {"id": "999", "name": "x"}, pk="999")]
    p["db"].commit()

    try:
        _call(p, batch, rows)
        assert False, "all_or_nothing batch with a failing row should raise"
    except FormFillError:
        pass

    assert m.count() == 0                               # row 1 was rolled back too (whole batch)
    leaked = [b for b in m.backup_tables() if b not in backups_before]
    assert not leaked, f"failed all_or_nothing batch leaked backup tables: {leaked}"


def test_batch_allow_partial_commits_good_rows(platform_db, mysql_table):
    p, m = platform_db, mysql_table
    batch = _mk_batch(p["db"], "allow_partial")
    rows = [_mk_row(p["db"], batch, 1, {"id": "1", "name": "a", "amount": "100"}),
            _mk_row(p["db"], batch, 2, {"id": "888", "name": "x"}, pk="888"),  # fails (no such pk)
            _mk_row(p["db"], batch, 3, {"id": "3", "name": "c", "amount": "300"})]
    p["db"].commit()

    _call(p, batch, rows)

    assert m.get(1) == (1, "a", 100) and m.get(3) == (3, "c", 300)  # good rows committed
    assert m.count() == 2                                            # failed row not written
    assert batch.status == "partially_written_back"
    assert batch.row_written_back == 2 and batch.row_failed == 1
    assert rows[1].row_status == "failed" and rows[1].error_message
    wl = p["db"].query(WritebackLog).filter(WritebackLog.writeback_batch_no == batch.writeback_batch_no).one()
    assert wl.writeback_status == "partial"
    assert set(m.backup_tables())                                   # backup retained (business committed)
