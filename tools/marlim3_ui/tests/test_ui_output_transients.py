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
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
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
