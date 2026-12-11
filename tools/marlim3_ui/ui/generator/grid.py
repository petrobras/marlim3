"""The generator's value grid: one column per key; copy, paste (rows may grow, columns never) and clear."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QMessageBox, QTableWidget, QTableWidgetItem

from ...core.i18n import tr
from ..overview.table_view import tsv_escape, tsv_parse


class ValueGrid(QTableWidget):
    edited = Signal()  # values changed by the user or a command
    error = Signal(str)
    rowsNeeded = Signal(int)  # a paste or a sequence needs this many rows

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.horizontalHeader().setDefaultSectionSize(170)
        self.verticalHeader().setDefaultSectionSize(24)
        self.itemChanged.connect(lambda _i: self.edited.emit())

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
        lines = ["\t".join(tsv_escape(self.cells(c)[row]) for c in range(r.leftColumn(), r.rightColumn() + 1))
                 for row in range(r.topRow(), r.bottomRow() + 1)]
        QGuiApplication.clipboard().setText("\r\n".join(lines))

    def paste_cells(self) -> None:
        text = QGuiApplication.clipboard().text()
        block = tsv_parse(text.rstrip("\r\n")) if text else []
        if not block:
            return
        r0, c0 = max(0, self.currentRow()), max(0, self.currentColumn())
        ncols = max(len(r) for r in block)
        if c0 + ncols > self.columnCount():
            self.error.emit(tr("gen.err.pasteCols"))
            return
        if r0 + len(block) > self.rowCount():
            self.rowsNeeded.emit(r0 + len(block))
        if len(block) * ncols > 1 and QMessageBox.question(
                self, tr("table.paste"),
                tr("table.pasteConfirm", rows=len(block), cols=ncols)) != QMessageBox.StandardButton.Yes:
            return
        self.blockSignals(True)
        for dr, row in enumerate(block):
            for dc, value in enumerate(row):
                self.set_cell(r0 + dr, c0 + dc, value)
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
