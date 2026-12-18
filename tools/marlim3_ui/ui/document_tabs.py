"""Tab strip of open models: movable, closable, detachable, with a context menu and the view switcher.

A tab of the restored session holds only its file's name (``PendingTab``) until it is first shown or used:
then the window opens the model in its place (``DocumentTabWidget.pendingShown``)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QTabBar, QTabWidget, QToolButton, QWidget
from shiboken6 import isValid

from ..core.i18n import tr
from . import icons
from .document_tab import DocumentTab

DETACH_DISTANCE = 40  # px the pointer must leave the tab bar vertically to tear a tab off


class DocumentTabBar(QTabBar):
    closeRequested = Signal(int)
    detachRequested = Signal(int, QPoint)  # index, global position
    menuRequested = Signal(int, QPoint)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMovable(True)
        self.setTabsClosable(True)
        self.setDocumentMode(True)
        self.setExpanding(False)
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.setUsesScrollButtons(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.tabCloseRequested.connect(self.closeRequested)
        self._press_index = -1

    def tabInserted(self, index: int) -> None:  # noqa: N802 - Qt API
        super().tabInserted(index)
        btn = QToolButton(objectName="tabClose")
        btn.setIcon(icons.icon("close", "text_subtle", active="text"))
        btn.setIconSize(QSize(14, 14))
        btn.setToolTip(tr("tab.close"))
        btn.setAccessibleName(tr("tab.close"))
        btn.setAutoRaise(True)
        btn.setCursor(Qt.CursorShape.ArrowCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(lambda _c=False, b=btn: self._close_from(b))
        self.setTabButton(index, QTabBar.ButtonPosition.RightSide, btn)

    def _close_from(self, btn: QToolButton) -> None:
        for i in range(self.count()):
            if self.tabButton(i, QTabBar.ButtonPosition.RightSide) is btn:
                self.closeRequested.emit(i)
                return

    def _menu(self, pos: QPoint) -> None:
        index = self.tabAt(pos)
        if index >= 0:
            self.menuRequested.emit(index, self.mapToGlobal(pos))

    def mousePressEvent(self, e) -> None:
        self._press_index = self.tabAt(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else -1
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.MiddleButton:
            index = self.tabAt(e.position().toPoint())
            if index >= 0:
                self.closeRequested.emit(index)
                return
        self._press_index = -1
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e) -> None:
        pos = e.position().toPoint()
        if (self._press_index >= 0 and e.buttons() & Qt.MouseButton.LeftButton
                and (pos.y() < -DETACH_DISTANCE or pos.y() > self.height() + DETACH_DISTANCE)):
            self._press_index = -1
            # End Qt's own drag-to-reorder before the tab leaves.
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, e.position(), e.globalPosition(),
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, e.modifiers())
            super().mouseReleaseEvent(release)
            # Reordering may have moved the dragged tab: it is the current one.
            self.detachRequested.emit(self.currentIndex(), e.globalPosition().toPoint())
            return
        super().mouseMoveEvent(e)


class PendingTab(QWidget):
    """A model of the restored session that has not been shown or used yet: a tab with the file's name and
    nothing built. A start with several models opens only the one shown (each takes a fifth of a second or
    more); the window opens this one in its place the first time it is shown or used."""

    def __init__(self, path: Path):
        super().__init__()
        self.path = path

    def title(self) -> str:
        return self.path.name


class DocumentTabWidget(QTabWidget):
    """The open models as tabs; beside them, the current tab's view switcher (its ``view_bar``).

    The switcher belongs to its tab and goes back to it when the tab stops being current or
    leaves the window, so a detached tab takes its switcher along.
    """

    tabsChanged = Signal()  # a tab came, went, moved or changed its title or unsaved mark
    pendingShown = Signal(object)  # a PendingTab became current: the window opens its model in its place

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.bar = DocumentTabBar(self)
        self.bar.tabMoved.connect(lambda *_a: self.tabsChanged.emit())
        self.setTabBar(self.bar)
        self.setDocumentMode(True)
        self.setObjectName("documentTabs")
        self.setIconSize(QSize(8, 8))  # the unsaved mark: a small dot before the name
        self.corner = QWidget(objectName="viewCorner")
        self._corner_lay = QHBoxLayout(self.corner)
        self._corner_lay.setContentsMargins(0, 0, 0, 0)
        self._shown: DocumentTab | None = None
        self.setCornerWidget(self.corner, Qt.Corner.TopRightCorner)
        self.currentChanged.connect(self._current_changed)  # the first to hear of it
        # Qt's own page stack, where the tabs live: a tab built in it is added without moving (Qt styles a
        # filled widget again, all of it, when it moves into another parent)
        self.tab_parent = self.findChild(QStackedWidget, "qt_tabwidget_stackedwidget",
                                         Qt.FindChildOption.FindDirectChildrenOnly)

    def _current_changed(self, index: int) -> None:
        pending = self.widget(index)
        if isinstance(pending, PendingTab):
            self.pendingShown.emit(pending)  # opened in its place now: whoever hears of the change sees the model
        self._show_view_bar(self.current())

    def _show_view_bar(self, tab: DocumentTab | None) -> None:
        old = self._shown
        if old is tab:
            return
        if old is not None and isValid(old) and isValid(old.view_bar):
            self._corner_lay.removeWidget(old.view_bar)
            old.view_bar.hide()
            old.view_bar.setParent(old)  # back home: it moves with its tab
        self._shown = tab
        if tab is not None:
            self._corner_lay.addWidget(tab.view_bar)
            tab.view_bar.show()
        self.fit_view_bar()

    TABS_ROOM = 240  # px kept for the tabs beside the view switcher

    def fit_view_bar(self) -> None:
        """The view switcher takes what the tabs leave: views that do not fit fold into its menu."""
        tab = self._shown
        if tab is not None and isValid(tab) and isValid(tab.view_bar):
            tab.view_bar.fit(max(0, self.width() - self.TABS_ROOM))
        self.corner.adjustSize()

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.fit_view_bar()

    def tabInserted(self, index: int) -> None:  # noqa: N802 - Qt API
        super().tabInserted(index)
        self.tabsChanged.emit()

    def tabRemoved(self, index: int) -> None:  # noqa: N802 - Qt API
        super().tabRemoved(index)
        self.tabsChanged.emit()
        if self._shown is not None and (not isValid(self._shown) or self.indexOf(self._shown) < 0):
            shown, self._shown = self._shown, None
            if isValid(shown) and isValid(shown.view_bar):
                self._corner_lay.removeWidget(shown.view_bar)
                shown.view_bar.hide()
                shown.view_bar.setParent(shown)
        self._show_view_bar(self.current())

    def tab(self, index: int) -> DocumentTab | None:
        w = self.widget(index)
        return w if isinstance(w, DocumentTab) else None

    def all_tabs(self) -> list[DocumentTab]:
        """The open models (not the tabs of the restored session still waiting: see ``entries``)."""
        return [t for t in (self.tab(i) for i in range(self.count())) if t is not None]

    def entry(self, index: int) -> DocumentTab | PendingTab | None:
        w = self.widget(index)
        return w if isinstance(w, (DocumentTab, PendingTab)) else None

    def entries(self) -> list[DocumentTab | PendingTab]:
        """Every tab in order, models open or waiting to be (``PendingTab``)."""
        return [e for e in (self.entry(i) for i in range(self.count())) if e is not None]

    def add_pending(self, path: Path, index: int = -1) -> PendingTab:
        """A tab for the model at ``path``, opened when first shown or used; at ``index`` (default: the end)."""
        pending = PendingTab(path)
        index = self.insertTab(index, pending, pending.title())
        self.setTabToolTip(index, str(path))
        return pending

    def replace(self, pending: PendingTab, tab: DocumentTab) -> int:
        """``tab`` in the place of ``pending`` (current if it was), with no change signal: for whoever listens,
        the tab is the same one. Returns its index."""
        index = self.indexOf(pending)
        shown = index == self.currentIndex()
        blocked = self.blockSignals(True)
        self.insertTab(index, tab, "")
        if shown:
            self.setCurrentIndex(index)
        self.removeTab(index + 1)
        self.blockSignals(blocked)
        pending.deleteLater()
        return index

    def current(self) -> DocumentTab | None:
        w = self.currentWidget()
        return w if isinstance(w, DocumentTab) else None

    def refresh_title(self, tab: DocumentTab) -> None:
        index = self.indexOf(tab)
        if index < 0:
            return
        text = tab.title()
        dirty = tab.is_dirty_now()
        self.setTabText(index, text)
        # Unsaved: a filled dot before the name (and said in the tooltip, never by the dot alone).
        self.setTabIcon(index, icons.icon("unsaved", "warning", filled=True) if dirty else QIcon())
        tip = str(tab.path) if tab.path else text
        self.setTabToolTip(index, f"{tip}\n{tr('app.unsaved')}" if dirty else tip)
        self.tabBar().setTabData(index, "unsaved" if dirty else None)
        self.tabsChanged.emit()

    def is_marked_unsaved(self, index: int) -> bool:
        """Whether tab ``index`` shows the unsaved mark."""
        return self.tabBar().tabData(index) == "unsaved"
