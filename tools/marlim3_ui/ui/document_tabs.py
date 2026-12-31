"""Tab strip of open models, on a line of its own: movable, closable, detachable, with a context menu. A name
with no room is shortened in the middle, without its extension (``mo…01`` for ``model01.mr3``).

A tab of the restored session holds only its file's name (``PendingTab``) until it is first shown or used:
then the window opens the model in its place (``DocumentTabWidget.pendingShown``)."""

from __future__ import annotations

from math import ceil
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QIcon, QMouseEvent
from PySide6.QtWidgets import QStackedWidget, QStyle, QStyleOptionTab, QTabBar, QTabWidget, QToolButton, QWidget

from ..core.i18n import tr
from . import icons
from .document_tab import DocumentTab
from .live import say

SHORTEST = 2  # characters kept at each end of a shortened name
MNEMONIC = Qt.TextFlag.TextShowMnemonic  # how Qt measures and draws a tab's text
DETACH_DISTANCE = 40  # px the pointer must leave the tab bar vertically to tear a tab off


def short_name(text: str) -> str:
    """A tab's name without the file's extension, which every model shares: what is left to shorten."""
    return Path(text).stem or text


def _width(font: QFontMetricsF, text: str) -> int:
    return ceil(font.size(MNEMONIC, text).width())


def _shortened(font: QFontMetricsF, stem: str, room: int) -> str:
    """``stem``, without its middle if it does not fit. Qt measures the ends apart, and the font's kerning can
    make them wider together: then it is asked for a little less."""
    for asked in range(room, 0, -1):
        text = font.elidedText(stem, Qt.TextElideMode.ElideMiddle, asked, MNEMONIC.value)
        if _width(font, text) <= room:
            return text
    return ""


def _least_room(font: QFontMetricsF, stem: str) -> int:
    """The narrowest room where ``stem`` still shows ``SHORTEST`` characters at each end."""
    start, end, whole = stem[:SHORTEST], stem[-SHORTEST:], _width(font, stem)
    for room in range(_width(font, f"{start}…{end}"), whole):
        text = _shortened(font, stem, room)
        if text.startswith(start) and text.endswith(end):
            return room
    return whole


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
        self.setDrawBase(False)
        self.setIconSize(QSize(8, 8))  # the unsaved mark: a small dot before the name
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
        say(btn, setToolTip="tab.close", setAccessibleName="tab.close")
        btn.setAutoRaise(True)
        btn.setCursor(Qt.CursorShape.ArrowCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(lambda _c=False, b=btn: self._close_from(b))
        self.setTabButton(index, QTabBar.ButtonPosition.RightSide, btn)

    def _drawn(self) -> QFontMetricsF:
        """The measures of the font the names are drawn in: the theme's tabs are semi-bold, the bar's own font
        (what Qt measures a shortened name with) is not, and a name that seems to fit would be cut."""
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        return QFontMetricsF(font)

    def initStyleOption(self, option, index: int) -> None:  # noqa: N802 - Qt API
        """A name that does not fit loses its extension first, then its middle."""
        super().initStyleOption(option, index)
        if not isinstance(option, QStyleOptionTab):
            return
        name, drawn = self.tabText(index), self._drawn()
        room = self.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, option, self).width()
        option.text = name if _width(drawn, name) <= room else _shortened(drawn, short_name(name), room)

    def minimumTabSizeHint(self, index: int) -> QSize:  # noqa: N802 - Qt API
        """The whole tab less what its name loses when shortened to its ends (Qt's own hint counts the extension
        among them, and leaves out part of the style sheet's padding)."""
        hint, name, drawn = self.tabSizeHint(index), self.tabText(index), self._drawn()
        hint.setWidth(hint.width() - _width(drawn, name) + _least_room(drawn, short_name(name)))
        return hint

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
    """The open models as tabs. Each tab's view switcher (its ``view_bar``) is the first row of the tab itself."""

    tabsChanged = Signal()  # a tab came, went, moved or changed its title or unsaved mark
    pendingShown = Signal(object)  # a PendingTab became current: the window opens its model in its place

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.bar = DocumentTabBar(self)
        self.bar.tabMoved.connect(lambda *_a: self.tabsChanged.emit())
        self.setTabBar(self.bar)
        self.setDocumentMode(True)
        self.setObjectName("documentTabs")
        self.setIconSize(self.bar.iconSize())
        self.bar.setDrawBase(False)  # the document mode draws it
        self.currentChanged.connect(self._current_changed)  # the first to hear of it
        # Qt's own page stack, where the tabs live: a tab built in it is added without moving (Qt styles a
        # filled widget again, all of it, when it moves into another parent)
        self.tab_parent = self.findChild(QStackedWidget, "qt_tabwidget_stackedwidget",
                                         Qt.FindChildOption.FindDirectChildrenOnly)

    def _current_changed(self, index: int) -> None:
        pending = self.widget(index)
        if isinstance(pending, PendingTab):
            self.pendingShown.emit(pending)  # opened in its place now: whoever hears of the change sees the model

    def tabInserted(self, index: int) -> None:  # noqa: N802 - Qt API
        super().tabInserted(index)
        self.tabsChanged.emit()

    def tabRemoved(self, index: int) -> None:  # noqa: N802 - Qt API
        super().tabRemoved(index)
        self.tabsChanged.emit()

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
