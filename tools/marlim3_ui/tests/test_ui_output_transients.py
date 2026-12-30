"""Modelos › Saída and Transientes, and the XY trend marks.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_output_transients.py``
"""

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

from PySide6.QtCore import QItemSelectionModel, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.ui import theme, unit_prefs  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.overview.xy_view import TrendMark  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO_DIR = REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
DEMO = "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3"


@pytest.fixture
def tab(tmp_path, qtbot):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"out-{tmp_path.name}")
    theme.apply(app, theme.LIGHT)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(p)
    w.resize(1600, 1000)
    w.show()
    folder = tmp_path / "case"
    shutil.copytree(DEMO_DIR, folder)
    t = w.open_path(folder / DEMO)
    yield t
    w.hide()
    services().jobs.stop_all()
    for win in list(windows()):
        for x in win.documents.all_tabs():
            x.docs.doc = None
    ctx.workspace.clear()
    for win in QApplication.topLevelWidgets():
        if isinstance(win, MainWindow):
            win.deleteLater()


def _saved(t) -> dict:
    t.docs.flush()
    return json.loads(t.docs.doc.text)


def _settle():
    for _ in range(10):
        QApplication.processEvents()


def _shot(t, name):
    shot = os.environ.get("OUTPUT_SHOT")
    if shot:
        t.window().grab().save(shot.replace(".png", f"-{name}.png"))


def test_output_profiles(tab, monkeypatch):
    tab.show_view("output")
    _settle()
    assert tab.view_buttons["output"].text() in ("Saída", "Output")
    prof = tab.output.profiles
    _shot(tab, "output")
    prof.plan.set_plan([(0, 10000), (40000, 5000)])
    prof.preview_times()
    prof.plan.set_plan([(0, 0.0001)])
    prof.preview_times()
    assert "500 010 001" in prof.preview.text() and not prof.generate_btn.isEnabled() and not prof.generate()
    prof.plan.set_plan([(0, 10000), (40000, 5000)])
    prof.preview_times()
    assert prof.times() == [0, 10000, 20000, 30000, 40000, 45000, 50000, 50001]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert prof.generate()
    saved = _saved(tab)
    assert saved["perfilProducao"]["tempo"] == saved["perfilServico"]["tempo"] == prof.times()
    keys = [prof.serv_vars.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(prof.serv_vars.list.count())]
    assert "pressao" in keys and "tempo" not in keys and "ativo" not in keys
    prof.serv_vars._all(True)
    assert all(_saved(tab)["perfilServico"].get(k) is True for k in keys)
    prof.serv_vars._all(False)
    assert not any(_saved(tab)["perfilServico"].get(k) is True for k in keys)


def test_output_trends(tab, monkeypatch):
    tab.show_view("output")
    _settle()
    trends = tab.output.trends
    assert trends.table.rowCount() == 3
    trends.table.selectRow(0)
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a, **k: (4, True))
    assert trends.spread()
    assert len(_saved(tab)["tendP"]) == 7
    trends.table.clearSelection()
    trends.table.selectRow(5)
    sel = trends.table.selectionModel()
    sel.select(trends.table.model().index(6, 0), QItemSelectionModel.SelectionFlag.Select
               | QItemSelectionModel.SelectionFlag.Rows)
    trends.vars.toggled.emit(["holdup"], True)
    saved = _saved(tab)["tendP"]
    assert saved[5].get("holdup") is True and saved[6].get("holdup") is True
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert trends.remove()
    assert len(_saved(tab)["tendP"]) == 5
    trends.line.buttons["service"].click()
    assert trends.table.rowCount() == 2


def test_one_value_is_pasted_in_several_trend_points(tab, monkeypatch):
    tab.show_view("output")
    _settle()
    table = tab.output.trends.table
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    before = _saved(tab)["tendP"]
    table.selectAll()
    table.setCurrentCell(2, 3, QItemSelectionModel.SelectionFlag.NoUpdate)
    QApplication.clipboard().setText("2,5")
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert [p["dt"] for p in _saved(tab)["tendP"]] == [2.5] * 3
    tab.docs.undo()  # one step
    assert _saved(tab)["tendP"] == before
    told = []
    services().problem.connect(lambda _about, text: told.append(text))
    table.setCurrentCell(0, 4)  # the count of variables
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert len(told) == 1 and _saved(tab)["tendP"] == before
    plan = tab.output.profiles.plan
    plan.set_plan([(0, 100), (500, 100), (900, 100)])
    for row in range(3):
        plan.item(row, 1).setSelected(True)
    plan.setCurrentCell(2, 1, QItemSelectionModel.SelectionFlag.NoUpdate)
    QApplication.clipboard().setText("60")
    QTest.keyClick(plan, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert plan.plan() == [(0, 60), (500, 60), (900, 60)]


def test_output_and_sections_say_their_units_and_follow_the_ones_chosen(tab):
    def heads(table):
        return [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]

    tab.show_view("output")
    _settle()
    plan, trends = tab.output.profiles.plan, tab.output.trends
    unit = [h.rpartition(" (")[2].rstrip(")") for h in heads(plan)]
    assert unit == ["s", "s"] and heads(trends.table)[2].endswith(" (m)") and heads(trends.table)[3] == "dt (s)"
    plan.set_plan([(0, 700), (7000, 5000)])
    times = tab.output.profiles.times()
    errors = []
    tab.docs.error.connect(errors.append)
    try:
        unit_prefs.choose(None, us.UnitSystem(us.FIELD, {"time": "h"}))
        _settle()
        assert heads(plan)[1].endswith(" (h)") and heads(trends.table)[2].endswith(" (ft)")
        assert plan.item(0, 1).text() == "0.194444444444" and plan.plan() == [(0, 700), (7000, 5000)]  # exact
        assert tab.output.profiles.times() == times and tab.output.profiles.preview.text().endswith(" h")
        assert tab.output.profiles.final_label.text().endswith("13.889 h")
        plan.item(1, 1).setText("2")  # hours
        plan.item(2, 0).setText("600 min")
        plan.item(2, 1).setText("1 psi")  # of another quantity: said, and the row does not count
        assert plan.plan() == [(0, 700), (7000, 7200)] and plan.rowCount() == 4 and "psi" in errors[0]
        cell = trends.table.item(1, 2)
        assert cell.text() == "3280.83989501"
        cell.setText("6000")
        trends.table.item(1, 3).setText("0.01")
        saved = _saved(tab)["tendP"][1]
        assert saved["comprimentoMedido"] == 1828.8 and saved["dt"] == 36
        trends.line.buttons["service"].click()  # tendS has no units in the engine's schema
        trends.table.item(0, 2).setText("30 m")
        assert _saved(tab)["tendS"][0]["comprimentoMedido"] == 30
        assert trends.length_label.text().endswith(" ft")
        tab.show_view("sections")
        _settle()
        sections = tab.sections
        assert [h.rpartition(" (")[2] for h in heads(sections.table)[3:9]] == [
            "in)", "in)", "in)", heads(sections.table)[6], "Btu/(h.ft².°F))", "Btu/(h.ft.°F))"]
        assert sections.table.item(0, 3).text() == "4.95" and sections.drawing.legend[0].endswith("0.275 in")
        sections.table.selectRow(2)
        unit_prefs.choose(None, us.UnitSystem())
        _settle()
        assert sections.table.item(0, 3).text() == "0.12573" and sections.table.currentRow() == 2
        assert heads(sections.table)[3] == "ID (m)" and sections.drawing.legend[0].endswith(" mm")
        tab.show_view("table")
        tab.docs.select("/dutosProducao/0/condicoesIniciais/pressao")  # one list of numbers
        assert tab.table.model.headerData(0, Qt.Orientation.Horizontal).endswith(" (kgf/cm2)")
        tab.docs.select("/secaoTransversal/0/diametroInterno")
        assert tab.table.model.headerData(0, Qt.Orientation.Horizontal).endswith(" (m)")
    finally:
        us.set_current(us.UnitSystem())


def test_transients_and_xy_trend_marks(tab):
    tab.show_view("transients")
    _settle()
    view = tab.transients
    assert view.series and view.tree.topLevelItemCount() >= 3
    units = {s.unit for s in view.series}
    assert len(view.plots) == len(units)
    _shot(tab, "transients")
    first = view.tree.topLevelItem(0)
    first.setCheckState(0, Qt.CheckState.Unchecked)
    assert all(s.owner != first.data(0, Qt.ItemDataRole.UserRole) or s.pointer in view.hidden for s in view.series)
    tab.show_view("overview")
    _settle()
    full = tab.xy
    assert not [i for i in full.xy.icons if isinstance(i, TrendMark)]
    full.trends_btn.click()
    _settle()
    marks = [i for i in full.xy.icons if isinstance(i, TrendMark)]
    assert len(marks) == 5 and {m.accessory.key for m in marks} == {"tendP", "tendS"}
    _shot(tab, "xy")
