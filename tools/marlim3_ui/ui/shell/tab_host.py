"""The window's tabs: adding, closing, moving them to another window, and their panels.

``TabHost`` is a mixin of ``MainWindow`` (it uses the window's ``documents``, ``docs``,
``bottom``, ``commands`` and update methods); it keeps the tab rules out of the window module.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMainWindow, QMenu

from ...app import preferences as pref
from ..document_tab import DocumentTab
from ..run_controller import RunController
from .host import Window


class TabHost(Window):
    def current_tab(self) -> DocumentTab | None:
        return self.documents.current()

    @property
    def runs(self) -> RunController:
        tab = self.current_tab()
        return tab.runs if tab else self._idle_runs

    def _current_changed(self, _index: int) -> None:
        if self._last_tab is not None and self._last_tab in self._connections:
            self._last_tab.docs.flush()  # drafts of the tab being left
        tab = self.current_tab()
        self._last_tab = tab
        self.docs.set_controller(tab.docs if tab else None)
        self.models.setCurrentIndex(1 if tab else 0)
        self._update_all()

    def add_tab(self, tab: DocumentTab, focus: bool = True) -> None:
        conns = [
            (tab.titleChanged, lambda t=tab: self._tab_title_changed(t)),
            (tab.remember, self._remember),
            (tab.runs.statusChanged, self._tab_state_changed),
            (tab.runs.jobsChanged, self._tab_state_changed),
            (tab.docs.changed, self._tab_state_changed),
            (tab.panelToggled, self._panel_toggled),
            (tab.viewChanged, self._update_status_bar),
            (tab.text.edit.cursorPositionChanged, self.status_items.refresh_cursor),
        ]
        for sig, slot in conns:
            sig.connect(slot)
        self._connections[tab] = conns
        tab.runs.set_engine(self.engine_id)
        index = self.documents.addTab(tab, "")
        self.documents.refresh_title(tab)
        if focus:
            self.documents.setCurrentIndex(index)
            self.show_page("models")
        self._update_actions()

    def _take(self, tab: DocumentTab) -> None:
        """Remove ``tab`` from this window without destroying it."""
        for sig, slot in self._connections.pop(tab, []):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if self._last_tab is tab:
            self._last_tab = None
        index = self.documents.indexOf(tab)
        if index >= 0:
            self.documents.removeTab(index)
        self._current_changed(self.documents.currentIndex())

    def _tab_title_changed(self, tab: DocumentTab) -> None:
        self.documents.refresh_title(tab)
        if tab is self.current_tab():
            self._update_title()
        self._update_actions()

    def _tab_state_changed(self, *_a) -> None:
        self._update_toolbar()
        self._update_actions()
        self._update_status_bar()

    def set_panel_visible(self, name: str, visible: bool) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.set_panel_visible(name, visible)

    def _panel_toggled(self, name: str, visible: bool) -> None:
        """A panel shown or hidden in one tab follows in the window's other tabs."""
        for t in self.documents.all_tabs():
            t.set_panel_visible(name, visible)
        self._update_actions()

    def set_bottom_visible(self, visible: bool) -> None:
        if not visible:
            self.docs.flush()
        self.bottom.setVisible(visible)
        self.prefs.set(pref.BOTTOM_VISIBLE, bool(visible))
        self._update_actions()

    def toggle_problems(self) -> None:
        showing = self.bottom.isVisible() and self.bottom.tabs.currentWidget() is self.bottom.problems
        if showing:
            self.set_bottom_visible(False)
        else:
            self.set_bottom_visible(True)
            self.bottom.show_problems()

    def focus_tab(self, tab: DocumentTab) -> None:
        self.documents.setCurrentWidget(tab)
        self.show_page("models")
        self.raise_()
        self.activateWindow()

    def close_tab(self, tab: DocumentTab | None, ask: bool = True) -> bool:
        if tab is None:
            return False
        if ask and not tab.maybe_close():
            return False
        if tab.path is not None:
            self.workspace.remember_closed(str(tab.path))
        self._take(tab)
        tab.shutdown()
        tab.setParent(None)
        tab.deleteLater()
        self._update_actions()
        return True

    def close_current_tab(self) -> None:
        self.close_tab(self.current_tab())

    def close_others(self, keep: DocumentTab) -> None:
        for t in [t for t in self.documents.all_tabs() if t is not keep]:
            if not self.close_tab(t):
                return

    def close_right(self, of: DocumentTab) -> None:
        index = self.documents.indexOf(of)
        for t in self.documents.all_tabs()[index + 1:]:
            if not self.close_tab(t):
                return

    def reopen_closed(self) -> None:
        while (path := self.workspace.pop_closed()) is not None:
            if Path(path).is_file():
                self.open_path(path)
                break
        self._update_actions()

    def _detach_index(self, index: int, pos: QPoint) -> None:
        tab = self.documents.tab(index)
        if tab is not None and self.documents.count() > 1:
            self.detach_tab(tab, pos)

    def detach_tab(self, tab: DocumentTab | None, pos: QPoint | None = None) -> QMainWindow | None:
        """Move ``tab`` to a new window. The document, its undo history and drafts move with it."""
        if tab is None:
            return None
        tab.docs.flush()
        self._take(tab)
        w = type(self)(self.prefs)
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.set_engine(self.engine_id)
        w.resize(self.size())
        if pos is not None:
            w.move(pos - QPoint(120, 30))
        else:
            w.move(self.pos() + QPoint(40, 40))
        w.add_tab(tab)
        w.show()
        return w

    def _tab_menu(self, index: int, pos: QPoint) -> None:
        menu = self.build_tab_menu(index)
        if menu is not None:
            menu.exec(pos)

    def build_tab_menu(self, index: int) -> QMenu | None:
        tab = self.documents.tab(index)
        if tab is None:
            return None
        return self.commands.build_tab_menu(self, self.state(tab), tab)

    def cycle_tab(self, step: int) -> None:
        n = self.documents.count()
        if n:
            self.documents.setCurrentIndex((self.documents.currentIndex() + step) % n)

    def move_current_tab(self) -> None:
        self.detach_tab(self.current_tab())
