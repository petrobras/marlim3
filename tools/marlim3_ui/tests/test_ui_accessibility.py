"""Accessibility audit: named icon-only buttons, F6 between regions, Esc, focus rings.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_accessibility.py``
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication  # noqa: E402

from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.shell import regions  # noqa: E402
from marlim3_ui.tests.test_ui_shell import DEMO, prefs, window  # noqa: E402,F401 - fixtures

PAGES = ("models", "simulation", "results", "generator", "tools")


def _unnamed_icon_buttons(root) -> list[str]:
    """Visible buttons that show only an icon and lack an accessible name or a tooltip."""
    bad = []
    for b in root.findChildren(QAbstractButton):
        if not b.isVisible() or b.text().strip() or b.icon().isNull():
            continue
        if not b.accessibleName().strip() or not b.toolTip().strip():
            bad.append(f"{type(b.parentWidget()).__name__}>{b.objectName() or type(b).__name__}"
                       f" icon={b.property('icon')!r}")
    return bad


def test_every_icon_only_button_has_an_accessible_name_and_a_tooltip(window, qtbot):  # noqa: F811 - pytest fixture
    window.open_path(DEMO)
    bad = set()
    for page in PAGES:
        window.show_page(page)
        qtbot.wait(20)
        bad.update(_unnamed_icon_buttons(window))
    tab = window.current_tab()
    window.show_page("models")
    for key in tab.view_bar.buttons:  # every view of a model: Tramo, Resumo, Seções, Texto, Tabela…
        tab.view_bar.buttons[key].click()
        qtbot.wait(20)
        bad.update(_unnamed_icon_buttons(window))
    assert not bad, "icon-only buttons without a name:\n" + "\n".join(sorted(bad))


def test_f6_moves_the_focus_through_the_regions_and_shift_f6_back(window, qtbot):  # noqa: F811 - pytest fixture
    window.open_path(DEMO)
    window.show_page("models")
    found = regions.regions(window)
    assert window.activity in found and window.command_bar in found and window.statusBar() in found
    regions.focus_target(found[0], found).setFocus()
    seen = []
    for _ in range(len(found) - 1):
        window.focus_region(1)
        seen.append(regions.current(found, QApplication.focusWidget()))
    assert seen == list(range(1, len(found))), f"F6 reached regions {seen} of {len(found)}"
    tree = window.current_tab().tree
    assert any(regions.focus_target(r, found) is not None and tree.isAncestorOf(regions.focus_target(r, found))
               for r in found)  # the explorer's tree itself, not its panel buttons
    window.focus_region(1)  # past the last: back to the first
    assert regions.current(found, QApplication.focusWidget()) == 0
    window.focus_region(-1)
    assert regions.current(found, QApplication.focusWidget()) == len(found) - 1


def test_f6_and_shift_f6_are_the_region_shortcuts(window):  # noqa: F811 - pytest fixture
    assert window.commands.action("view.nextRegion").shortcut().toString() == "F6"
    assert window.commands.action("view.previousRegion").shortcut().toString() == "Shift+F6"


def test_escape_closes_the_command_palette(window, qtbot):  # noqa: F811 - pytest fixture
    window.show_palette(">")
    palette = window.command_palette
    qtbot.waitUntil(palette.isVisible, timeout=2000)
    qtbot.keyClick(palette.focusWidget() or palette, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not palette.isVisible(), timeout=2000)


def test_every_focusable_control_class_has_a_focus_ring_in_the_stylesheet(window):  # noqa: F811 - pytest fixture
    sheet = QApplication.instance().styleSheet()
    for selector in ("QPushButton:focus", "QToolButton:focus", "QLineEdit:focus", "QComboBox:focus",
                     "QAbstractSpinBox:focus", "QTreeView:focus", "QTableView:focus", "QListView:focus",
                     "QPlainTextEdit:focus"):
        assert selector in sheet, selector
    assert theme.tokens().accent in sheet


def test_view_high_contrast_switch_applies_and_remembers_the_choice(window, prefs):  # noqa: F811 - pytest fixture
    from marlim3_ui.app import preferences as pref
    from marlim3_ui.ui.design import tokens as design

    action = window.commands.action("view.highContrast")
    assert action.isCheckable() and not action.isChecked()
    try:
        action.trigger()
        assert theme.tokens().high_contrast and theme.tokens() is design.DARK_HC_TOKENS
        assert window.prefs.get(pref.HIGH_CONTRAST) is True
    finally:
        window.set_high_contrast(False)
    assert not theme.tokens().high_contrast


def test_a_drawer_takes_the_focus_and_closes_on_escape(qtbot, prefs):  # noqa: F811 - pytest fixture
    from PySide6.QtWidgets import QLineEdit, QPushButton, QVBoxLayout, QWidget

    from marlim3_ui.ui.overview.responsive import Drawer

    host = QWidget()
    qtbot.addWidget(host)
    host.resize(800, 500)
    opener = QPushButton("Opções", host)
    QVBoxLayout(host).addWidget(opener)
    host.show()
    host.activateWindow()
    opener.setFocus()
    drawer = Drawer(host)
    field = QLineEdit()
    drawer.set_panel(field)
    drawer.closeRequested.connect(drawer.close_)
    drawer.open()
    qtbot.waitUntil(field.hasFocus, timeout=2000)
    qtbot.keyClick(field, Qt.Key.Key_Escape)
    assert drawer.isHidden()
    qtbot.waitUntil(opener.hasFocus, timeout=2000)  # back where it was
