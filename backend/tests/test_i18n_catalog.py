"""Catalog-wide i18n integrity: zh/en parity, no empty values, placeholder match.

Guards the whole locales catalog (not just form_fill) against drift after the
backend i18n sweep — a missing translation, a key only in one language, or a
mismatched {placeholder} between zh and en would fail here.
"""

from __future__ import annotations

import json
import os
import re

_LOC = os.path.join(os.path.dirname(__file__), "..", "app", "i18n", "locales")
_PH = re.compile(r"\{(\w+)\}")


def _load(lang: str) -> dict:
    with open(os.path.join(_LOC, f"{lang}.json"), encoding="utf-8") as f:
        return json.load(f)


def test_zh_en_key_parity():
    zh, en = _load("zh"), _load("en")
    assert set(zh) == set(en), f"key set mismatch (zh^en): {set(zh) ^ set(en)}"


def test_no_empty_values():
    for lang in ("zh", "en"):
        d = _load(lang)
        empties = [k for k, v in d.items() if not str(v).strip()]
        assert not empties, f"{lang}.json has empty values: {empties[:10]}"


def test_placeholder_parity():
    zh, en = _load("zh"), _load("en")
    mismatch = {k: (zh[k], en[k]) for k in zh if set(_PH.findall(zh[k])) != set(_PH.findall(en[k]))}
    assert not mismatch, f"placeholder mismatch in {len(mismatch)} keys: {list(mismatch)[:10]}"
