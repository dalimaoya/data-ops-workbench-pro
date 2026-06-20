"""撤销单次填报回写 undo_submission_writeback 行为测试(temp SQLite 业务表)。

覆盖:update 还原、改写后冲突跳过(不覆盖他人改动)、insert 删除。
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import (
    DatasourceConfig,
    FieldChangeLog,
    FieldConfig,
    FormSubmission,
    ProjectForm,
    TableConfig,
    UserAccount,
    WritebackLog,
)
from app.services.form_fill import undo_submission_writeback
from app.utils.crypto import encrypt_password


def _setup(tmp_path: Path):
    biz = tmp_path / "biz.db"
    raw = sqlite3.connect(biz)
    raw.execute("CREATE TABLE gov (id TEXT PRIMARY KEY, name TEXT, amount TEXT)")
    raw.executemany("INSERT INTO gov VALUES (?,?,?)", [("1", "alpha", "100"), ("2", "beta", "200")])
    raw.commit()
    raw.close()

    engine = create_engine(f"sqlite:///{tmp_path / 'platform.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()

    ds = DatasourceConfig(
        datasource_code="DS1", datasource_name="biz", db_type="sqlite",
        host=str(biz), port=0, database_name=str(biz), username="x",
        password_encrypted=encrypt_password(""), charset="utf8", status="enabled",
    )
    db.add(ds); db.flush()
    tc = TableConfig(
        table_config_code="TC1", datasource_id=ds.id, db_name=str(biz),
        table_name="gov", table_alias="政务", primary_key_fields="id", status="enabled",
    )
    db.add(tc); db.flush()
    db.add_all([
        FieldConfig(table_config_id=tc.id, field_name="id", db_data_type="TEXT", field_order_no=1, is_primary_key=1),
        FieldConfig(table_config_id=tc.id, field_name="name", field_alias="名称", db_data_type="TEXT", field_order_no=2),
        FieldConfig(table_config_id=tc.id, field_name="amount", field_alias="金额", db_data_type="TEXT", field_order_no=3),
    ])
    form = ProjectForm(
        project_id=1, table_config_id=tc.id, form_code="FM1", form_name="政务表单",
        form_type="single_table", form_schema_json="{}", submit_mode="review_writeback",
        status="published", storage_mode="managed", design_mode="schema",
    )
    db.add(form); db.flush()
    admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.commit()
    return db, biz, ds, tc, form, admin


def _make_writeback(db, ds, tc, form, *, batch, sub_code, changes):
    wb = WritebackLog(
        project_id=1, writeback_batch_no=batch, table_config_id=tc.id, datasource_id=ds.id,
        backup_version_no="", total_row_count=1, success_row_count=1, failed_row_count=0,
        updated_row_count=1, writeback_status="success", operator_user="admin",
    )
    db.add(wb); db.flush()
    for ch in changes:
        db.add(FieldChangeLog(
            writeback_log_id=wb.id, row_pk_value=ch["pk"], field_name=ch["field"],
            old_value=ch["old"], new_value=ch["new"], change_type=ch.get("type", "update"),
        ))
    sub = FormSubmission(
        project_id=1, task_id=0, form_id=form.id, folder_id=None,
        submission_code=sub_code, submitter_user="filler", status="written_back",
        data_json="{}", writeback_batch_no=batch,
    )
    db.add(sub); db.commit()
    return sub


def _biz(biz: Path, sql: str, params=()):
    raw = sqlite3.connect(biz)
    rows = raw.execute(sql, params).fetchall()
    raw.commit()
    raw.close()
    return rows


def test_undo_update_reverts_row(tmp_path):
    db, biz, ds, tc, form, admin = _setup(tmp_path)
    _biz(biz, "UPDATE gov SET name='ALPHA' WHERE id='1'")  # 模拟回写改值
    sub = _make_writeback(db, ds, tc, form, batch="WB1", sub_code="S1",
                          changes=[{"pk": "1", "field": "name", "old": "alpha", "new": "ALPHA"}])
    row = undo_submission_writeback(db, user=admin, submission_id=sub.id)
    assert _biz(biz, "SELECT name FROM gov WHERE id='1'")[0][0] == "alpha"  # 已还原
    assert row.status == "approved"
    undo_logs = db.query(WritebackLog).filter(WritebackLog.writeback_batch_no.like("FFUNDO%")).all()
    assert len(undo_logs) == 1 and undo_logs[0].updated_row_count == 1


def test_undo_skips_conflict(tmp_path):
    db, biz, ds, tc, form, admin = _setup(tmp_path)
    _biz(biz, "UPDATE gov SET name='ALPHA' WHERE id='1'")
    sub = _make_writeback(db, ds, tc, form, batch="WB2", sub_code="S2",
                          changes=[{"pk": "1", "field": "name", "old": "alpha", "new": "ALPHA"}])
    _biz(biz, "UPDATE gov SET name='MANUAL' WHERE id='1'")  # 回写后又被改
    row = undo_submission_writeback(db, user=admin, submission_id=sub.id)
    assert _biz(biz, "SELECT name FROM gov WHERE id='1'")[0][0] == "MANUAL"  # 未被覆盖
    diff = json.loads(row.diff_json or "{}")
    assert diff["undo"]["skipped"] and diff["undo"]["reverted_rows"] == 0


def test_undo_insert_deletes_row(tmp_path):
    db, biz, ds, tc, form, admin = _setup(tmp_path)
    _biz(biz, "INSERT INTO gov VALUES ('9','new9','900')")  # 模拟 insert 回写
    sub = _make_writeback(db, ds, tc, form, batch="WB3", sub_code="S3",
                          changes=[{"pk": "9", "field": "name", "old": None, "new": "new9", "type": "insert"},
                                   {"pk": "9", "field": "amount", "old": None, "new": "900", "type": "insert"}])
    undo_submission_writeback(db, user=admin, submission_id=sub.id)
    assert _biz(biz, "SELECT COUNT(*) FROM gov WHERE id='9'")[0][0] == 0  # 已删除
