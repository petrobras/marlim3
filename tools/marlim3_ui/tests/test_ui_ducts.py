"""Dutos: the ducts table beside the XY, its length column and its nested columns (pytest-qt, offscreen)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QEvent, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"


def _folders(window):
    """Resultados › Múltiplos resultados (folders added by hand), shown."""
    window.show_page("results")
    window.results.workspaces.setCurrentWidget(window.results.folders)
    return window.results.folders


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"full-{tmp_path.name}")
    theme.apply(app, theme.DARK)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())  # fresh windows, closed tabs and tasks per test
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():  # closed windows are not deleted by Qt: free them
        if isinstance(w, MainWindow):
            w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.tasks.shutdown()
    install(AppContext())  # nothing of this test reaches the next


@pytest.fixture
def window(qtbot, prefs, monkeypatch):
    w = MainWindow(prefs)
    qtbot.addWidget(w)
    w.resize(1500, 900)
    w.show()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))
    return w


@pytest.fixture
def model(tmp_path):
    dst = tmp_path / "case" / DEMO.name
    dst.parent.mkdir()
    shutil.copy(DEMO, dst)
    return dst


def _ducts(window, model):
    tab = window.open_path(model)
    tab.show_view("ducts")
    QApplication.processEvents()
    return tab, tab.ducts.table.model


def _col(m, label):
    headers = [m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())]
    return next(i for i, h in enumerate(headers) if h == label or h.startswith(label + " ("))


def test_ducts_view_shows_the_production_ducts_with_their_length_after_the_coordinates(window, model):
    tab, m = _ducts(window, model)
    assert tab.current_view() == "ducts" and tab.xy.parent() is tab.ducts.slot  # the XY beside the table
    assert m.rowCount() == 4 and m.layout.base == "/dutosProducao"
    length = _col(m, i18n.tr("ducts.length"))
    headers = [m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())]
    assert headers[length - 1].startswith("yCoor")  # after the coordinates
    assert m.data(m.index(0, length)) == "200"  # (0, 0) → (0, 200)
    assert not m.flags(m.index(0, length)) & Qt.ItemFlag.ItemIsEditable  # computed, read-only
    y = _col(m, "yCoor")
    assert m.setData(m.index(0, y), "350")  # an edit: the length follows, as the XY does
    QApplication.processEvents()
    assert m.data(m.index(0, length)) == "350"
    tab.show_view("overview")
    assert tab.xy.parent() is tab.overview.split  # back in Tramo


def test_ducts_expand_nested_objects_into_columns(window, model):
    tab, m = _ducts(window, model)
    assert "condicoesIniciais" in [m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())]
    tab.ducts.expand.setChecked(True)
    m = tab.ducts.table.model
    headers = [m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())]
    assert "condicoesIniciais" not in headers and "discretizacao" not in headers
    temp = _col(m, "tempExterna")
    assert m.pointer_at(0, temp) == "/dutosProducao/0/condicoesIniciais/tempExterna"
    assert m.data(m.index(0, temp)) == "90.0, 80.0"  # as stored
    assert m.setData(m.index(0, temp), "70, 60")
    assert tab.docs.value["dutosProducao"][0]["condicoesIniciais"]["tempExterna"] == [70, 60]
    cells = _col(m, "nCelulas")
    assert m.data(m.index(0, cells)) == "2"  # one value per discretization group
    assert m.setData(m.index(0, cells), "4")
    assert tab.docs.value["dutosProducao"][0]["discretizacao"][0]["nCelulas"] == 4
    errors = []
    tab.docs.error.connect(errors.append)
    assert not m.setData(m.index(0, cells), "4, 5")  # two values for one group: refused, said why
    assert errors and "nCelulas" in errors[-1]
    tab.ducts.expand.setChecked(False)
    assert "condicoesIniciais" in [tab.ducts.table.model.headerData(c, Qt.Horizontal)
                                   for c in range(tab.ducts.table.model.columnCount())]


def test_ducts_service_line_switch(window, model):
    tab, _m = _ducts(window, model)
    tab.ducts.set_line("service")
    m = tab.ducts.table.model
    assert m.layout.base == "/dutosServico" and m.rowCount() == 3
    assert tab.ducts.lines.value() == "service" and tab.ducts.note.text() == ""


def test_double_click_on_a_duct_in_tramo_opens_ducts_at_its_row(window, model):
    tab = window.open_path(model)
    assert tab.current_view() == "overview"
    tab.overview.xy.open_table("/dutosServico/1")  # what a double click on that duct calls
    QApplication.processEvents()
    assert tab.current_view() == "ducts" and tab.ducts.lines.value() == "service"
    assert tab.ducts.table.view.currentIndex().row() == 1
    tab.show_view("overview")
    tab.overview.xy.open_table("/dutosProducao/2")
    assert tab.current_view() == "ducts" and tab.ducts.lines.value() == "production"
    assert tab.ducts.table.view.currentIndex().row() == 2


def test_schema_problem_in_a_duct_is_bold_red_and_the_model_still_runs(window, model):
    tab, m = _ducts(window, model)
    col = _col(m, "angulo")
    text = tab.docs.doc.text
    start = text.index('"angulo"')
    end = text.index(",", start)
    assert tab.docs.set_document_text(text[:start] + '"angulo": "reto"' + text[end:])
    QApplication.processEvents()
    m = tab.ducts.table.model
    font = m.data(m.index(0, col), Qt.FontRole)
    assert font is not None and font.bold()
    assert m.data(m.index(0, col), Qt.ForegroundRole).name() == theme.tokens().status("error").lower()
    ok, why = tab.runs.can_run()  # nothing about the schema stops a run (here only the missing engine)
    assert ok or why == i18n.tr("bar.run.noEngine")
