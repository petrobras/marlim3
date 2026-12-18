"""The command palette: one search box for commands, open tabs, recent files and JSON paths.

Ctrl+K opens it on everything; Ctrl+Shift+P opens it on commands (the query starts with
``>``). Typing ``/`` or ``@`` searches the current model's paths. ↑/↓ choose, Enter runs,
Esc closes. What is listed and how a query ranks it is ``app/palette.py``.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (
    QFrame, QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout,
)

from ...app import palette as model
from ...app.commands import COMMANDS
from ...core.i18n import tr
from .. import icons
from ..command_actions import plain
from ..theme import tokens

PALETTE_COMMANDS = ("view.palette", "go.anything")  # not listed in themselves
WIDTH = 640
ROWS = 12


def entries(window) -> list[model.Entry]:
    """Everything the palette can list for ``window``, in the order shown before typing."""
    from ..main_window import windows  # the shell imports the window module, not the reverse

    out: list[model.Entry] = []
    current = window.current_tab()
    open_paths = set()
    for w in windows():
        for t in w.documents.entries():  # the restored tabs not opened yet too
            if t.path is not None:
                open_paths.add(str(t.path))
            if t is not current:
                out.append(model.Entry("tab", t.title(), str(t.path.parent) if t.path else "", (w, t), "file"))
    for p in window.recent_files():
        path = Path(p)
        if p not in open_paths and path.exists():
            out.append(model.Entry("recent", path.name, str(path.parent), p, "reopen"))
    for c in COMMANDS:
        if c.scope != "window" or c.id in PALETTE_COMMANDS:
            continue
        action = window.commands.action(c.id)
        if not action.isEnabled():
            continue
        keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        title = plain(action.text())
        if c.checkable:
            title = f"{title} ✓" if action.isChecked() else title
        out.append(model.Entry("command", title, keys, c.id, c.icon))
    if current is not None and current.docs.value is not None:
        out.extend(model.json_paths(current.docs.value))
    return out


def run(window, entry: model.Entry) -> None:
    if entry.kind == "command":
        window.commands.action(entry.key).trigger()
    elif entry.kind == "tab":
        w, t = entry.key
        w.focus_tab(t)
    elif entry.kind == "recent":
        window.open_path(entry.key)
    elif entry.kind == "path":
        tab = window.current_tab()
        if tab is not None:
            window.focus_tab(tab)
            tab.docs.select(entry.key)


class EntryDelegate(QStyledItemDelegate):
    """Icon, title, and the detail muted on the right (shortcut, folder or pointer)."""

    def paint(self, painter, option, index) -> None:
        entry: model.Entry = index.data(Qt.ItemDataRole.UserRole)
        t = tokens()
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(t.selection))
        r = option.rect.adjusted(10, 0, -10, 0)
        icons.icon(entry.icon or "search", "muted").paint(painter, QRect(r.left(), r.center().y() - 8, 16, 16))
        r.setLeft(r.left() + 26)
        fm = option.fontMetrics
        detail = fm.elidedText(entry.detail, Qt.TextElideMode.ElideMiddle, max(0, r.width() // 2))
        dw = fm.horizontalAdvance(detail)
        painter.setPen(QColor(t.muted))
        painter.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, detail)
        painter.setPen(QColor(t.text))
        painter.drawText(r.adjusted(0, 0, -dw - 16, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         fm.elidedText(entry.title, Qt.TextElideMode.ElideRight, r.width() - dw - 16))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, option.fontMetrics.height() + 14)  # as wide as the list, never wider


class CommandPalette(QFrame):
    def __init__(self, window):
        super().__init__(window, Qt.Popup)
        self.setObjectName("palette")
        self.window_ = window
        self.all: list[model.Entry] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.edit = QLineEdit(objectName="paletteInput")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.accept)
        self.edit.installEventFilter(self)
        self.list = QListWidget(objectName="paletteList")
        self.list.setItemDelegate(EntryDelegate(self.list))
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.itemClicked.connect(lambda _item: self.accept())
        self.empty = QLabel(objectName="emptyHint")
        self.empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.edit)
        lay.addWidget(self.list)
        lay.addWidget(self.empty)
        self.setFixedWidth(WIDTH)

    def open(self, query: str = "") -> None:
        self.all = entries(self.window_)
        self.edit.setPlaceholderText(tr("palette.placeholder"))
        self.empty.setText(tr("palette.empty"))
        self.edit.setText(query)
        self.filter(query)
        top = self.window_.command_bar.geometry().bottom() if hasattr(self.window_, "command_bar") else 40
        x = (self.window_.width() - WIDTH) // 2
        self.move(self.window_.mapToGlobal(QPoint(max(0, x), top + 6)))
        self.show()
        self.edit.setFocus()
        self.edit.end(False)

    def filter(self, query: str) -> None:
        self.list.clear()
        for e in model.rank(self.all, query):
            item = QListWidgetItem(e.title)
            item.setData(Qt.ItemDataRole.UserRole, e)
            self.list.addItem(item)
        has = self.list.count() > 0
        self.list.setVisible(has)
        self.empty.setVisible(not has)
        if has:
            self.list.setCurrentRow(0)
            row = self.list.sizeHintForRow(0)
            self.list.setFixedHeight(row * min(ROWS, self.list.count()) + 4)
        self.adjustSize()

    def current(self) -> model.Entry | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def accept(self) -> None:
        entry = self.current()
        self.close()
        if entry is not None:
            run(self.window_, entry)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if obj is self.edit and event.type() == event.Type.KeyPress:
            step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: ROWS,
                    Qt.Key.Key_PageUp: -ROWS}.get(event.key())
            if step and self.list.count():
                row = max(0, min(self.list.count() - 1, self.list.currentRow() + step))
                self.list.setCurrentRow(row)
                return True
        return super().eventFilter(obj, event)
