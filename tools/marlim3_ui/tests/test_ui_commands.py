"""Commands (``app/commands.py``) and the actions made from them (``ui/command_actions.py``).

Run: ``uv run pytest tests/test_ui_commands.py``
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from marlim3_ui.app import commands as cmd  # noqa: E402
from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.ui import icons  # noqa: E402

WINDOW = [c for c in cmd.COMMANDS if c.scope == "window"]


@pytest.fixture(autouse=True)
def _app(qapp):  # standard shortcuts come from the platform theme
    return qapp


def test_every_command_has_an_id_a_title_and_an_icon():
    ids = [c.id for c in cmd.COMMANDS]
    assert len(ids) == len(set(ids))
    for c in cmd.COMMANDS:
        assert re.fullmatch(r"[a-z]+\.[A-Za-z]+(\.[A-Za-z-]+)?", c.id), c.id
        if not c.literal:
            for code in i18n.LANGUAGES:
                assert c.title in i18n.catalogue(code), (c.id, code)
            if c.short:
                assert c.short in i18n.catalogue("en"), c.id
        assert icons.is_semantic(c.icon) and (icons.LUCIDE / f"{icons.SEMANTIC[c.icon]}.svg").is_file(), c.id
        assert c.run, c.id


def test_every_window_command_has_a_shortcut_except_the_listed_ones():
    without = {c.id for c in WINDOW if not c.keys}
    assert without == cmd.WITHOUT_SHORTCUT  # adding a shortcut means taking the command off the list
    for c in WINDOW:
        assert bool(c.shortcuts()) == bool(c.keys), c.id  # each declared key resolves on this platform


def test_no_two_commands_share_a_shortcut():
    seen: dict[str, str] = {}
    for c in WINDOW:
        for seq in c.shortcuts():
            key = seq.toString()
            assert key not in seen, f"{key}: {seen.get(key)} and {c.id}"
            seen[key] = c.id


def test_menus_show_every_window_command_and_the_tab_menu_only_tab_commands():
    assert set(cmd.menu_ids()) == {c.id for c in WINDOW}  # every command can be found in a menu
    assert all(cmd.BY_ID[e].scope == "tab" for e in cmd.TAB_MENU if e != cmd.SEPARATOR)
    assert all(cmd.BY_ID[e].scope == "window" for e in cmd.TOOLBAR)


def test_every_command_names_a_method_of_the_window():
    from marlim3_ui.ui.main_window import MainWindow

    missing = [f"{c.id}: {c.run}" for c in cmd.COMMANDS if not callable(getattr(MainWindow, c.run, None))]
    assert not missing


def test_predicates_read_the_state():
    s = cmd.AppState(has_doc=True, has_path=True, dirty=True, tab_count=3, tab_index=1, theme="dark")
    assert cmd.BY_ID["file.save"].when(s) and cmd.BY_ID["tab.closeRight"].when(s)
    assert cmd.BY_ID["view.theme.dark"].checked(s) and not cmd.BY_ID["view.theme.light"].checked(s)
    assert not cmd.BY_ID["tab.closeRight"].when(cmd.AppState(tab_count=2, tab_index=1))


# ---- in a window


@pytest.fixture
def window(qtbot, tmp_path):
    from PySide6.QtCore import QEvent, QSettings, QStandardPaths
    from PySide6.QtWidgets import QApplication

    from marlim3_ui.app.context import AppContext, install
    from marlim3_ui.app.services import Services
    from marlim3_ui.ui.main_window import MainWindow

    QStandardPaths.setTestModeEnabled(True)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(prefs, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(prefs)
    yield w
    ctx.services.jobs.stop_all()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.tasks.shutdown()
    install(AppContext())


def test_actions_carry_icon_shortcut_and_a_tooltip_with_the_shortcut(window):
    from PySide6.QtGui import QKeySequence

    a = window.commands.action("view.bottom")
    assert not a.icon().isNull() and a.shortcut() == QKeySequence("Ctrl+J")
    assert a.toolTip().endswith(f"({QKeySequence('Ctrl+J').toString(QKeySequence.NativeText)})")
    assert a in window.actions()  # the shortcut works without opening a menu
    tool_texts = [x.iconText() for x in window.toolbar.actions() if x.objectName() in cmd.TOOLBAR]
    assert tool_texts == ["Voltar", i18n.tr("toolbar.open"), i18n.tr("toolbar.save"), "Desfazer", "Refazer"]


def test_menus_are_relabelled_in_place_on_a_language_change(window):
    menus = [a.menu() for a in window.menuBar().actions()]
    window.set_language("en")
    try:
        assert [a.menu() for a in window.menuBar().actions()] == menus  # the same menus, new labels
        assert menus[0].title() == i18n.catalogue("en")["menu.file"]
        assert window.commands.action("file.open").text() == i18n.catalogue("en")["menu.open"]
    finally:
        window.set_language("pt-BR")


def test_enabled_state_follows_the_window(window):
    assert not window.commands.action("file.save").isEnabled()  # no document
    assert window.commands.action("app.quit").isEnabled()
    assert window.commands.action(f"view.theme.{window.state().theme}").isChecked()
