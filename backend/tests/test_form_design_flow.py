"""P1 slices 1+2: form-design API (create/activate version) + engine integration in submission."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DatasourceConfig, FieldConfig, ProjectForm, TableConfig, UserAccount
from app.services.form_design import activate_design_version, create_design_version
from app.services.form_fill import FormFillError, _prepare_submission_payload
from app.services.project_context import ensure_default_project, ensure_project_root_folder


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)()


def _setup(db):
    project = ensure_default_project(db)
    root = ensure_project_root_folder(db, project.id)
    ds = DatasourceConfig(
        project_id=project.id, datasource_code="DS", datasource_name="DS", db_type="sqlite",
        host=":memory:", port=0, database_name=":memory:", username="u", password_encrypted="", status="enabled",
    )
    db.add(ds)
    db.flush()
    tc = TableConfig(
        project_id=project.id, table_config_code="TC", datasource_id=ds.id, table_name="t",
        table_alias="表", primary_key_fields="id", status="enabled",
    )
    db.add(tc)
    db.flush()
    form = ProjectForm(
        project_id=project.id, folder_id=root.id, table_config_id=tc.id, form_code="F1",
        form_name="表单", form_type="single_table", form_schema_json="{}", submit_mode="review_writeback",
        status="enabled",
    )
    db.add(form)
    db.flush()
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")
    db.add(admin)
    db.flush()
    return project, root, tc, form, admin


def test_designer_form_validates_via_engine_and_applies_defaults():
    db = _session()
    try:
        _, _root, _tc, form, admin = _setup(db)
        version = create_design_version(
            db, user=admin, form_id=form.id,
            fields=[
                {"field_key": "biz_code", "label": "编码", "db_mapping_field": "biz_code", "is_required": True},
                {"field_key": "amount", "label": "金额", "field_type": "number", "db_mapping_field": "amount"},
                {"field_key": "region", "label": "区域", "db_mapping_field": "region", "default_value": "默认区"},
            ],
            validations=[{"rule_type": "range", "field_key": "amount", "config": {"min": 0, "max": 100}}],
        )
        activate_design_version(db, user=admin, version_id=version.id)
        db.flush()
        assert form.current_version_id == version.id
        assert form.design_mode == "designer"

        # invalid: amount out of range -> structured engine error located on field_key
        _, validation, diff = _prepare_submission_payload(
            db, form_id=form.id, data={"biz_code": "X", "amount": "999"}, validation_result=None, block_invalid=False,
        )
        assert validation["valid"] is False
        assert any(e["field_key"] == "amount" and e["rule_type"] == "range" for e in validation["errors"])
        assert diff["mode"] == "designer"

        # valid + default applied; prepared_data keyed by physical column (db_mapping_field)
        prepared, validation2, _ = _prepare_submission_payload(
            db, form_id=form.id, data={"biz_code": "X", "amount": "50"}, validation_result=None, block_invalid=True,
        )
        assert validation2["valid"] is True
        assert prepared["region"] == "默认区"  # default applied
        assert prepared["amount"] == "50"

        # missing required field is blocked
        try:
            _prepare_submission_payload(
                db, form_id=form.id, data={"amount": "50"}, validation_result=None, block_invalid=True,
            )
            raise AssertionError("expected FormFillError for missing required field")
        except FormFillError as exc:
            assert exc.status_code == 400
    finally:
        db.close()


def test_create_design_version_rejections():
    db = _session()
    try:
        _, _root, tc, form, admin = _setup(db)
        # known columns = {'biz_code'} so the mapping-must-be-physical check has teeth
        db.add(FieldConfig(table_config_id=tc.id, field_name="biz_code", db_data_type="varchar", field_order_no=1, is_displayed=1))
        db.commit()

        for bad_fields in (
            [{"field_key": "a", "db_mapping_field": "biz_code"}, {"field_key": "a", "db_mapping_field": "biz_code"}],  # dup key
            [{"field_key": "a", "db_mapping_field": ""}],  # empty mapping
            [{"field_key": "a", "db_mapping_field": "nonexistent_col"}],  # not a physical column
        ):
            try:
                create_design_version(db, user=admin, form_id=form.id, fields=bad_fields)
                raise AssertionError(f"expected rejection for {bad_fields}")
            except FormFillError:
                db.rollback()
    finally:
        db.close()


def test_legacy_schema_form_uses_unchanged_path():
    db = _session()
    try:
        _, _root, _tc, form, _admin = _setup(db)
        # form is schema-mode, no design version
        _prepared, validation, diff = _prepare_submission_payload(
            db, form_id=form.id, data={"x": "1"}, validation_result=None, block_invalid=False,
        )
        assert form.design_mode == "schema" and form.current_version_id is None
        assert diff.get("mode") != "designer"  # legacy path, not the engine
        assert "valid" in validation
    finally:
        db.close()


if __name__ == "__main__":
    test_designer_form_validates_via_engine_and_applies_defaults()
    test_create_design_version_rejections()
    test_legacy_schema_form_uses_unchanged_path()
    print("ok")
