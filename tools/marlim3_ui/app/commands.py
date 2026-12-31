"""Commands: every user action, declared once, with an id, a title, an icon and a shortcut.

The menu bar, the toolbar, the tab menu and the window shortcuts are generated from this
module (``ui/command_actions.py`` turns each command into one ``QAction``), so a command
looks and behaves the same wherever it appears: same label, icon, shortcut and enabled state.

* ``id``: ``"<area>.<action>"``, stable (tests, future key-binding settings).
* ``title``: a translation key; ``short`` an optional shorter one for the toolbar.
* ``icon``: a semantic icon name (``ui/icons.py``).
* ``keys``: shortcuts, standard keys first (``QKeySequence.StandardKey``) so each platform
  gets its own; an empty tuple when the action has none (listed in ``WITHOUT_SHORTCUT``).
* ``run`` / ``args``: the method called on the target (the window), with ``args``; a
  ``checkable`` command also passes its new checked state, unless it is one choice of a
  ``group`` (theme, language). ``scope="tab"`` commands act on
  the tab whose menu was opened, which is passed first.
* ``when`` / ``checked``: predicates on an ``AppState`` snapshot.

This module holds no widget code: it imports only ``QtGui`` for the key sequences.
"""

from __future__ import annotations

from typing import Any

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtGui import QGuiApplication, QKeySequence

Std = QKeySequence.StandardKey


@dataclass(frozen=True)
class AppState:
    """What the enabled and checked states of the commands depend on."""

    has_tab: bool = False
    has_doc: bool = False
    has_path: bool = False
    is_branch: bool = False  # the document is a branch model that can be read: it takes equipment
    dirty: bool = False  # the tab has unsaved changes
    any_dirty: bool = False  # some tab of the window has, or an AP or VFP file
    side_file: bool = False  # the page shown edits an AP or VFP file: ``dirty``, ``can_undo``… are that file's
    can_undo: bool = False
    can_redo: bool = False
    can_sort: bool = False
    can_run: bool = False
    running: bool = False
    has_results: bool = False
    has_closed: bool = False  # Reabrir aba fechada
    can_go_back: bool = False  # Voltar
    tab_count: int = 0
    tab_index: int = -1
    explorer: bool = False
    inspector: bool = False
    bottom: bool = False
    theme: str = "system"
    language: str = "pt-BR"
    restore_session: bool = True
    check_updates: bool = False
    high_contrast: bool = False
    full_screen: bool = False

    @property
    def several_tabs(self) -> bool:
        return self.tab_count > 1

    @property
    def tabs_to_the_right(self) -> bool:
        return 0 <= self.tab_index < self.tab_count - 1


Predicate = Callable[[AppState], bool]


@dataclass(frozen=True)
class Command:
    id: str
    title: str
    icon: str
    keys: tuple[Any, ...] = ()
    run: str = ""
    args: tuple[Any, ...] = ()
    when: Predicate | None = None
    checked: Predicate | None = None
    checkable: bool = False
    short: str | None = None
    scope: str = "window"  # "window" or "tab"
    group: str | None = None  # one choice among several (theme, language): checked, but no state passed
    literal: bool = field(default=False)  # ``title`` is shown as is (a language's own name)

    def shortcuts(self) -> list[QKeySequence]:
        """The key sequences for this platform: standard keys expanded, empty ones dropped, no repeats.
        Standard keys need the application (Qt reads them from the platform theme); without one
        only the explicit sequences are returned."""
        platform = QGuiApplication.instance() is not None
        out: list[QKeySequence] = []
        for key in self.keys:
            if isinstance(key, Std):
                seqs = QKeySequence.keyBindings(key) if platform else []
            else:
                seqs = [QKeySequence(key)]
            for seq in seqs:
                if not seq.isEmpty() and seq not in out:
                    out.append(seq)
        return out


def _state_is(attr: str, value: str) -> Predicate:
    """``when``/``checked`` test: the app state's ``attr`` equals ``value``."""
    return lambda s: getattr(s, attr) == value


def _has_file(s: AppState) -> bool:
    return s.has_doc or s.side_file


def _has_doc(s: AppState) -> bool:
    return s.has_doc


def _has_path(s: AppState) -> bool:
    return s.has_doc and s.has_path


LANGUAGE_NAMES = (("pt-BR", "Português (Brasil)"), ("en", "English"))
PAGE_COMMANDS = (("models", "home", "nav.models"), ("simulation", "simulation", "app.tab.simulation"),
                 ("results", "results", "app.tab.results"), ("generator", "generator", "app.tab.generator"),
                 ("library", "library", "app.tab.library"), ("tools", "tools", "app.tab.tools"))

COMMANDS: tuple[Command, ...] = (
    # ---- file
    Command("file.new", "menu.newModel", "new-model", (Std.New,), "new_model"),
    Command("file.open", "menu.open", "open-folder", (Std.Open,), "open_dialog", short="toolbar.open"),
    Command("file.reopenClosed", "menu.reopenClosed", "reopen", ("Ctrl+Shift+T",), "reopen_closed",
            when=lambda s: s.has_closed),
    Command("window.new", "menu.newWindow", "new-window", ("Ctrl+Shift+N",), "new_window"),
    Command("file.save", "menu.save", "save", (Std.Save,), "save", when=lambda s: _has_file(s) and s.dirty,
            short="toolbar.save"),
    Command("file.saveAs", "menu.saveAs", "save-as", (Std.SaveAs, "Ctrl+Shift+S"), "save_as", when=_has_file),
    Command("file.saveAll", "menu.saveAll", "save-all", ("Ctrl+Alt+S",), "save_all", when=lambda s: s.any_dirty),
    Command("file.reload", "menu.reload", "reload", ("Ctrl+Shift+R",), "reload_current", when=_has_doc),
    Command("tab.closeCurrent", "menu.closeTab", "close", (Std.Close, "Ctrl+W"), "close_current_tab",
            when=_has_doc),
    Command("tab.moveCurrent", "tab.moveToWindow", "move-window", ("Ctrl+Shift+M",), "move_current_tab",
            when=_has_doc),
    Command("app.preferences", "prefs.menu", "preferences", (Std.Preferences, "Ctrl+,"), "open_preferences"),
    Command("app.quit", "menu.quit", "quit", (Std.Quit, "Ctrl+Q"), "quit_all"),
    # ---- edit
    Command("edit.undo", "menu.undo", "undo", (Std.Undo,), "undo", when=lambda s: s.can_undo),
    Command("edit.redo", "menu.redo", "redo", (Std.Redo,), "redo", when=lambda s: s.can_redo),
    Command("edit.sort", "edit.sort", "sort", ("Ctrl+Alt+O",), "sort_by_schema", when=lambda s: s.can_sort),
    # ---- view
    Command("go.back", "menu.back", "back", ("Alt+Left",), "go_back", when=lambda s: s.can_go_back),
    Command("go.anything", "palette.goTo", "search", ("Ctrl+K",), "show_palette", ("",)),
    Command("view.palette", "palette.commands", "command", ("Ctrl+Shift+P",), "show_palette", (">",)),
    *(Command(f"view.theme.{mode}", f"menu.theme.{mode}", f"theme-{mode}", (), "set_theme", (mode,),
              checked=_state_is("theme", mode), checkable=True, group="theme")
      for mode in ("system", "dark", "light")),
    Command("view.highContrast", "menu.highContrast", "contrast", (), "set_high_contrast",
            checked=lambda s: s.high_contrast, checkable=True),
    *(Command(f"view.language.{code}", name, "language", (), "set_language", (code,),
              checked=_state_is("language", code), checkable=True, literal=True, group="language")
      for code, name in LANGUAGE_NAMES),
    Command("view.explorer", "tree.title", "explorer", ("Ctrl+B",), "set_panel_visible", ("explorer",),
            when=lambda s: s.has_tab, checked=lambda s: s.explorer, checkable=True),
    Command("view.inspector", "inspector.title", "inspector", ("Ctrl+Alt+B",), "set_panel_visible",
            ("inspector",), when=lambda s: s.has_tab, checked=lambda s: s.inspector, checkable=True),
    Command("view.bottom", "bottom.title", "bottom-panel", ("Ctrl+J",), "set_bottom_visible",
            checked=lambda s: s.bottom, checkable=True),
    Command("view.restoreSession", "menu.restoreSession", "restore-session", (), "set_restore_enabled",
            checked=lambda s: s.restore_session, checkable=True),
    Command("view.fullScreen", "menu.fullScreen", "full-screen", (Std.FullScreen, "F11"), "toggle_full_screen"),
    Command("view.nextRegion", "menu.nextRegion", "next", ("F6",), "focus_region", (1,)),
    Command("view.previousRegion", "menu.previousRegion", "previous", ("Shift+F6",), "focus_region", (-1,)),
    *(Command(f"page.{name}", key, ico, (f"Ctrl+{i}",), "show_page", (name,))
      for i, (name, ico, key) in enumerate(PAGE_COMMANDS, start=1)),
    Command("tab.next", "tab.next", "next", ("Ctrl+Tab", "Ctrl+PgDown"), "cycle_tab", (1,),
            when=lambda s: s.several_tabs),
    Command("tab.previous", "tab.previous", "previous", ("Ctrl+Shift+Tab", "Ctrl+PgUp"), "cycle_tab", (-1,),
            when=lambda s: s.several_tabs),
    # ---- model
    Command("model.addEquipment", "menu.addEquipment", "add-equipment", ("Ctrl+Shift+A",), "add_equipment",
            when=lambda s: s.is_branch),
    Command("model.continue", "menu.continueRun", "continue-run", (), "continue_run",
            when=lambda s: s.is_branch and s.has_path),
    Command("model.compare", "menu.compareModels", "compare-models", (), "compare_models"),
    Command("model.check", "menu.check", "check-model", ("F7",), "check_current", when=_has_doc),
    Command("model.run", "bar.run", "run", ("F5",), "run_current", when=lambda s: s.can_run),
    Command("model.stop", "bar.stop", "stop", ("Shift+F5",), "stop_current", when=lambda s: s.running),
    Command("model.addToBatch", "menu.addToBatch", "add-to-batch", ("Ctrl+Shift+B",), "add_current_to_batch",
            when=_has_path),
    Command("model.tplppl", "bar.tplppl", "tplppl", (), "export_tplppl_current", when=_has_doc),
    Command("model.openResults", "menu.openResults", "results", ("Ctrl+Shift+E",), "open_current_results",
            when=lambda s: s.has_results),
    Command("model.openExternal", "doc.openExternal", "external", (), "open_current_external", when=_has_path),
    Command("model.reveal", "doc.reveal", "folder", (), "reveal_current", when=_has_path),
    # ---- simulation
    Command("simulation.engine", "menu.engine", "engine", (), "configure_engine"),
    Command("simulation.stopAll", "menu.stopAll", "stop-all", ("Ctrl+Shift+F5",), "stop_all"),
    # ---- help
    Command("help.openLogs", "menu.openLogs", "logs", (), "open_logs"),
    Command("help.copyDiagnostics", "menu.copyDiagnostics", "diagnostics", (), "copy_diagnostics"),
    Command("help.checkUpdates", "menu.checkUpdates", "updates", (), "set_update_check",
            checked=lambda s: s.check_updates, checkable=True),
    Command("help.about", "menu.about", "about", (), "about"),
    # ---- the tab menu: these act on the tab whose menu was opened
    Command("tab.save", "menu.save", "save", (), "save_tab", when=lambda s: s.dirty, scope="tab"),
    Command("tab.run", "bar.run", "run", (), "run_tab", when=lambda s: s.can_run, scope="tab"),
    Command("tab.addToBatch", "menu.addToBatch", "add-to-batch", (), "add_tab_to_batch",
            when=lambda s: s.has_path, scope="tab"),
    Command("tab.copyPath", "doc.copyPath", "copy", (), "copy_tab_path", when=lambda s: s.has_path, scope="tab"),
    Command("tab.reveal", "doc.reveal", "reveal", (), "reveal_tab", when=lambda s: s.has_path, scope="tab"),
    Command("tab.openExternal", "doc.openExternal", "external", (), "open_tab_external",
            when=lambda s: s.has_path, scope="tab"),
    Command("tab.moveToWindow", "tab.moveToWindow", "move-window", (), "detach_tab",
            when=lambda s: s.several_tabs, scope="tab"),
    Command("tab.close", "tab.close", "close", (), "close_tab", scope="tab"),
    Command("tab.closeOthers", "tab.closeOthers", "close-others", (), "close_others",
            when=lambda s: s.several_tabs, scope="tab"),
    Command("tab.closeRight", "tab.closeRight", "close-right", (), "close_right",
            when=lambda s: s.tabs_to_the_right, scope="tab"),
)

BY_ID: dict[str, Command] = {c.id: c for c in COMMANDS}

SEPARATOR = "-"
RECENT, DEMOS = "@recent", "@demos"  # submenus the window fills when they open

#: The menu bar: (title key, icon or None, entries); an entry is a command id, ``SEPARATOR``,
#: a dynamic submenu (``RECENT``, ``DEMOS``) or a nested (title key, icon, entries).
MENUS: tuple[Any, ...] = (
    ("menu.file", None, (
        "file.new", "file.open", ("menu.recent", "reopen", RECENT), ("menu.demos", "demos", DEMOS), "file.reopenClosed",
        "window.new", SEPARATOR,
        "file.save", "file.saveAs", "file.saveAll", "file.reload", SEPARATOR,
        "tab.closeCurrent", "tab.moveCurrent", SEPARATOR,
        "app.preferences", SEPARATOR,
        "app.quit")),
    ("menu.edit", None, ("edit.undo", "edit.redo", SEPARATOR, "edit.sort")),
    ("menu.view", None, (
        "go.back", "go.anything", "view.palette", SEPARATOR,
        ("menu.theme", "theme-system", ("view.theme.system", "view.theme.dark", "view.theme.light", SEPARATOR,
                                        "view.highContrast")),
        ("menu.language", "language", ("view.language.pt-BR", "view.language.en")), SEPARATOR,
        "view.explorer", "view.inspector", "view.bottom", SEPARATOR,
        "page.models", "page.simulation", "page.results", "page.generator", "page.library", "page.tools",
        "tab.next", "tab.previous", SEPARATOR,
        "view.restoreSession", "view.fullScreen", SEPARATOR, "view.nextRegion", "view.previousRegion")),
    ("menu.model", None, (
        "model.addEquipment", SEPARATOR,
        "model.check", "model.run", "model.stop", "model.continue", "model.compare",
        "model.addToBatch", "model.tplppl", "model.openResults", SEPARATOR,
        "model.openExternal", "model.reveal")),
    ("menu.simulation", None, ("page.simulation", "simulation.engine", SEPARATOR, "simulation.stopAll")),
    ("menu.help", None, ("help.openLogs", "help.copyDiagnostics", SEPARATOR, "help.checkUpdates", "help.about")),
)

TOOLBAR: tuple[Any, ...] = ("go.back", "file.open", "file.save", "edit.undo", "edit.redo")

TAB_MENU: tuple[Any, ...] = (
    "tab.save", SEPARATOR, "tab.run", "tab.addToBatch", SEPARATOR,
    "tab.copyPath", "tab.reveal", "tab.openExternal", SEPARATOR,
    "tab.moveToWindow", SEPARATOR,
    "tab.close", "tab.closeOthers", "tab.closeRight",
)

#: Window commands with no shortcut, on purpose: choices made from a list (theme, language),
#: settings, and rare actions whose menu is the natural place. The tests keep this list exact,
#: so giving one a shortcut means taking it off here. Tab-menu commands (``scope="tab"``) act
#: on the tab that was right-clicked and have none; their window twins carry the shortcuts.
WITHOUT_SHORTCUT: frozenset[str] = frozenset({
    "model.continue", "model.compare",
    "view.theme.system", "view.theme.dark", "view.theme.light", "view.highContrast", "view.language.pt-BR", "view.language.en",
    "view.restoreSession", "model.tplppl", "model.openExternal", "model.reveal", "simulation.engine",
    "help.openLogs", "help.copyDiagnostics", "help.checkUpdates", "help.about",
})


def menu_ids(entries: tuple[Any, ...] = MENUS) -> list[str]:
    """Every command id the menu bar shows, in order."""
    out: list[str] = []
    for entry in entries:
        if isinstance(entry, tuple):
            out += menu_ids(entry[2]) if isinstance(entry[2], tuple) else []
        elif entry not in (SEPARATOR, RECENT, DEMOS):
            out.append(entry)
    return out
