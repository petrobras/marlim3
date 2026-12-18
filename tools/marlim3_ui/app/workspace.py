"""Workspace: what is open across the application (windows, recently closed tabs, open documents).

It also keeps the rules that span windows: the recent and pinned files (stored in the
preferences passed in, so a test's preferences stay its own), the session's paths and the
tab that already shows a file (``find_tab``).

One per application (``AppContext.workspace``). The windows themselves are widgets; this
module only keeps the registry and the rules that span windows, so it holds them without
importing ``QtWidgets``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ..core.jobs import path_key
from . import preferences as pref

MAX_CLOSED = 20


class Workspace(QObject):
    windowsChanged = Signal()
    closedChanged = Signal()
    recentChanged = Signal()  # recent or pinned files changed (start pages refresh)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.windows: list[Any] = []  # MainWindow, in the order they opened
        self.closed: list[str] = []  # paths of recently closed tabs, most recent last (Reabrir aba fechada)
        self.controllers: list[Any] = []  # every open DocumentController (each tab's document)
        self.quitting = False  # Sair closes every window; the session is saved once, before
        self.forgotten: set[str] = set()  # tabs erased from the history (Dados salvos): not saved back
        self.layout_reset = False  # Restaurar layout: windows do not save their position when they close

    # ---- windows

    def add_window(self, window: Any) -> None:
        if window not in self.windows:
            self.windows.append(window)
            self.windowsChanged.emit()

    def remove_window(self, window: Any) -> None:
        if window in self.windows:
            self.windows.remove(window)
            self.windowsChanged.emit()

    # ---- recently closed tabs

    def remember_closed(self, path: str) -> None:
        if path in self.closed:
            self.closed.remove(path)
        self.closed.append(path)
        del self.closed[:-MAX_CLOSED]
        self.closedChanged.emit()

    def pop_closed(self) -> str | None:
        if not self.closed:
            return None
        path = self.closed.pop()
        self.closedChanged.emit()
        return path

    def clear(self) -> None:
        """Forget every window, closed tab and controller (tests)."""
        self.windows.clear()
        self.closed.clear()
        self.controllers.clear()
        self.forgotten.clear()
        self.quitting = False
        self.layout_reset = False

    # ---- recent and pinned files, the session

    @staticmethod
    def recent(prefs: pref.Preferences) -> list[str]:
        return list(prefs.get(pref.RECENT_FILES))

    def remember(self, prefs: pref.Preferences, path: Path | str) -> None:
        path = str(path)
        prefs.set(pref.RECENT_FILES, ([path] + [p for p in self.recent(prefs) if p != path])[:pref.MAX_RECENT])
        self.recentChanged.emit()

    def forget(self, prefs: pref.Preferences, path: str) -> None:
        prefs.set(pref.RECENT_FILES, [p for p in self.recent(prefs) if p != path])
        prefs.set(pref.PINNED_FILES, [p for p in prefs.get(pref.PINNED_FILES) if p != path])
        self.recentChanged.emit()

    def toggle_pin(self, prefs: pref.Preferences, path: str) -> None:
        pins = list(prefs.get(pref.PINNED_FILES))
        prefs.set(pref.PINNED_FILES, [p for p in pins if p != path] if path in pins else pins + [path])
        self.recentChanged.emit()

    def session_paths(self, windows: list[Any] | None = None) -> list[str]:
        """The files open in ``windows`` (default: every window), to reopen next time: every tab, the ones of
        the restored session not opened yet too."""
        return [str(t.path) for w in (self.windows if windows is None else windows)
                for t in w.documents.entries() if t.path is not None and str(t.path) not in self.forgotten]

    def find_tab(self, path: Path | str) -> tuple[Any, Any] | None:
        """The window and tab that already show ``path``, in any window (a tab of the restored session not
        opened yet opens its model now)."""
        key = path_key(Path(path))
        for w in self.windows:
            for t in w.documents.entries():
                if t.path is not None and path_key(Path(t.path)) == key:
                    tab = w.opened(t)
                    return (w, tab) if tab is not None else None
        return None

    # ---- documents

    def add_controller(self, controller: QObject) -> None:
        self.controllers.append(controller)
        controller.destroyed.connect(lambda *_: self.controllers.remove(controller)
                                     if controller in self.controllers else None)
