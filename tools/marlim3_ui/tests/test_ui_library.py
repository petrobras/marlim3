"""Biblioteca page: Temperatura, Velocidade and Hidrato tabs, saved profiles, chart, applying to models.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_library.py``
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

from PySide6.QtCore import QSettings, QStandardPaths  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import library as lib  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "simplifiedProduction.mr3"


@pytest.fixture
def window(tmp_path, qtbot):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"lib-{tmp_path.name}")
    theme.apply(app, theme.LIGHT)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(p)
    w.prefs.set(pref.LIBRARY_FOLDER, str(tmp_path / "biblioteca"))
    w.library.refresh_library()
    w.resize(1600, 1000)
    w.show()
    yield w
    w.hide()
    services().jobs.stop_all()
    for win in list(windows()):
        for t in win.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for win in QApplication.topLevelWidgets():
        if isinstance(win, MainWindow):
            win.deleteLater()


@pytest.fixture
def case(tmp_path):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    return folder / DEMO.name


def _fill(tab, ys, vs):
    tab.editor.table.set_points(ys, vs)
    QApplication.processEvents()


def test_library_page_saves_profiles_in_the_library_folder(window, tmp_path, monkeypatch):
    window.show_page("library")
    page = window.library
    assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == ["Temperatura", "Velocidade", "Hidrato"]
    temp = page.profiles["temperature"]
    assert temp.initial_btn is not None and page.profiles["velocity"].initial_btn is None
    temp.editor.name.setText("Mar")
    _fill(temp, [0, -1000], [25, 4])
    path = temp.editor.save()
    assert path == tmp_path / "biblioteca" / "temperatura" / "Mar.json"
    assert temp.editor.saved.count() == 1
    temp.editor.new()
    assert temp.editor.table.points() == ([], [])
    temp.editor._open(temp.editor.saved.item(0))
    assert temp.editor.table.points() == ([0.0, -1000.0], [25.0, 4.0])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    temp.editor.delete()
    assert temp.editor.saved.count() == 0 and not path.exists()


def test_apply_to_the_current_model_and_as_initial_condition(window, case, monkeypatch):
    tab = window.open_path(case)
    window.show_page("library")
    temp = window.library.profiles["temperature"]
    assert temp.current_reference() == lib.MODEL  # the demo uses XY
    temp.reference.setCurrentIndex(temp.reference.findData(lib.SURFACE))
    _fill(temp, [0, -500, -1000], [25, 10, 4])
    assert "7" in temp.status.text() and temp.apply_btn.isEnabled()
    shot = os.environ.get("LIBRARY_SHOT")
    if shot:
        window.grab().save(shot)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert temp.apply_current("tempExterna")
    tab.docs.flush()
    saved = json.loads(tab.docs.doc.text)
    assert saved["servicePipe"][0]["initialConditions"]["ambientTemp"] == [25, 10, 4]
    temp.initial_btn.click()
    saved = json.loads(tab.docs.doc.text)
    assert saved["servicePipe"][0]["initialConditions"]["temp"] == [25, 10, 4]
    tab.docs.undo()
    assert "temp" not in json.loads(tab.docs.doc.text)["servicePipe"][0]["initialConditions"]


def test_a_profile_goes_only_to_the_part_chosen(window, case, tmp_path, monkeypatch):
    other = tmp_path / "other.mr3"
    shutil.copy(case, other)
    tab = window.open_path(case)
    window.show_page("library")
    temp = window.library.profiles["temperature"]
    _fill(temp, [0, -1000], [33, 33])
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(other)], ""))
    before = json.loads(tab.docs.doc.text)
    temp.portion.setCurrentIndex(temp.portion.findData(lib.SUBSEA))
    temp.redraw()
    assert temp.portion.currentText() in temp.status.text()
    assert temp.apply_current("tempExterna") and temp.portion.currentText() in asked[-1]
    after = json.loads(tab.docs.doc.text)
    assert after["productionPipe"][0] == before["productionPipe"][0]  # in the well
    assert after["servicePipe"][0]["initialConditions"]["ambientTemp"][0] == 33
    temp.portion.setCurrentIndex(temp.portion.findData(lib.WELL))
    assert [r.error for r in temp.apply_many()] == [None] and temp.portion.currentText() in asked[-1]
    written = json.loads(other.read_text(encoding="utf-8"))
    assert written["productionPipe"][0]["initialConditions"]["ambientTemp"][0] == 33
    assert written["servicePipe"][0] == before["servicePipe"][0]


def test_apply_speed_to_several_models(window, case, tmp_path, monkeypatch):
    other = tmp_path / "other.mr3"
    shutil.copy(case, other)
    tab = window.open_path(case)  # open: edited, not saved; the other one is written
    vel = window.library.profiles["velocity"]
    _fill(vel, [0, -1000], [0.8, 0.2])
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(case), str(other)], ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    results = vel.apply_many()
    assert [r.error for r in results] == [None, None] and all(r.writes for r in results)
    assert tab.is_dirty_now()
    assert json.loads(case.read_text(encoding="utf-8")) == json.loads(DEMO.read_text(encoding="utf-8"))
    written = json.loads(other.read_text(encoding="utf-8"))
    assert "ambientVel" in written["productionPipe"][3]["initialConditions"]


def test_hydrate_curves_are_kept_in_the_library_and_drawn_pressure_against_temperature(window, tmp_path):
    window.show_page("library")
    page = window.library
    tab = page.profiles["hydrate"]
    page.tabs.setCurrentWidget(tab)
    header = tab.editor.table.horizontalHeaderItem
    assert (header(0).text(), header(1).text()) == ("Temperatura (°C)", "Pressão (kgf/cm2)")
    tab.editor.name.setText("Envoltória A")
    _fill(tab, [20, 5, 15], [200, 20, 100])  # as typed; drawn sorted by temperature
    curves = tab.plot.named_curves()
    assert len(curves) == 1 and curves[0].opts["pen"].style() != 1  # dashed, as over the pT profiles
    xs, ys = curves[0].getData()
    assert list(xs) == [5, 15, 20] and list(ys) == [20, 100, 200]
    assert "3" in tab.status.text()
    path = tab.editor.save()
    assert path == tmp_path / "biblioteca" / "hidrato" / "Envoltória A.json"
    curve = lib.load_profile(path)
    assert curve.kind == "hydrate" and curve.points() == [(5, 20), (15, 100), (20, 200)]
    assert lib.profile_files(tmp_path / "biblioteca", "hydrate") == [path]
    assert "hydrate" not in lib.APPLIED and not hasattr(tab, "apply_btn")  # nothing is written into models


def test_the_profile_table_shows_and_takes_the_units_chosen(qtbot):
    from marlim3_ui.core import unit_system as us
    from marlim3_ui.ui.library_page import ProfileTable
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        table = ProfileTable(("C", "kgf/cm2"))
        qtbot.addWidget(table)
        table.set_points([0.0, 100.0], [1.0, 10.0])
        assert table.item(1, 0).text() == "212" and table.item(0, 0).text() == "32"
        table.item(2, 0).setText("20 °C")  # a unit typed wins
        table.item(2, 1).setText("142.23343")
        ys, ps = table.points()
        assert ys[2] == pytest.approx(20) and ps[2] == pytest.approx(10, rel=1e-6)
        assert ps[:2] == [pytest.approx(1), pytest.approx(10)]
    finally:
        us.set_current(us.UnitSystem())
