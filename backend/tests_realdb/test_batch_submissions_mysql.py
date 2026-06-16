"""P5-3 (real MySQL): the batch submit_mode writeback paths end-to-end —
direct (submit -> auto-approve -> inline execute_batch_writeback) and
review_writeback (submit -> approve -> execute-writeback). Validates that the
service layer drives real writes to the managed table."""

import json

from app.models import FormApprovalRecord, ProjectForm, UserAccount
from app.services.form_fill import (
    create_form_batch,
    decide_batch_approval,
    execute_form_batch_writeback,
    submit_form_batch,
)


def _schema():
    return {"fields": [
        {"field_name": "id", "field_alias": "ID", "required": True, "editable": True},
        {"field_name": "name", "field_alias": "name", "editable": True},
        {"field_name": "amount", "field_alias": "amount", "editable": True},
    ]}


def _make_form(p, submit_mode):
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    p["db"].add(admin)
    form = ProjectForm(project_id=1, folder_id=None, table_config_id=p["tc"].id, form_code=f"FB-{submit_mode}",
                       form_name="批量回写表单", form_schema_json=json.dumps(_schema()), multi_row_enabled=1,
                       design_mode="schema", current_version_id=None, submit_mode=submit_mode,
                       status="enabled", created_by="admin", updated_by="admin")
    p["db"].add(form)
    p["db"].commit()
    return admin, form


def _rows(*data):
    return [{"data": d} for d in data]


def test_direct_submit_writes_back_real_mysql(platform_db, mysql_table):
    p, m = platform_db, mysql_table
    admin, form = _make_form(p, "direct")

    batch = create_form_batch(p["db"], user=admin, form_id=form.id, folder_id=None,
                              rows=_rows({"id": "1", "name": "a", "amount": "100"},
                                         {"id": "2", "name": "b", "amount": "200"}), submit=True)

    assert m.get(1) == (1, "a", 100) and m.get(2) == (2, "b", 200)   # written to real MySQL
    assert batch.status == "written_back" and batch.row_written_back == 2
    # direct mode left an auto-approved batch approval record
    rec = p["db"].query(FormApprovalRecord).filter(FormApprovalRecord.approval_target == "batch",
                                                   FormApprovalRecord.target_id == batch.id).one()
    assert rec.status == "approved"


def test_review_approve_then_execute_real_mysql(platform_db, mysql_table):
    p, m = platform_db, mysql_table
    admin, form = _make_form(p, "review_writeback")

    batch = create_form_batch(p["db"], user=admin, form_id=form.id, folder_id=None,
                              rows=_rows({"id": "5", "name": "e", "amount": "500"}))
    p["db"].commit()
    submit_form_batch(p["db"], user=admin, batch_id=batch.id)
    p["db"].commit()
    assert batch.status == "submitted"
    assert m.count() == 0                                            # approve hasn't written yet

    decide_batch_approval(p["db"], user=admin, batch_id=batch.id, action="approve")
    p["db"].commit()
    assert batch.status == "approved"
    assert m.count() == 0                                            # approve itself does not write

    execute_form_batch_writeback(p["db"], user=admin, batch_id=batch.id)
    assert m.get(5) == (5, "e", 500)                                # now written
    assert batch.status == "written_back"
