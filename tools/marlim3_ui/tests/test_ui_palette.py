"""The command palette: ranking (no widgets) and the popup on a real window.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_palette.py``
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from marlim3_ui.app import palette as model  # noqa: E402
from marlim3_ui.app.palette import Entry  # noqa: E402


def test_fold_drops_case_and_accents():
    assert model.fold("Ação Pressão") == "acao pressao"


def test_score_prefers_substrings_word_starts_and_runs():
    assert model.score("pre", "Pressão") > model.score("pre", "Supressor")
    assert model.score("abr", "Abrir arquivo") > model.score("abr", "Salvar e abrir")
    assert model.score("xyz", "Abrir") is None
    assert model.score("aa", "Abrir arquivo") is not None  # letters in order, not adjacent


def test_mode_prefixes():
    assert model.mode(">sal") == (("command",), "sal")
    assert model.mode("/dutos/0") == (("path",), "/dutos/0")
    assert model.mode("@dutos") == (("path",), "dutos")
    assert model.mode("abc")[0] == model.KINDS


def test_rank_orders_by_score_and_hides_paths_without_a_query():
    entries = [Entry("command", "Salvar", "Ctrl+S", "file.save"), Entry("command", "Salvar como", "", "file.saveAs"),
               Entry("path", "dutosProducao", "/dutosProducao", "/dutosProducao")]
    assert [e.key for e in model.rank(entries, "")] == ["file.save", "file.saveAs"]
    assert model.rank(entries, "salvar c")[0].key == "file.saveAs"
    assert [e.kind for e in model.rank(entries, "/duto")] == ["path"]
    assert model.rank(entries, ">duto") == []


def test_json_paths_are_breadth_first_and_capped():
    value = {"a": {"b": 1}, "lista": [{"x": 1}, 2]}
    paths = list(model.json_paths(value))
    assert [e.detail for e in paths][:2] == ["/a", "/lista"]
    titles = {e.detail: e.title for e in paths}
    assert titles["/lista/0"] == "lista › 0"
    assert titles["/lista/0/x"] == "x"
    assert {e.icon for e in paths} == {"object", "array", "field"}
    assert len(list(model.json_paths({str(i): i for i in range(100)}, limit=10))) == 10
    assert list(model.json_paths({"a~b/c": 1}))[0].detail == "/a~0b~1c"


def test_paths_match_their_name_unless_the_query_has_a_slash():
    entries = list(model.json_paths({"secao": [{"id": 1}], "id": 2}))
    assert [e.detail for e in model.rank(entries, "@secao")] == ["/secao", "/secao/0"]  # not /secao/0/id
    assert [e.detail for e in model.rank(entries, "/secao/0/id")][0] == "/secao/0/id"
