"""Turn the commands (``app/commands.py``) into ``QAction``s: menu bar, toolbar, tab menu, shortcuts.

``CommandActions(window)`` makes one action per window command, added to the window so its
shortcut works whether or not a menu shows it. ``update(state)`` sets the enabled and
checked states from an ``AppState``; ``retranslate()`` relabels the actions and the menus in
place (no menu is rebuilt on a language change). Tooltips carry the shortcut.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu, QMenuBar, QToolBar, QWidget

from ..app.commands import BY_ID, COMMANDS, MENUS, SEPARATOR, TAB_MENU, AppState, Command
from ..core.i18n import tr
from .icons import icon


def label(command: Command) -> str:
    return command.title if command.literal else tr(command.title)


def plain(text: str) -> str:
    """A menu label without its mnemonic marker and ellipsis, for buttons and tooltips."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").rstrip(".…").strip()


def tooltip(command: Command, text: str | None = None) -> str:
    text = plain(text if text is not None else label(command))
    keys = command.shortcuts()
    return f"{text} ({keys[0].toString(QKeySequence.SequenceFormat.NativeText)})" if keys else text


class CommandActions(QObject):
    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self.actions: dict[str, QAction] = {}
        self._menus: list[tuple[QMenu, str]] = []
        groups: dict[str, QActionGroup] = {}
        for c in COMMANDS:
            if c.scope != "window":
                continue
            a = QAction(window)
            a.setObjectName(c.id)
            a.setIcon(icon(c.icon))
            a.setCheckable(c.checkable)
            a.setIconVisibleInMenu(not c.checkable)  # a menu shows a checkable item's state, not its icon
            a.setShortcuts(c.shortcuts())
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.triggered.connect(lambda checked=False, cmd=c: self.run(cmd, checked))
            if c.group is not None:
                groups.setdefault(c.group, QActionGroup(self)).addAction(a)
            window.addAction(a)
            self.actions[c.id] = a
        self.retranslate()

    def action(self, command_id: str) -> QAction:
        return self.actions[command_id]

    def run(self, command: Command, checked: bool = False, *target_args) -> None:
        args = (*target_args, *command.args)
        if command.checkable and command.group is None:
            args = (*args, checked)
        getattr(self.window, command.run)(*args)

    # ---- generated containers

    def build_menu_bar(self, bar: QMenuBar) -> dict[str, QMenu]:
        """Fill ``bar`` from ``MENUS``; returns the dynamic submenus (``RECENT``, ``DEMOS``)."""
        dynamic: dict[str, QMenu] = {}
        for title, ico, entries in MENUS:
            menu = QMenu(bar)
            bar.addMenu(menu)
            self._fill(menu, title, ico, entries, dynamic)
        self.retranslate()
        return dynamic

    def _fill(self, menu: QMenu, title: str, ico: str | None, entries, dynamic: dict[str, QMenu]) -> None:
        self._menus.append((menu, title))
        if ico:
            menu.setIcon(icon(ico))
        if isinstance(entries, str):  # filled by the window when it opens
            dynamic[entries] = menu
            return
        menu.setToolTipsVisible(True)
        for entry in entries:
            if entry == SEPARATOR:
                menu.addSeparator()
            elif isinstance(entry, tuple):
                sub = QMenu(menu)
                menu.addMenu(sub)
                self._fill(sub, *entry, dynamic)
            else:
                menu.addAction(self.actions[entry])

    def fill_toolbar(self, toolbar: QToolBar, ids) -> None:
        for command_id in ids:
            toolbar.addAction(self.actions[command_id])

    def build_tab_menu(self, parent: QWidget, state: AppState, tab) -> QMenu:
        """The tab's context menu: fresh actions bound to ``tab``, enabled from its ``state``."""
        menu = QMenu(parent)
        for entry in TAB_MENU:
            if entry == SEPARATOR:
                menu.addSeparator()
                continue
            c = BY_ID[entry]
            a = menu.addAction(icon(c.icon), label(c))
            a.setObjectName(c.id)
            a.setEnabled(c.when(state) if c.when else True)
            a.triggered.connect(lambda _c=False, cmd=c: self.run(cmd, False, tab))
        return menu

    # ---- state and language

    def update(self, state: AppState) -> None:
        for command_id, a in self.actions.items():
            c = BY_ID[command_id]
            a.setEnabled(c.when(state) if c.when else True)
            if c.checked is not None and a.isChecked() != c.checked(state):
                a.setChecked(c.checked(state))  # toggled, not triggered: nothing runs

    def retranslate(self) -> None:
        for command_id, a in self.actions.items():
            c = BY_ID[command_id]
            text = label(c)
            a.setText(text)
            a.setIconText(plain(tr(c.short)) if c.short else plain(text))
            a.setToolTip(tooltip(c))
        for menu, title in self._menus:
            menu.setTitle(tr(title))
