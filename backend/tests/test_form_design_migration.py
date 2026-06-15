"""P1 form-design data model: schema_migration ledger, project_form columns, new tables."""

from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import FormDesignVersion, FormFieldDef, FormFieldValidation, ProjectForm
from app.services.project_context import (
    _ensure_schema_migration_table,
    _run_form_design_columns_migration,
)


def test_form_design_columns_migration_is_idempotent_and_default_preserving():
    conn = sqlite3.connect(":memory:")
    try:
        cur = conn.cursor()
        # legacy project_form WITHOUT the new columns + a historical row
        cur.execute("CREATE TABLE project_form (id INTEGER PRIMARY KEY, form_code TEXT, form_schema_json TEXT)")
        cur.execute("INSERT INTO project_form (id, form_code, form_schema_json) VALUES (1, 'F1', '{}')")
        _ensure_schema_migration_table(cur)

        _run_form_design_columns_migration(cur)

        cols = {r[1] for r in cur.execute("PRAGMA table_info(project_form)")}
        assert {"current_version_id", "design_mode", "multi_row_enabled"} <= cols
        # legacy row keeps baseline behavior: schema mode, no design version, single-row
        row = cur.execute(
            "SELECT design_mode, current_version_id, multi_row_enabled FROM project_form WHERE id = 1"
        ).fetchone()
        assert row == ("schema", None, 0)
        assert cur.execute(
            "SELECT COUNT(*) FROM schema_migration WHERE migration_key = 'p1_form_design_columns'"
        ).fetchone()[0] == 1

        # idempotent: rerun does nothing, no duplicate ledger entry, no error
        _run_form_design_columns_migration(cur)
        assert cur.execute("SELECT COUNT(*) FROM schema_migration").fetchone()[0] == 1
    finally:
        conn.close()


def test_new_form_design_tables_create_and_accept_rows():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        form = ProjectForm(
            project_id=1, table_config_id=1, form_code="F1", form_name="表单1", form_schema_json="{}",
        )
        db.add(form)
        db.flush()
        # defaults preserve legacy behavior
        assert form.design_mode == "schema"
        assert form.current_version_id is None
        assert form.multi_row_enabled == 0

        version = FormDesignVersion(project_id=1, form_id=form.id, version_no=1, status="active", design_json="{}")
        db.add(version)
        db.flush()
        field = FormFieldDef(
            project_id=1, version_id=version.id, field_key="amount", label="金额",
            field_type="number", db_mapping_field="amount", is_required=1,
        )
        db.add(field)
        db.flush()
        rule = FormFieldValidation(
            project_id=1, version_id=version.id, field_def_id=field.id,
            rule_type="range", rule_config_json='{"min": 0}',
        )
        db.add(rule)
        db.commit()

        assert db.query(FormDesignVersion).count() == 1
        assert db.query(FormFieldDef).filter(FormFieldDef.db_mapping_field == "amount").count() == 1
        assert db.query(FormFieldValidation).filter(FormFieldValidation.rule_type == "range").count() == 1
    finally:
        db.close()


if __name__ == "__main__":
    test_form_design_columns_migration_is_idempotent_and_default_preserving()
    test_new_form_design_tables_create_and_accept_rows()
