"""form_fill i18n 收口: error messages route through app.i18n.t with zh/en parity.

Guards the invariant that makes the conversion safe: zh values are byte-identical
to the original hardcoded Chinese (so zh-default tests stay green), while en is a
real translation reachable via the per-request language context.
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.i18n import set_lang, t
from app.models import UserAccount
from app.services.form_fill import FormFillError, get_form_task

_LOC = os.path.join(os.path.dirname(__file__), "..", "app", "i18n", "locales")


def _catalog(lang: str) -> dict:
    with open(os.path.join(_LOC, f"{lang}.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(autouse=True)
def _reset_lang():
    # ContextVar default is "zh"; ensure no test leaks a language to the next.
    yield
    set_lang("zh")


def test_form_fill_catalog_parity():
    zh, en = _catalog("zh"), _catalog("en")
    zh_keys = {k for k in zh if k.startswith("form_fill.")}
    en_keys = {k for k in en if k.startswith("form_fill.")}
    assert zh_keys, "no form_fill.* keys found"
    assert zh_keys == en_keys, f"zh/en key mismatch: {zh_keys ^ en_keys}"
    placeholder = re.compile(r"\{(\w+)\}")
    for k in zh_keys:
        assert zh[k].strip(), f"empty zh value for {k}"
        assert en[k].strip(), f"empty en value for {k}"
        assert en[k] != zh[k], f"untranslated (en==zh) for {k}: {en[k]!r}"
        # interpolation placeholders must match between languages
        assert set(placeholder.findall(zh[k])) == set(placeholder.findall(en[k])), \
            f"placeholder mismatch for {k}: zh={zh[k]!r} en={en[k]!r}"


def test_t_roundtrip_and_format():
    set_lang("zh")
    assert t("form_fill.form_not_found") == "填报表单不存在"
    assert t("form_fill.submission_validation_failed", error="X") == "填报数据校验未通过：X"
    set_lang("en")
    assert t("form_fill.form_not_found") == "Form not found"
    assert t("form_fill.writeback_execute_failed", error="boom") == "Failed to execute form writeback: boom"


def test_service_raise_is_localized():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    admin = UserAccount(id=1, username="admin", password_hash="x", role="superadmin", status="enabled")

    set_lang("en")
    with pytest.raises(FormFillError) as ei:
        get_form_task(db, user=admin, task_id=999999)
    assert str(ei.value) == "Form task not found"
    assert ei.value.status_code == 404

    set_lang("zh")
    with pytest.raises(FormFillError) as ei:
        get_form_task(db, user=admin, task_id=999999)
    assert str(ei.value) == "填报任务不存在"
