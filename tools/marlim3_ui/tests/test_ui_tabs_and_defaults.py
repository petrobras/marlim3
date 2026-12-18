"""Case tabs on the other pages close like Modelos tabs; Editing shows defaults in italic; a file with
null keys opens cleaned; the Interface preferences warn about the delay.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_tabs_and_defaults.py``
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

from PySide6.QtCore import QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabBar  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"


@pytest.fixture
def window(tmp_path, qtbot):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"tabs-{tmp_path.name}")
    theme.apply(app, theme.LIGHT)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(p)
    w.resize(1400, 900)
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


def _copy(tmp_path, name="a.mr3") -> Path:
    target = tmp_path / name
    shutil.copy(DEMO, target)
    return target


def test_case_tabs_close_like_model_tabs(window, tmp_path):
    a, b = window.open_path(_copy(tmp_path, "a.mr3")), window.open_path(_copy(tmp_path, "b.mr3"))
    window.show_page("results")
    strip = window.case_strip
    assert strip.isVisible() and strip.count() == 2
    close = strip.tabButton(0, QTabBar.ButtonPosition.RightSide)
    assert close is not None and close.toolTip()
    close.click()
    assert window.documents.count() == 1 and window.documents.tab(0) is b and strip.count() == 1
    assert a not in window.documents.all_tabs()
    assert not strip.isMovable()


def test_editing_shows_defaults_in_italic(window, tmp_path):
    tab = window.open_path(_copy(tmp_path))
    tab.show_view("table")
    tab.docs.select("/configuracaoInicial")
    model = tab.table.model
    rows = {model.data(model.index(r, 0), Qt.ItemDataRole.EditRole): r for r in range(model.rowCount())}
    help_ = tab.docs.help_for("/configuracaoInicial/linhaGas")
    assert help_ is not None and help_.default is False
    tab.docs.set_values([("/configuracaoInicial/linhaGas", False)])
    tab.docs.select("/configuracaoInicial")
    rows = {model.data(model.index(r, 0), Qt.ItemDataRole.EditRole): r for r in range(model.rowCount())}
    idx = model.index(rows["linhaGas"], 1)
    font = model.data(idx, Qt.ItemDataRole.FontRole)
    assert font is not None and font.italic()
    assert tr("table.isDefault") in model.data(idx, Qt.ItemDataRole.ToolTipRole)
    tab.docs.set_values([("/configuracaoInicial/linhaGas", True)])
    tab.docs.select("/configuracaoInicial")
    idx = model.index(rows["linhaGas"], 1)
    assert model.data(idx, Qt.ItemDataRole.FontRole) is None


def test_null_keys_are_removed_on_opening(window, tmp_path):
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8").replace('"sistema"', '"CondicaoContPocInjec": null,\n  "sistema"', 1)
    path.write_text(text, encoding="utf-8")
    notices = []
    tab = window.open_path(path)
    tab.docs.notice.connect(notices.append)
    assert "CondicaoContPocInjec" not in tab.docs.doc.text and tab.is_dirty_now()
    assert "CondicaoContPocInjec" not in json.loads(tab.docs.doc.text)
    tab.docs.undo()
    assert "CondicaoContPocInjec" in tab.docs.doc.text  # Ctrl+Z gives it back


def test_interface_preferences_warn_about_the_delay(window):
    page = window.preferences.page
    assert page.interface_note.text() and "\u26a0" not in page.interface_note.text()
