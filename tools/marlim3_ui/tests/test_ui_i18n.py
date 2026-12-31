"""Translation catalogues (``resources/i18n/*.json``): one file per language, kept in step.

Run: ``uv run pytest tests/test_ui_i18n.py``
"""

from __future__ import annotations

import json
import re

import pytest

from marlim3_ui.core import i18n

PLACEHOLDER = re.compile(r"{(\w+)}")


def _pairs(code: str) -> list[tuple[str, str]]:
    text = (i18n.CATALOGUE_DIR / f"{code}.json").read_text(encoding="utf-8")
    return json.loads(text, object_pairs_hook=list)


@pytest.mark.parametrize("code", i18n.LANGUAGES)
def test_each_file_is_a_sorted_object_of_strings_without_duplicates(code):
    pairs = _pairs(code)
    keys = [k for k, _v in pairs]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    assert not duplicates, f"{code}: {duplicates}"  # the later one would silently win
    assert keys == sorted(keys), f"{code}: keep the keys sorted so both files read side by side"
    assert all(isinstance(v, str) and v for _k, v in pairs)


def test_both_languages_have_the_same_keys_and_placeholders():
    pt, en = i18n.catalogue("pt-BR"), i18n.catalogue("en")
    assert set(pt) == set(en), sorted(set(pt) ^ set(en))
    differing = [k for k in pt if set(PLACEHOLDER.findall(pt[k])) != set(PLACEHOLDER.findall(en[k]))]
    assert not differing, differing


def test_tr_fills_placeholders_falls_back_and_switches_language():
    try:
        i18n.set_language("en")
        assert i18n.tr("status.runningCount", count=2) == "2 running"
        assert i18n.tr("no.such.key") == "no.such.key"
        assert i18n.tr("status.runningCount") == "{count} running"  # a missing value leaves the text whole
        i18n.set_language("xx")
        assert i18n.language() == i18n.DEFAULT
    finally:
        i18n.set_language(i18n.DEFAULT)
