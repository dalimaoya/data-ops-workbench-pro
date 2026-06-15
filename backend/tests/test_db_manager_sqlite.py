"""SQLite smoke coverage for DB manager route/service orchestration."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import Base
from app.models import DatasourceConfig, SystemOperationLog, UserAccount
from app.plugins.plugin_db_manager.routers.db_manager import (
    AddColumnRequest,
    ColumnDef,
    CreateIndexRequest,
    CreateTableRequest,
    DropIndexRequest,
    DropTableRequest,
    ModifyColumnRequest,
    RenameTableRequest,
    UpdateTableCommentRequest,
    add_column,
    create_index,
    create_table,
    drop_index,
    drop_table,
    export_ddl,
    get_table_data,
    get_table_structure,
    list_indexes,
    list_tables,
    modify_column,
    rename_table,
    update_table_comment,
)
from app.services.db_manager_column_sql import build_add_column_sql
from app.services.db_manager_table_sql import build_create_table_sql, build_update_table_comment_sql
from app.services.project_context import ensure_default_project
from app.utils.crypto import encrypt_password


def test_db_manager_sql_builders_escape_literals():
    datasource = DatasourceConfig(
        datasource_code="MYSQL_PREVIEW",
        datasource_name="MySQL Preview",
        db_type="mysql",
        host="127.0.0.1",
        port=3306,
        database_name="preview",
        schema_name=None,
        username="preview",
        password_encrypted="",
        charset="utf8",
        status="enabled",
    )

    create_sql = build_create_table_sql(
        datasource,
        table_name="demo",
        columns=[
            ColumnDef(
                name="name",
                type="VARCHAR(64)",
                default_value="O'Reilly",
                comment="owner's name",
            )
        ],
        comment="today's table",
    )["full_sql"]
    assert "DEFAULT 'O''Reilly'" in create_sql
    assert "COMMENT 'owner''s name'" in create_sql
    assert "COMMENT='today''s table'" in create_sql

    add_sql = build_add_column_sql(
        datasource,
        table_name="demo",
        column=ColumnDef(name="note", type="VARCHAR(64)", comment="reviewer's note"),
        after_column=None,
    )["full_sql"]
    assert "COMMENT 'reviewer''s note'" in add_sql

    update_sql = build_update_table_comment_sql(
        datasource,
        table_name="demo",
        comment="ship's log",
    )["sql"]
    assert "COMMENT='ship''s log'" in update_sql


def test_db_manager_sqlite_read_and_ddl_smoke(tmp_path):
    platform_db = tmp_path / "platform.db"
    biz_db = tmp_path / "biz.db"
    engine = create_engine(f"sqlite:///{platform_db}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    raw = sqlite3.connect(biz_db)
    raw.execute("CREATE TABLE demo (id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at TEXT)")
    raw.execute("CREATE UNIQUE INDEX idx_demo_name ON demo(name)")
    raw.executemany(
        "INSERT INTO demo (name, created_at) VALUES (?, ?)",
        [("alpha", "2026-05-26"), ("beta", "2026-05-27")],
    )
    raw.commit()
    raw.close()

    db = session_factory()
    try:
        project = ensure_default_project(db)
        datasource = DatasourceConfig(
            project_id=project.id,
            datasource_code="SMOKE_SQLITE",
            datasource_name="Smoke SQLite",
            db_type="sqlite",
            host=str(biz_db),
            port=0,
            database_name=str(biz_db),
            schema_name=None,
            username="smoke",
            password_encrypted=encrypt_password(""),
            charset="utf8",
            status="enabled",
        )
        db.add(datasource)
        db.commit()
        db.refresh(datasource)
        admin = UserAccount(username="admin", password_hash="x", role="superadmin", status="enabled")

        tables = list_tables(datasource_id=datasource.id, keyword="", db=db, user=admin)
        assert any(row["table_name"] == "demo" for row in tables["tables"])

        structure = get_table_structure(datasource_id=datasource.id, table_name="demo", db=db, user=admin)
        assert [column["name"] for column in structure["columns"]] == ["id", "name", "created_at"]

        indexes = list_indexes(datasource_id=datasource.id, table_name="demo", db=db, user=admin)
        assert any(index["name"] == "idx_demo_name" for index in indexes["indexes"])

        data = get_table_data(
            datasource_id=datasource.id,
            table_name="demo",
            limit=2,
            offset=0,
            order_by="id",
            order_dir="DESC",
            db=db,
            user=admin,
        )
        assert data["rows"][0]["name"] == "beta"

        ddl = export_ddl(datasource_id=datasource.id, table_name="demo", include_indexes=True, db=db, user=admin)
        assert "idx_demo_name" in ddl["ddl"]

        try:
            create_table(
                CreateTableRequest(
                    datasource_id=datasource.id,
                    table_name="bad_table",
                    columns=[ColumnDef(name="id", type="INTEGER"), ColumnDef(name="ID", type="INTEGER")],
                    execute=False,
                ),
                db=db,
                user=admin,
            )
            raise AssertionError("duplicate column check did not fire")
        except HTTPException as exc:
            assert exc.status_code == 400

        created = create_table(
            CreateTableRequest(
                datasource_id=datasource.id,
                table_name="preview_table",
                columns=[
                    ColumnDef(name="id", type="INTEGER", is_primary_key=True),
                    ColumnDef(name="title", type="TEXT"),
                ],
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert created["executed"] is True
        create_log = (
            db.query(SystemOperationLog)
            .filter(
                SystemOperationLog.operation_module == "库表管理",
                SystemOperationLog.operation_type == "建表",
                SystemOperationLog.target_name == "preview_table",
            )
            .one()
        )
        assert create_log.project_id == project.id

        added = add_column(
            AddColumnRequest(
                datasource_id=datasource.id,
                table_name="preview_table",
                column=ColumnDef(name="note", type="TEXT"),
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert added["executed"] is True

        modify_preview = modify_column(
            ModifyColumnRequest(
                datasource_id=datasource.id,
                table_name="preview_table",
                column_name="note",
                new_type="TEXT",
                execute=False,
            ),
            db=db,
            user=admin,
        )
        assert modify_preview["sql"] == "-- No changes specified"

        index_created = create_index(
            CreateIndexRequest(
                datasource_id=datasource.id,
                table_name="preview_table",
                index_name="idx_preview_note",
                columns=["note"],
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert index_created["executed"] is True

        index_dropped = drop_index(
            DropIndexRequest(
                datasource_id=datasource.id,
                table_name="preview_table",
                index_name="idx_preview_note",
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert index_dropped["executed"] is True

        renamed = rename_table(
            RenameTableRequest(
                datasource_id=datasource.id,
                old_name="preview_table",
                new_name="preview_renamed",
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert renamed["executed"] is True

        comment_result = update_table_comment(
            UpdateTableCommentRequest(
                datasource_id=datasource.id,
                table_name="preview_renamed",
                comment="hello",
                execute=True,
            ),
            db=db,
            user=admin,
        )
        assert comment_result["message"] == "SQLite 不支持表注释"

        dropped = drop_table(
            DropTableRequest(
                datasource_id=datasource.id,
                table_name="preview_renamed",
                confirm=True,
                backup_first=False,
            ),
            db=db,
            user=admin,
        )
        assert dropped["executed"] is True
    finally:
        db.close()


if __name__ == "__main__":
    test_db_manager_sql_builders_escape_literals()
    with tempfile.TemporaryDirectory() as tmp:
        test_db_manager_sqlite_read_and_ddl_smoke(Path(tmp))
