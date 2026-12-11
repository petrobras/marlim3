"""Biblioteca page: Temperatura and Velocidade tabs, saved profiles, chart, applying to models.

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
    assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == ["Temperatura", "Velocidade"]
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
