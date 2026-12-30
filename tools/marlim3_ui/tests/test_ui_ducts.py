"""Dutos: the ducts table beside the XY, its length column and its nested columns (pytest-qt, offscreen)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QEvent, QItemSelectionModel, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.core import i18n, library  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.charts import MultiAxisPlot  # noqa: E402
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


def test_ducts_line_start_and_service_line_on(window, model):
    """The row over the table: the start of the line shown (with modoXY) and, on the service line, linhaGas."""
    from marlim3_ui.core import unit_system as us
    from marlim3_ui.ui.live import broadcast_units
    tab, m = _ducts(window, model)
    start = tab.ducts.start
    x, y = start.fields["xProdInicio"], start.fields["yProdInicio"]
    assert x.isVisibleTo(start) and y.isVisibleTo(start) and not start.fields["xServInicio"].isVisibleTo(start)
    assert x.isEnabled() and not start.hint.isVisibleTo(start)  # modoXY is on: the start is read
    assert not start.service_box.isVisibleTo(start)  # the production line is always on
    assert tab.ducts.left.isAncestorOf(start) and tab.ducts.left.isAncestorOf(tab.ducts.table)  # over the table only
    assert not tab.ducts.slot.isAncestorOf(start) and tab.ducts.split.widget(0) is tab.ducts.left
    assert x.text() == "" and x.placeholderText() == "0"  # not in the model: its default, greyed
    assert start.labels["xProdInicio"].text() == "x (m)" and "xProdInicio" in x.toolTip()
    x.setText("-150")
    x.setModified(True)
    x.commit()
    assert tab.docs.value["configuracaoInicial"]["xProdInicio"] == -150
    QApplication.processEvents()
    m = tab.ducts.table.model
    assert m.data(m.index(0, _col(m, i18n.tr("ducts.length")))) == "250"  # (-150, 0) → (0, 200)
    tab.ducts.set_line("service")
    serv = start.fields["xServInicio"]
    assert serv.isVisibleTo(start) and not x.isVisibleTo(start)
    assert start.service_box.isVisibleTo(start) and start.service.isChecked()
    start.service.click()  # off: one undo step, and the note says what that means
    assert tab.docs.value["configuracaoInicial"]["linhaGas"] is False
    assert not start.service.isChecked() and tab.ducts.note.text() == i18n.tr("ducts.serviceOff")
    tab.docs.undo()
    assert tab.docs.value["configuracaoInicial"]["linhaGas"] is True and start.service.isChecked()
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        broadcast_units()
        assert start.labels["xServInicio"].text() == "x (ft)"
        serv.setText("100")
        serv.setModified(True)
        serv.commit()
        assert tab.docs.value["configuracaoInicial"]["xServInicio"] == pytest.approx(30.48)
    finally:
        us.set_current(us.UnitSystem())
        broadcast_units()
    assert serv.text() == "30.48" and start.labels["xServInicio"].text() == "x (m)"
    assert tab.docs.set_values([("/configuracaoInicial/modoXY", False)])  # angles: the start is not read
    assert not serv.isEnabled() and start.hint.isVisibleTo(start) and start.hint.text() == i18n.tr("ducts.start.xyOnly")
    assert start.service.isEnabled()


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


def test_a_model_with_a_thousand_ducts_opens_and_draws_its_ambient_chart(window, tmp_path, qtbot):
    """Seven points per duct: more points than the chart draws as they are."""
    src = json.loads(DEMO.read_text(encoding="utf-8"))
    ducts = src["dutosProducao"]
    src["dutosProducao"] = [dict(ducts[i % len(ducts)], id=i) for i in range(1000)]
    model = tmp_path / "longo.mr3"
    model.write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
    window.open_path(str(model))
    tab = window.current_tab()
    qtbot.wait(50)
    plots = [p for p in tab.findChildren(MultiAxisPlot) if any(len(c.xData) > 5000 for c in p.named_curves(False))]
    assert plots


def _select(table, cells):
    selection = table.view.selectionModel()
    table.view.scrollTo(table.model.index(*cells[-1]))
    table.view.setCurrentIndex(table.model.index(*cells[-1]))
    selection.clearSelection()
    for r, c in cells:
        selection.select(table.model.index(r, c), QItemSelectionModel.SelectionFlag.Select)


def _submenus(table):
    menu = table.build_context_menu(table.view.visualRect(table.view.currentIndex()).center())
    return menu, {a.menu().title(): a.menu() for a in menu.actions() if a.menu() is not None}


def test_ducts_take_the_values_of_a_table_of_the_library(window, model, prefs, tmp_path):
    services().prefs.set(pref.LIBRARY_FOLDER, str(tmp_path / "biblioteca"))
    tab, m = _ducts(window, model)
    table = tab.ducts.table
    tab.ducts.expand.setChecked(True)
    m = table.model
    temp = _col(m, "tempExterna")
    title = i18n.tr("ducts.library.temperature", key="tempExterna")
    _select(table, [(1, temp), (2, temp)])
    menu, subs = _submenus(table)
    assert list(subs) == [title] and not subs[title].actions()[0].isEnabled()  # none saved
    library.save_profile(tmp_path / "biblioteca", library.Profile("temperature", "Mar", [0, -1000], [33, 33]))
    menu, subs = _submenus(table)
    before = json.loads(json.dumps(tab.docs.value["dutosProducao"]))
    subs[title].actions()[0].trigger()
    ducts = tab.docs.value["dutosProducao"]
    for r in (1, 2):
        assert set(ducts[r]["condicoesIniciais"]["tempExterna"]) == {33}
    assert ducts[0] == before[0] and ducts[3] == before[3]  # not selected
    tab.docs.undo()  # one step
    assert tab.docs.value["dutosProducao"] == before
    _select(table, [(1, _col(m, "rotulo"))])
    assert not _submenus(table)[1]  # not a column of temperatures or speeds
    tab.ducts.expand.setChecked(False)
    _select(table, [(1, _col(table.model, "condicoesIniciais"))])
    assert len(_submenus(table)[1]) == 3  # the whole object: every one of them


def test_one_value_copied_goes_into_every_cell_selected(window, model, monkeypatch):
    tab, m = _ducts(window, model)
    table = tab.ducts.table
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes))
    before = json.loads(json.dumps(tab.docs.value["dutosProducao"]))
    y, length = _col(m, "yCoor"), _col(m, i18n.tr("ducts.length"))
    _select(table, [(r, c) for r in (1, 2, 3) for c in (y, length)])  # the length is computed: it takes nothing
    QApplication.clipboard().setText("350")
    table.paste()
    ducts = tab.docs.value["dutosProducao"]
    assert [d["yCoor"] for d in ducts[1:]] == [350] * 3 and ducts[0] == before[0] and "350" in asked[0]
    tab.docs.undo()  # one step
    assert tab.docs.value["dutosProducao"] == before
    x = _col(m, "xCoor")
    _select(table, [(r, c) for r in (0, 1, 2, 3) for c in (x, y)])
    QApplication.clipboard().setText("1\t2\n3\t4\n")  # two rows on four: twice
    table.paste()
    assert [(d["xCoor"], d["yCoor"]) for d in tab.docs.value["dutosProducao"]] == [(1, 2), (3, 4)] * 2
    _select(table, [(1, y), (2, y), (3, y)])
    QApplication.clipboard().setText("7\n8\n")  # does not fit three: once, from the first cell selected on
    table.paste()
    assert [d["yCoor"] for d in tab.docs.value["dutosProducao"]] == [2, 7, 8, 4]
