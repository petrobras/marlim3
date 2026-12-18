"""Preferências › Dados salvos: erasing the history, the layout, the finished runs, or everything; switching
models stays fast (values and schema checks are kept per parse; hidden pages wait to be shown).
Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_saved_data.py``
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

from PySide6.QtCore import QSettings, QStandardPaths  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app import saved_data  # noqa: E402
from marlim3_ui.app.context import AppContext, context, install  # noqa: E402
from marlim3_ui.core.jobs import Job  # noqa: E402
from marlim3_ui.ui import controller as controller_mod  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.saved_data_card import SavedDataCard  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402
from marlim3_ui.ui.settings_page import SettingsPage  # noqa: E402
from marlim3_ui.ui.widgets import WhenShown  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "2zones-2GLVs-2-Check-PA" / "2zonas-2VGLs-2-Check-AP.mr3"


@pytest.fixture
def prefs(tmp_path, qapp):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"saved-{tmp_path.name}")
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, MainWindow):
            w.deleteLater()


@pytest.fixture
def window(prefs):
    w = MainWindow(prefs)
    w.resize(1400, 900)
    w.show()
    yield w
    w.hide()


@pytest.fixture
def model(tmp_path):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    return folder / DEMO.name


def test_clear_history_forgets_the_session_and_recent_lists(window, model):
    p = services().prefs
    window.open_path(model)
    p.set(pref.RESULTS_RECENT, ["/tmp/x"])
    p.set(pref.PINNED_FILES, [str(model)])
    window.save_session()
    assert p.get(pref.SESSION_FILES) and p.get(pref.RECENT_FILES)
    card = SavedDataCard()
    assert card.erase("history", confirm=False)
    assert not p.get(pref.SESSION_FILES) and not p.get(pref.RECENT_FILES) and not p.get(pref.RESULTS_RECENT)
    assert p.get(pref.PINNED_FILES) == [str(model)]  # pinned files stay
    window.save_session()  # the tab still open is not written back
    assert not p.get(pref.SESSION_FILES)
    other = model.with_name("outro.mr3")
    shutil.copy(model, other)
    window.open_path(other)  # a file opened afterwards is remembered again
    window.save_session()
    assert p.get(pref.SESSION_FILES) == [str(other.resolve())] or p.get(pref.SESSION_FILES) == [str(other)]


def test_reset_layout_and_reset_all(window):
    p = services().prefs
    p.set(pref.PANE_SIZES.of("tramo"), [1, 2])
    p.set(pref.THEME, "dark")
    card = SavedDataCard()
    assert card.erase("layout", confirm=False)
    assert p.get(pref.PANE_SIZES.of("tramo")) is None and p.get(pref.THEME) == "dark"
    assert context().workspace.layout_reset
    window.close()  # the window does not save its position back
    assert not p.contains(pref.WINDOW_GEOMETRY)
    p.set(pref.RESTORE_SESSION, False)
    assert card.erase("all", confirm=False)
    assert p.get(pref.THEME) == "system" and p.get(pref.RESTORE_SESSION)
    assert p.settings.allKeys() == ["meta/migratedFrom"]  # an older version's settings are not copied back
    assert card.restore.isChecked()


def test_clear_runs_erases_finished_runs_only(prefs, tmp_path):
    jobs = services().jobs
    for i, state in enumerate(("completed", "failed", "running")):
        job = Job(id=f"j{i}", input=str(tmp_path / "m.mr3"), output=str(tmp_path / f"o{i}"),
                  engine={"id": "x"}, state=state)
        jobs.jobs[job.id] = job
        jobs._persist(job)
    (tmp_path / "o0").mkdir()
    (tmp_path / "o0" / "TENDP-1.dat").write_text("x")
    card = SavedDataCard()
    assert card.erase("runs", confirm=False)
    assert set(jobs.jobs) == {"j2"}
    assert not (tmp_path / "storage" / "jobs" / "j0").exists()
    assert (tmp_path / "o0" / "TENDP-1.dat").is_file()  # results are never touched
    assert "2" in card.status.text()


def test_preferences_list_the_saved_data_section(window):
    page = SettingsPage(window.docs, window)
    page.show_section("data")
    assert page.current_section() == "data"
    assert isinstance(page.saved_data, SavedDataCard)
    assert saved_data.preferences_location(services().prefs) in page.saved_data.where.text()


def test_value_and_schema_check_are_kept_per_parse(window, model, monkeypatch):
    window.open_path(model)
    ctl = window.current_tab().docs
    assert ctl.value is ctl.value  # built once per parse
    calls = []
    real = ctl.schema.validate
    monkeypatch.setattr(ctl.schema, "validate", lambda v: calls.append(1) or real(v))
    first = controller_mod.schema_issues(ctl)  # already checked when the tab opened (Problemas)
    assert controller_mod.schema_issues(window.docs) is first and not calls  # the active one shares it
    value = json.loads(ctl.doc.text)
    value["configuracaoInicial"]["descricao"] = "outra"
    ctl.set_document_text(json.dumps(value, indent=2))
    controller_mod.schema_issues(ctl)
    assert len(calls) == 1  # a new parse is checked again, once


def test_hidden_pages_wait_until_shown(window, model):
    window.open_path(model)
    window.show_page("models")
    gates = [c for c in window.generator.ap.children() if isinstance(c, WhenShown)]
    assert gates
    window.current_tab().docs.changed.emit()
    assert any(g.pending for g in gates)  # AP / VFP is hidden: nothing recomputed yet
    window.show_page("generator")
    window.generator.show_tab("ap")
    QApplication.processEvents()
    assert not any(g.pending for g in gates)  # done once, when shown
