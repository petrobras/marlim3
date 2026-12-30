"""Copying and pasting cells, the same in every table that is edited: where the clipboard's cells go.

* **One value** goes into every cell selected.
* **A block** that fits the cells selected a whole number of times is repeated over them (a row of values copied, ten
  rows selected); else it goes in once, from the first cell selected on.

In a table whose rows are selected whole, the cells are those of the current column in the rows selected.
``CellPaste`` gives this to a ``QTableWidget`` that has no clipboard of its own.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QMessageBox, QTableWidget, QTableWidgetItem

from ..app.services import VALUE, services
from ..core import numbers
from ..core.i18n import tr
from .table_tools import TableTools, paste_columns, visible_columns

type Cell = tuple[int, int, str]  # row, column, text


def tsv_escape(text: str) -> str:
    if any(c in text for c in '\t\n\r"'):
        return '"' + text.replace('"', '""') + '"'
    return text


def tsv_parse(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    row: list[str] = []
    cell: list[str] = []
    i, n, quoted = 0, len(text), False
    while i < n:
        c = text[i]
        if quoted:
            if c == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cell.append('"')
                    i += 1
                else:
                    quoted = False
            else:
                cell.append(c)
        elif c == '"' and not cell:
            quoted = True
        elif c == "\t":
            row.append("".join(cell))
            cell = []
        elif c in "\r\n":
            if c == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            row.append("".join(cell))
            rows.append(row)
            row, cell = [], []
        else:
            cell.append(c)
        i += 1
    if cell or row:
        row.append("".join(cell))
        rows.append(row)
    return rows


def clipboard_block() -> list[list[str]]:
    """The cells of the clipboard, row by row."""
    text = QGuiApplication.clipboard().text().rstrip("\r\n")
    return tsv_parse(text) if text else []


def selected_cells(view) -> list[tuple[int, int]]:
    """The cells selected, on the screen, by row; the current one when it is not among them."""
    current = view.currentIndex()
    shown = set(visible_columns(view))
    cells = {(i.row(), i.column()) for i in view.selectionModel().selectedIndexes()
             if i.column() in shown and not view.isRowHidden(i.row())}
    if view.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectRows and current.isValid():
        cells = {(r, current.column()) for r, _c in cells}
    if current.isValid() and (current.row(), current.column()) not in cells:
        cells = {(current.row(), current.column())}
    return sorted(cells) or [(0, 0)]


def paste_plan(view, block: list[list[str]]) -> list[Cell] | None:
    """Where each cell of ``block`` goes in ``view`` (see the module doc). The rows can go past the last one; None
    when the columns are not enough."""
    cells = selected_cells(view)
    height, width = len(block), max((len(row) for row in block), default=0)
    if not width:
        return []
    if height == width == 1:
        return [(r, c, block[0][0]) for r, c in cells]
    rows = sorted({r for r, _c in cells})
    columns = [c for c in visible_columns(view) if any(c == col for _r, col in cells)]
    fits = len(cells) == len(rows) * len(columns) and len(rows) % height == 0 and len(columns) % width == 0
    if not fits:
        found = paste_columns(view, width, columns[0])
        if found is None:
            return None
        columns, count = found, view.model().rowCount()
        free = [r for r in range(rows[0], count) if not view.isRowHidden(r)]
        rows = (free + list(range(count, count + height)))[:height]
    return [(r, c, texts[n % width]) for m, r in enumerate(rows) for n, c in enumerate(columns)
            if n % width < len(texts := block[m % height])]


def confirmed(view, plan: list[Cell]) -> bool:
    """The user agrees to write over so many cells; one cell needs no question."""
    if len(plan) < 2:
        return True
    texts = {text for _r, _c, text in plan}
    if len(texts) == 1:
        question = tr("table.fillConfirm", value=texts.pop(), count=len(plan))
    else:
        question = tr("table.pasteConfirm", rows=len({r for r, _c, _t in plan}), cols=len({c for _r, c, _t in plan}))
    return QMessageBox.question(view, tr("table.paste"), question) == QMessageBox.StandardButton.Yes


class CellPaste(QObject):
    """Ctrl+C and Ctrl+V for ``table``. ``put`` writes the cells (the item and its text), as one step to undo; without
    it each text goes into its item. Cells that are not edited get nothing."""

    def __init__(self, table: QTableWidget, put: Callable[[list[tuple[QTableWidgetItem, str]]], None] | None = None,
                 tools: TableTools | None = None):
        super().__init__(table)
        self.table, self.put = table, put or self._type
        if tools is not None and tools.copy_enabled:
            tools.shortcut.setEnabled(False)  # it copies the rows whole
        table.installEventFilter(self)

    @staticmethod
    def _type(cells: list[tuple[QTableWidgetItem, str]]) -> None:
        for item, text in cells:
            item.setText(text)

    def eventFilter(self, _table, event) -> bool:  # noqa: N802 - Qt API
        if event.type() != QEvent.Type.KeyPress or self.table.state() == QAbstractItemView.State.EditingState:
            return False
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        else:
            return False
        return True

    def copy(self) -> None:
        rows: dict[int, list[str]] = {}
        order = {c: n for n, c in enumerate(visible_columns(self.table))}
        for r, c in sorted(selected_cells(self.table), key=lambda cell: (cell[0], order.get(cell[1], 0))):
            item = self.table.item(r, c)
            rows.setdefault(r, []).append(tsv_escape(item.text() if item is not None else ""))
        QGuiApplication.clipboard().setText("\r\n".join("\t".join(row) for row in rows.values()))

    def paste(self) -> None:
        try:
            block = pasted_block(clipboard_block())
        except numbers.AmbiguousNumber as e:
            services().problem.emit(VALUE, tr("edit.ambiguousPaste", text=str(e)))
            return
        plan = paste_plan(self.table, block)
        if plan is None or any(r >= self.table.rowCount() for r, _c, _t in plan):
            rows, cols = len(block), max(len(row) for row in block)
            services().problem.emit(VALUE, tr("table.pasteTooBig", rows=rows, cols=cols))
            return
        found = [(r, c, text) for r, c, text in plan if (item := self.table.item(r, c)) is not None
                 and item.flags() & Qt.ItemFlag.ItemIsEditable]
        if plan and not found:
            services().problem.emit(VALUE, tr("table.pasteNowhere"))
        plan = found
        if plan and confirmed(self.table, plan):
            self.put([(item, text) for r, c, text in plan if (item := self.table.item(r, c)) is not None])


def pasted_block(block: list[list[str]]) -> list[list[str]]:
    """``block`` with its numbers written with a dot (``core.numbers.pasted``, column by column)."""
    width = max((len(row) for row in block), default=0)
    columns = [numbers.pasted([row[c] if c < len(row) else "" for row in block]) for c in range(width)]
    return [[columns[c][r] for c in range(len(row))] for r, row in enumerate(block)]
