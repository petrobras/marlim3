"""Widget-level tests of the Visão Geral tab (pytest-qt, offscreen).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_qt.py``
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QEvent, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

from marlim3_ui.core import settings as settings_mod  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402
from marlim3_ui.ui.overview.tree_view import POINTER_ROLE  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"ui-{tmp_path.name}")
    theme.apply(app, theme.DARK)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    # Isolated shared services (settings, job history, batch) per test.
    ctx = install(AppContext())  # fresh windows, closed tabs and tasks per test
    ctx.set_services(Services(prefs, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(prefs)
    qtbot.addWidget(w)
    w.resize(1500, 900)
    w.show()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    yield w
    for win in list(windows()):  # skip the unsaved-changes prompt on close
        for t in win.documents.all_tabs():
            t.docs.doc = None
    services().jobs.stop_all()
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():  # closed windows are not deleted by Qt: free them
        if isinstance(w, MainWindow):
            w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.tasks.shutdown()
    install(AppContext())  # nothing of this test reaches the next


def open_overview(window, path):
    """Open a model and show Visão Geral (documents open in Edição by default)."""
    window.open_path(path)
    window.current_tab().show_view("overview")


@pytest.fixture
def model(tmp_path):
    dst = tmp_path / "case" / DEMO.name
    dst.parent.mkdir()
    shutil.copy(DEMO, dst)
    return dst


def test_open_shows_tree_table_and_xy(window, model):  # A01
    open_overview(window, model)
    ov = window.current_tab().overview
    assert window.models.currentIndex() == 1
    assert window.current_tab().tree.proxy.rowCount() > 5
    assert window.current_tab().table.model.layout.mode == "object"
    assert ov.xy._curves and ov.xy.icons
    assert any(i.accessory.key == "fonteGasLift" for i in ov.xy.icons)
    assert not window.documents.is_marked_unsaved(0)


def test_icon_click_reveals_node_even_after_collapse_all(window, model, qtbot):  # A09, A10
    open_overview(window, model)
    ov = window.current_tab().overview
    icon = next(i for i in ov.xy.icons if i.accessory.pointer == "/fonteGasLift/0")
    for _ in range(2):
        icon._on_click(icon.accessory.pointer)
        cur = window.current_tab().tree.view.currentIndex()
        assert cur.data(POINTER_ROLE) == "/fonteGasLift/0"
        assert window.current_tab().tree.view.isExpanded(cur.parent())
        assert window.current_tab().table.model.layout.base == "/fonteGasLift/0"
        window.current_tab().tree.collapse_all()


def test_single_gas_lift_symbol(window, model):  # A17
    open_overview(window, model)
    gl = [i for i in window.current_tab().overview.xy.icons if i.accessory.key == "fonteGasLift"]
    assert len(gl) == len({i.accessory.pointer for i in gl})


def test_edit_and_save_without_leaving_cell(window, model, qtbot):  # A03
    window.open_path(model)  # opens on Tabela
    window.docs.select("/dutosProducao/0")
    table = window.current_tab().table
    keys = [table.model.data(table.model.index(r, 0), Qt.ItemDataRole.EditRole) for r in range(table.model.rowCount())]
    row = keys.index("angulo")
    idx = table.model.index(row, 1)
    table.view.setCurrentIndex(idx)
    table.view.edit(idx)
    editor = table.delegate.editor
    assert isinstance(editor, QLineEdit)
    editor.setText("1,25")  # decimal comma accepted for a scalar number
    assert window.save()  # editor still open: the draft must be applied first
    on_disk = json.loads(model.read_text(encoding="utf-8"))
    assert on_disk["dutosProducao"][0]["angulo"] == 1.25
    assert not window.docs.doc.dirty


def test_collapse_keeps_edit_and_expand_control(window, model):  # A11
    open_overview(window, model)
    tab = window.current_tab()
    tab.set_panel_visible("inspector", False)
    assert not tab.panel_visible("inspector")
    assert tab.panels_btn.isVisible()  # the ▥ menu brings it back, as does the pane's own header
    tab.view_bar.fill_panels()
    act = next(a for a in tab.panels_menu.actions() if a.text() == tab.inspector.raw_title)
    assert act.isCheckable() and not act.isChecked()
    act.trigger()
    assert tab.panel_visible("inspector")
    tab.set_panel_visible("explorer", False)
    window.docs.select("/fonteGasLift/0")  # reveal reopens the Árvore
    assert tab.panel_visible("explorer")


def test_up_one_level(window, model):  # A13
    open_overview(window, model)
    table = window.current_tab().table
    assert not table.up_btn.isEnabled()
    window.docs.select("/fonteGasLift/0")
    assert table.up_btn.isEnabled()
    table.go_up()
    assert window.docs.selection == "/fonteGasLift"
    table.go_up()
    assert window.docs.selection == ""
    assert not table.up_btn.isEnabled()


def test_table_breadcrumb_shows_the_path_and_goes_to_a_level(window, model):
    open_overview(window, model)
    table = window.current_tab().table
    window.docs.select("/fonteGasLift/0")
    assert table.crumb.parts() == ["/", "fonteGasLift", "0"] and not table.path_label.isVisibleTo(table)
    table.crumb.activated.emit(1)
    assert window.docs.selection == "/fonteGasLift"
    table.crumb.activated.emit(0)
    assert window.docs.selection == "" and table.crumb.parts() == ["/"]


def test_list_shown_without_brackets(window, tmp_path):  # A06
    f = tmp_path / "m.mr3"
    f.write_text('{"sistema": "MULTIFASICO", "a": [100], "b": [20, 30]}')
    open_overview(window, f)
    m = window.current_tab().table.model
    shown = {m.data(m.index(r, 0)): m.data(m.index(r, 1)) for r in range(m.rowCount())}
    assert shown["a"] == "100" and shown["b"] == "20,30"
    window.docs.edit_text("/a", "7")
    assert window.docs.doc.value["a"] == [7]


def test_invalid_json_suspends_views(window, tmp_path):  # A05
    f = tmp_path / "bad.mr3"
    f.write_text('{"a": 1, "a": 2}')
    open_overview(window, f)
    assert window.current_tab().tree.proxy.rowCount() == 0
    assert not window.current_tab().overview.xy._curves
    assert window.current_tab().banner.isVisible()


def test_status_chip_uses_icon_and_text(window, model, qtbot):
    open_overview(window, model)
    chip = window.command_bar.status_chip
    qtbot.waitUntil(lambda: window.runs.state != "pending", timeout=5000)
    assert chip.text() == "Simulação pendente" and chip.icon_name() == "absent"
    assert chip.property("role") == "neutral" and not chip.spinner.icon().isNull()


def test_run_button_needs_engine_and_runs_default(window, model, qtbot, tmp_path, monkeypatch):  # A22
    if sys.platform.startswith("win"):
        pytest.skip("POSIX fake engine")
    from marlim3_ui.tests.test_ui_core import FAKE_ENGINE

    open_overview(window, model)
    bar = window.command_bar  # the Tramo bar's run controls moved to the command bar
    assert not bar.run_btn.isEnabled()
    exe = tmp_path / "eng" / "Marlim3"
    exe.parent.mkdir()
    exe.write_text(FAKE_ENGINE.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    window.runs.save_settings(settings_mod.Settings(engines=[
        settings_mod.Engine("other", "Other", "/nonexistent", default=False),
        settings_mod.Engine("fake", "Fake", str(exe), default=True),
    ]))
    assert bar.run_btn.isEnabled() and bar.run_btn.text() == "Rodar"  # no engine name
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes))
    bar.run_btn.click()
    qtbot.waitUntil(lambda: window.runs.state == "completed", timeout=20000)
    job = window.runs.current_job()
    assert job.engine["id"] == "fake"
    assert "Simulação concluída" in bar.status_chip.text()
