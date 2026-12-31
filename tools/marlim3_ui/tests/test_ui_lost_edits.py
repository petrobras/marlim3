"""Edits that could be lost or misplaced: text beyond the first Unicode plane, files changed by other programs,
profiles of the library, and models closed.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_lost_edits.py``
"""

from __future__ import annotations

import gc
import json
import os
import shutil
import weakref

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.core import text_tools as tt  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_ap import window  # noqa: E402,F401  (fixture)
from marlim3_ui.tests.test_ui_english import EN  # noqa: E402
from marlim3_ui.tests.test_ui_text_editor import editor  # noqa: E402,F401  (fixture)

BUTTONS = QMessageBox.StandardButton


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "model.mr3"
    path.write_text(json.dumps({"sistema": "MULTIFASICO",
                                "tabela": [{"a": 1, "b": 2}, {"a": 3, "b": 4}, {"a": 5, "b": 6}]}, indent=2))
    return path


def _answers(monkeypatch, *given):
    """Answer the questions in turn; returns the texts asked."""
    asked, left = [], list(given)

    def question(_parent, _title, text, *_a, **_k):
        asked.append(text)
        return left.pop(0)

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return asked


# ---------------------------------------------------------------- the text editor


def test_offsets_and_editor_positions_with_characters_of_two_units():
    at = tt.Positions("a😀b😀c")
    assert [at.shown(i) for i in range(6)] == [0, 1, 3, 4, 6, 7]
    assert [at.offset(at.shown(i)) for i in range(6)] == list(range(6))
    assert at.offset(2) == 1  # between the two units: the character itself
    plain = tt.Positions("ação")
    assert plain.shown(3) == plain.offset(3) == 3


def test_a_search_finds_the_length_it_marks():
    assert tt.find_all("GROSSE Größe", "größe") == [7]
    assert tt.find_all("strasse", "ß") == []  # "ß" folds to two letters


def test_replace_all_after_an_emoji_changes_only_the_matches(editor):  # noqa: F811
    ed, bar = editor
    ed.setPlainText('{"nome": "poço 😀", "a": 10, "b": 10}')
    bar.open_bar(replace=True)
    bar.query.setText("10")
    bar.step(0)
    assert ed.textCursor().selectedText() == "10"
    bar.replacement.setText("25")
    bar.replace_all()
    assert ed.toPlainText() == '{"nome": "poço 😀", "a": 25, "b": 25}'


def test_replace_goes_past_the_text_it_wrote(editor):  # noqa: F811
    ed, bar = editor
    ed.setPlainText("10 10 10")
    bar.open_bar(replace=True)
    bar.query.setText("10")
    bar.replacement.setText("100")
    bar.search()
    for _ in range(3):
        bar.replace()
    assert ed.toPlainText() == "100 100 100"


def test_brackets_marked_after_an_emoji(editor):  # noqa: F811
    ed, _bar = editor
    ed.setPlainText('["😀", [1]]')
    ed.analyse()
    cursor = ed.textCursor()
    cursor.setPosition(ed.positions().shown(6))  # before the inner bracket
    ed.setTextCursor(cursor)
    assert [s.cursor.selectedText() for s in ed.layers["brackets"]] == ["[", "]"]


# ---------------------------------------------------------------- models


def test_a_closed_model_leaves_the_memory(window, model):  # noqa: F811
    tab = window.open_path(model)
    for view in ("table", "text", "summary"):
        tab.show_view(view)
    seen = weakref.ref(tab.docs)
    window.close_tab(tab)
    del tab
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        gc.collect()
    assert seen() is None


def test_one_question_for_many_changes_from_outside(window, model, monkeypatch):  # noqa: F811
    tab = window.open_path(model)
    assert tab.docs.edit_text("/sistema", "INJETOR")
    messages = tab.messages
    asked = []

    def ask():  # while it is open the file changes again, and the watcher tells it
        asked.append(1)
        if len(asked) < 3:
            model.write_text(json.dumps({"sistema": "x" * len(asked) * 10}))
            tab.docs.externalChange.emit()

    monkeypatch.setattr(messages, "_ask_reload", ask)
    model.write_text(json.dumps({"sistema": "y"}))
    tab.docs.externalChange.emit()
    assert len(asked) == 3  # one after the other: a question per change not seen yet, none inside another
    assert not messages._asking


def test_the_ambient_chart_of_a_model_with_english_keys(window, tmp_path):  # noqa: F811
    from marlim3_ui.ui.edit.xy_full import AmbientChart

    case = tmp_path / "case"
    shutil.copytree(EN.parent, case)
    tab = window.open_path(case / EN.name)
    chart = AmbientChart(tab.docs)
    chart.refresh()
    assert chart.plot.legend.items
    chart.deleteLater()


def test_a_right_click_keeps_the_cells_selected(window, model):  # noqa: F811
    tab = window.open_path(model)
    window.docs.select("/tabela")
    table = tab.table
    view, m = table.view, table.model
    flag = QItemSelectionModel.SelectionFlag
    view.selectionModel().clearSelection()
    for row in (0, 1):
        for col in (0, 1):
            view.selectionModel().select(m.index(row, col), flag.Select)
    before = len(view.selectedIndexes())
    assert before >= 4
    table.build_context_menu(view.visualRect(m.index(1, 1)).center())
    assert len(view.selectedIndexes()) == before and view.currentIndex() == m.index(1, 1)
    table.build_context_menu(view.visualRect(m.index(2, 0)).center())
    assert m.index(0, 0) not in view.selectedIndexes() and view.currentIndex() == m.index(2, 0)  # another cell


# ---------------------------------------------------------------- AP and library


def test_an_ap_file_changed_elsewhere_is_not_overwritten_in_silence(window, tmp_path, monkeypatch):  # noqa: F811
    window.show_page("generator")
    page = window.generator.ap
    path = tmp_path / "ap.json"
    assert page.write(path)
    page.change(lambda data: data.update(nthread=3))
    path.write_text('{"tipoAP": 0, "nthread": 77}')
    asked = _answers(monkeypatch, BUTTONS.No, BUTTONS.Yes)
    assert not page.save() and json.loads(path.read_text())["nthread"] == 77 and page.history.dirty
    assert page.save() and json.loads(path.read_text())["nthread"] == 3
    assert asked == [tr("dialog.overwriteDisk.text", name="ap.json")] * 2
    assert page.save() and len(asked) == 2  # its own file: no question


def test_a_typed_profile_is_not_discarded_in_silence(window, tmp_path, monkeypatch):  # noqa: F811
    window.prefs.set(pref.LIBRARY_FOLDER, str(tmp_path / "library"))
    window.show_page("library")
    editor = window.library.profiles["temperature"].editor  # noqa: F811
    for name in ("A", "B"):
        editor.new()
        editor.name.setText(name)
        editor.table.set_points([0, -100], [25, 4])
        assert editor.save()
    first = editor.saved.item(0)
    editor._open(first)
    assert not editor.changed
    editor.table.item(0, 1).setText("30")
    asked = _answers(monkeypatch, BUTTONS.Cancel, BUTTONS.Cancel, BUTTONS.Cancel, BUTTONS.Discard)
    editor.new()
    editor.saved.setCurrentItem(editor.saved.item(1))  # what a click does before ``itemClicked``
    editor._open(editor.saved.item(1))
    assert editor.saved.currentItem().text() == editor.name.text() == "A"
    assert editor.table.points()[1] == [30, 4]
    assert not window._confirm_unsaved()
    assert asked == [tr("lib.unsaved", name="A")] * 2 + [tr("lib.unsavedClose", name="A")]
    editor._open(editor.saved.item(1))
    assert editor.name.text() == "B" and not editor.changed and window._confirm_unsaved()


def test_other_units_do_not_count_as_a_change_of_a_profile(window):  # noqa: F811
    editor = window.library.profiles["temperature"].editor  # noqa: F811
    editor.table.set_points([0, -100], [25, 4])
    editor.table.apply_units()
    assert not editor.changed
    editor.table.item(0, 1).setText("30")
    editor.table.apply_units()
    assert editor.changed
