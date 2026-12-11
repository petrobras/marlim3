"""Texto: bracket pairs, folding, find/replace and go to line (``core/text_tools.py``, ``ui/edit/code_editor.py``).

Run: ``uv run pytest tests/test_ui_text_editor.py``
"""

from __future__ import annotations

import pytest

from marlim3_ui.core import text_tools as tt

TEXT = '{\n  "a": [1, 2],\n  "s": "{not [a bracket",\n  "o": {\n    "x": 1\n  }\n}\n'


def test_bracket_pairs_skip_strings():
    pairs = tt.bracket_pairs(TEXT)
    assert pairs[0] == len(TEXT) - 2 and pairs[len(TEXT) - 2] == 0
    s = TEXT.index('"{not')
    assert all(not (s <= k <= s + 16) for k in pairs)  # brackets inside the string are text
    a = TEXT.index("[")
    assert TEXT[pairs[a]] == "]"
    assert tt.bracket_at(pairs, TEXT, a) == (a, pairs[a])
    assert tt.bracket_at(pairs, TEXT, a + 1) == (a, pairs[a])  # just after it
    assert tt.bracket_at(tt.bracket_pairs("[1, 2"), "[1, 2", 0) == (0, -1)  # not closed


def test_fold_ranges_are_multi_line_objects_and_arrays():
    folds = tt.fold_ranges(TEXT, tt.bracket_pairs(TEXT))
    assert folds == {0: 6, 3: 5}  # the root and "o"; "a" opens and closes on one line


def test_find_all_ignores_case_unless_asked():
    assert tt.find_all("Abc abc ABC", "abc") == [0, 4, 8]
    assert tt.find_all("Abc abc ABC", "abc", case=True) == [4]
    assert tt.find_all("aaaa", "aa") == [0, 2] and tt.find_all("x", "") == []


pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")


@pytest.fixture
def editor(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from marlim3_ui.ui.edit.code_editor import CodeEditor, FindBar

    host = QWidget()
    lay = QVBoxLayout(host)
    ed = CodeEditor()
    bar = FindBar(ed, host)
    lay.addWidget(bar)
    lay.addWidget(ed)
    ed.setPlainText(TEXT)
    ed.analyse()
    qtbot.addWidget(host)
    host.resize(600, 400)
    host.show()
    yield ed, bar
    host.close()  # the host is kept alive until here


def test_gutter_folding_and_go_to_line(editor):
    ed, _bar = editor
    assert ed.gutter.width() >= ed.fontMetrics().horizontalAdvance("999")
    ed.toggle_fold(3)
    assert not ed.document().findBlockByNumber(4).isVisible() and ed.document().findBlockByNumber(5).isVisible() \
        is False
    ed.toggle_fold(0)
    ed.toggle_fold(0)  # unfolding the root keeps the inner fold
    assert ed.document().findBlockByNumber(2).isVisible() and not ed.document().findBlockByNumber(4).isVisible()
    ed.go_to_line(5)  # inside the fold: it opens
    assert ed.textCursor().blockNumber() == 4 and ed.document().findBlockByNumber(4).isVisible()


def test_brackets_and_current_line_are_highlighted(editor):
    ed, _bar = editor
    c = ed.textCursor()
    c.setPosition(TEXT.index("["))
    ed.setTextCursor(c)
    assert len(ed.layers["brackets"]) == 2 and len(ed.layers["line"]) == 1


def test_find_replace_and_replace_all_is_one_undo(editor):
    ed, bar = editor
    bar.open_bar(replace=True)
    bar.query.setText('"x"')
    assert bar.matches == [TEXT.index('"x"')] and bar.isVisible() and bar.replacement.isVisible()
    bar.query.setText("1")
    assert len(bar.matches) == 2
    bar.step(1)
    assert ed.textCursor().selectedText() == "1"
    bar.replacement.setText("9")
    bar.replace_all()
    assert "1" not in ed.toPlainText() and ed.toPlainText().count("9") == 2
    ed.undo()
    assert ed.toPlainText() == TEXT  # one undo step
    bar.close_bar()
    assert not bar.isVisible() and ed.layers["find"] == []
