"""The generator's value grid: one column per key; copy, paste (rows may grow, columns never) and clear.

A series typed in a cell (``10:50:10``, ``1::1000::10``) fills the rows from there; the values below it move down.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem

from ...core.i18n import tr
from ..cell_paste import clipboard_block, confirmed, paste_plan, tsv_escape
from ..table_tools import span_columns


class ValueGrid(QTableWidget):
    edited = Signal()  # values changed by the user or a command
    error = Signal(str)
    rowsNeeded = Signal(int)  # a paste or a sequence needs this many rows

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.horizontalHeader().setDefaultSectionSize(170)
        self.verticalHeader().setDefaultSectionSize(24)
        self.series: Callable[[int, str], list[str] | None] = lambda _col, _text: None  # the cells a text gives
        self.itemChanged.connect(self._item_changed)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        cells = self.series(item.column(), item.text())
        if cells is None:
            self.edited.emit()
            return
        row, column = item.row(), self.cells(item.column())
        below = column[row + 1:]
        while below and not below[-1].strip():
            below.pop()
        self.set_column(item.column(), column[:row] + cells + below)

    def cells(self, col: int) -> list[str]:
        return [(it.text() if (it := self.item(r, col)) else "") for r in range(self.rowCount())]

    def values(self) -> list[list[str]]:
        return [self.cells(c) for c in range(self.columnCount())]

    def set_cell(self, r: int, c: int, text: str) -> None:
        it = self.item(r, c)
        if it is None:
            self.setItem(r, c, QTableWidgetItem(text))
        else:
            it.setText(text)

    def set_values(self, values: list[list[str]], clear: bool = False) -> None:
        """Put ``values`` (one list per column) without one ``edited`` per cell."""
        self.blockSignals(True)
        if clear:
            self.clearContents()
        self.setColumnCount(max(self.columnCount(), len(values)))
        for c, column in enumerate(values):
            for r, text in enumerate(column):
                if r < self.rowCount():
                    self.set_cell(r, c, text)
        self.blockSignals(False)
        self.edited.emit()

    def set_column(self, col: int, values: list[str]) -> None:
        if len(values) > self.rowCount():
            self.rowsNeeded.emit(len(values))
        self.blockSignals(True)
        for r in range(self.rowCount()):  # only this column changes
            self.set_cell(r, col, values[r] if r < len(values) else "")
        self.blockSignals(False)
        self.edited.emit()

    def clear_cells(self) -> None:
        self.blockSignals(True)
        for it in self.selectedItems():
            it.setText("")
        self.blockSignals(False)
        self.edited.emit()

    def copy_cells(self) -> None:
        ranges = self.selectedRanges()
        if not ranges:
            return
        r = ranges[0]
        cols = span_columns(self, set(range(r.leftColumn(), r.rightColumn() + 1)))
        lines = ["\t".join(tsv_escape(self.cells(c)[row]) for c in cols)
                 for row in range(r.topRow(), r.bottomRow() + 1)]
        QGuiApplication.clipboard().setText("\r\n".join(lines))

    def paste_cells(self) -> None:
        plan = paste_plan(self, clipboard_block())
        if plan is None:
            self.error.emit(tr("gen.err.pasteCols"))
            return
        if not plan:
            return
        if len({text for _r, _c, text in plan}) == 1 and self.series(plan[0][1], plan[0][2]) is not None:
            del plan[1:]  # a series fills the rows by itself, from the first cell on
        if not confirmed(self, plan):
            return
        last = max(r for r, _c, _text in plan)
        if last >= self.rowCount():
            self.rowsNeeded.emit(last + 1)
        if len(plan) == 1:
            self.set_cell(*plan[0])  # as typed: it may be a series
            return
        self.blockSignals(True)
        for r, c, text in plan:
            self.set_cell(r, c, text)
        self.blockSignals(False)
        self.edited.emit()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy_cells()
        elif e.matches(QKeySequence.StandardKey.Paste):
            self.paste_cells()
        elif e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != QAbstractItemView.State.EditingState:
            self.clear_cells()
        else:
            super().keyPressEvent(e)
