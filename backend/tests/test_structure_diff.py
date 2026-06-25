"""结构巡检·列级差异:远程实时列 vs 已保存字段配置 → 新增/删除/类型变更。"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DatasourceConfig, FieldConfig, TableConfig, UserAccount
from app.services import table_config_actions as tca
from app.utils.crypto import encrypt_password


def _db(tmp: Path):
    engine = create_engine(f"sqlite:///{tmp / 'p.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def test_diff_managed_table_structure():
    with tempfile.TemporaryDirectory() as tmp:
        db = _db(Path(tmp))
        orig = tca.list_columns
        try:
            ds = DatasourceConfig(project_id=1, datasource_code="DS1", datasource_name="演示库",
                                  db_type="sqlite", host=":memory:", port=0, database_name=":memory:",
                                  username="x", password_encrypted=encrypt_password(""), status="enabled")
            admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")
            db.add_all([ds, admin])
            db.flush()
            tc = TableConfig(project_id=1, table_config_code="TC1", datasource_id=ds.id, db_name="demo",
                             table_name="t_demo", table_alias="演示表", primary_key_fields="id",
                             status="enabled", structure_check_status="changed", created_by="admin", updated_by="admin")
            db.add(tc)
            db.flush()
            # 已保存:id / name(TEXT) / email(VARCHAR)
            for i, (fn, fa, dt) in enumerate([("id", "主键", "INTEGER"), ("name", "名称", "TEXT"), ("email", "邮箱", "VARCHAR")]):
                db.add(FieldConfig(table_config_id=tc.id, field_name=fn, field_alias=fa, db_data_type=dt,
                                   field_order_no=i + 1, is_primary_key=1 if fn == "id" else 0,
                                   created_by="admin", updated_by="admin"))
            db.commit()

            # 远程实时:name 改类型(TEXT→VARCHAR)、新增 age、email 不见了(删除)
            def fake_list_columns(**kw):
                return [
                    {"field_name": "id", "db_data_type": "INTEGER", "is_primary_key": True},
                    {"field_name": "name", "db_data_type": "VARCHAR", "is_primary_key": False},
                    {"field_name": "age", "db_data_type": "INTEGER", "is_primary_key": False, "column_comment": "年龄"},
                ]
            tca.list_columns = fake_list_columns

            diff = tca.diff_managed_table_structure(tc.id, db, admin)
            assert diff["summary"] == {"added": 1, "removed": 1, "type_changed": 1}
            assert [a["field_name"] for a in diff["added"]] == ["age"]
            assert [r["field_name"] for r in diff["removed"]] == ["email"]
            tcg = diff["type_changed"][0]
            assert tcg["field_name"] == "name" and tcg["saved_type"] == "TEXT" and tcg["live_type"] == "VARCHAR"
            assert diff["table_alias"] == "演示表" and diff["saved_count"] == 3 and diff["live_count"] == 3
        finally:
            tca.list_columns = orig
            db.close()
