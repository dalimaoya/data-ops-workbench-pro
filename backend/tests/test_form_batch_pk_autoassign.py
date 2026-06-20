"""批量回写:单列整数主键自动分配 MAX+1。

业务表用整数、NOT NULL、非自增主键(漏填会 NOT NULL 失败)——验证平台顺序补 id,
使台账新增行无论该列是否真·AUTO_INCREMENT 都能插入。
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
from app.models import DatasourceConfig, FieldConfig, FormSubmissionRow, TableConfig
from app.services.form_fill.batch_writeback import (
    _build_pk_allocator,
    _run_one_row,
    _single_integer_pk,
)
from app.utils.crypto import encrypt_password


def _setup(tmp_path: Path):
    biz = tmp_path / "biz.db"
    raw = sqlite3.connect(biz)
    # 整数主键、NOT NULL、无 PRIMARY KEY(不走 sqlite rowid 自增别名)→ 漏填即 NOT NULL 失败
    raw.execute("CREATE TABLE led (id INTEGER NOT NULL, name TEXT, amount TEXT)")
    raw.executemany("INSERT INTO led VALUES (?,?,?)", [(10, "a", "1"), (20, "b", "2")])  # MAX=20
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
    db.add(ds)
    db.flush()
    tc = TableConfig(
        table_config_code="TC1", datasource_id=ds.id, db_name=str(biz),
        table_name="led", table_alias="台账", primary_key_fields="id",
        status="enabled", allow_import_writeback=1,
    )
    db.add(tc)
    db.flush()
    db.add_all([
        FieldConfig(table_config_id=tc.id, field_name="id", db_data_type="INTEGER", field_order_no=1, is_primary_key=1, is_editable=0),
        FieldConfig(table_config_id=tc.id, field_name="name", field_alias="名称", db_data_type="TEXT", field_order_no=2, is_editable=1),
        FieldConfig(table_config_id=tc.id, field_name="amount", field_alias="金额", db_data_type="TEXT", field_order_no=3, is_editable=1),
    ])
    db.commit()
    fields = db.query(FieldConfig).filter(FieldConfig.table_config_id == tc.id).order_by(FieldConfig.field_order_no).all()
    return db, biz, tc, fields


def _row(rid: int, data: dict) -> FormSubmissionRow:
    # 不持久化,仅作 _run_one_row 的数据载体;row_pk_value=None 表示新增(insert)
    return FormSubmissionRow(
        id=rid, batch_id=1, row_no=rid, row_uid=f"u{rid}",
        data_json=json.dumps(data), validation_result_json='{"valid": true}',
        row_status="approved", row_pk_value=None,
    )


def test_single_integer_pk_detection(tmp_path):
    db, biz, tc, fields = _setup(tmp_path)
    assert _single_integer_pk(tc, fields) == "id"
    # 复合主键不自动分配(要求手填)
    tc.primary_key_fields = "id,name"
    assert _single_integer_pk(tc, fields) is None


def test_batch_insert_auto_assigns_sequential_pk(tmp_path):
    db, biz, tc, fields = _setup(tmp_path)
    schema = {"fields": [{"field_name": f.field_name} for f in fields]}
    rows = [_row(1, {"name": "x", "amount": "11"}), _row(2, {"name": "y", "amount": "22"})]

    raw = sqlite3.connect(biz)
    cur = raw.cursor()
    pk_alloc = _build_pk_allocator(cur, db_type="sqlite", table_qt="led", table_config=tc, fields=fields, rows=rows)
    assert pk_alloc == {"field": "id", "next": 20}

    new_pks = []
    for r in rows:
        res = _run_one_row(cur, db_type="sqlite", table_qt="led", fields=fields,
                           table_config=tc, schema=schema, row=r, pk_alloc=pk_alloc)
        assert res["kind"] == "insert"
        new_pks.append(res["new_pk"])
    raw.commit()

    assert new_pks == ["21", "22"]  # MAX(20)+1, +2
    got = sqlite3.connect(biz).execute("SELECT id, name FROM led WHERE name IN ('x','y') ORDER BY id").fetchall()
    assert got == [(21, "x"), (22, "y")]


def test_no_allocator_when_filler_supplied_pk(tmp_path):
    db, biz, tc, fields = _setup(tmp_path)
    rows = [_row(1, {"id": "99", "name": "z", "amount": "1"})]  # 用户自己填了主键
    raw = sqlite3.connect(biz)
    cur = raw.cursor()
    # 主键已填 → 不触发自动分配(尊重用户输入)
    assert _build_pk_allocator(cur, db_type="sqlite", table_qt="led", table_config=tc, fields=fields, rows=rows) is None
