"""Numbers with units in a form that is not (yet) a model: ``UnitField``, one value, and ``ValueTable``, several.

Both keep the engine's units and show the chosen ones; what is typed may bring its own (``6 in``, ``200 bar``),
and a comma makes the decimals, as in the number boxes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QWidget

from ...core import numbers
from ...core import unit_system as us
from ..live import UnitAware

VALUE = Qt.ItemDataRole.UserRole


def read_number(text: str, unit: str, hint: str) -> float | int | None:
    """``text`` in the engine's unit; None when it is not a number of that quantity."""
    try:
        return us.engine_number(numbers.pasted([text])[0], unit, hint)
    except (us.UnitError, numbers.AmbiguousNumber):
        return None


class UnitField(UnitAware, QWidget):
    """A number and its unit. ``hint`` is the property it is for (a pressure or a difference of one)."""

    edited = Signal()

    def __init__(self, unit: str = "", hint: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.unit, self.hint = unit, hint
        self._value: float | int | None = None
        self.line = QLineEdit()
        self.line.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.line.setFixedWidth(130)
        self.line.textEdited.connect(self._typed)
        self.line.editingFinished.connect(self.apply_units)
        self.shown_unit = QLabel(objectName="muted")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.line)
        lay.addWidget(self.shown_unit)
        lay.addStretch(1)
        self.setFocusProxy(self.line)
        self.apply_units()

    def value(self) -> float | int | None:
        """In the engine's unit; None while the text is not a number."""
        return self._value

    def set_value(self, value: float | int | None) -> None:
        self._value = value
        self.apply_units()

    def set_name(self, name: str, tip: str = "") -> None:
        self.line.setAccessibleName(name)
        self.line.setToolTip(tip)

    def _typed(self, text: str) -> None:
        self._value = read_number(text, self.unit, self.hint)
        self.edited.emit()

    def apply_units(self) -> None:
        self.shown_unit.setText(us.current().shown(self.unit, self.hint) if self.unit else "")
        if self._value is not None:
            self.line.setText(us.display_text(self._value, self.unit, self.hint))


@dataclass(frozen=True)
class Column:
    title: str
    unit: str = ""
    hint: str = ""
    tip: str = ""


class ValueTable(UnitAware, QTableWidget):
    """Rows of numbers. ``fixed_first``: the first cell cannot change (the instant 0 of a schedule)."""

    edited = Signal()

    def __init__(self, fixed_first: bool = False, parent: QWidget | None = None):
        super().__init__(0, 0, parent)
        self.columns_: tuple[Column, ...] = ()
        self.fixed_first = fixed_first
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setMinimumSectionSize(90)
        self.itemChanged.connect(self._changed)
        self._filling = False

    def show_rows(self, columns: Sequence[Column], rows: Sequence[Sequence[float | int | None]]) -> None:
        self._filling = True
        self.columns_ = tuple(columns)
        self.setColumnCount(len(self.columns_))
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setData(VALUE, value)
                if self.fixed_first and r == 0 and c == 0:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.setItem(r, c, item)
        self._filling = False
        self.apply_units()

    def rows(self) -> list[list[float | int | None]]:
        """In the engine's units; None where the text is not a number."""
        return [[self._value(r, c) for c in range(self.columnCount())] for r in range(self.rowCount())]

    def numbers(self) -> list[list[float | int]]:
        """``rows()`` once every cell is a number."""
        return [[v for v in row if v is not None] for row in self.rows()]

    def _value(self, r: int, c: int) -> float | int | None:
        item = self.item(r, c)
        value = item.data(VALUE) if item is not None else None
        return value if isinstance(value, (int, float)) else None

    def add_row(self) -> None:
        """One more, as the last one; its first column, which grows, one step further."""
        rows = self.rows()
        last: list[float | int | None] = list(rows[-1]) if rows else [0] * self.columnCount()
        if rows and last and last[0] is not None:
            before = rows[-2][0] if len(rows) > 1 else None
            last[0] = last[0] + (last[0] - before if before is not None else 3600)
        self.show_rows(self.columns_, [*rows, last])
        self.setCurrentCell(self.rowCount() - 1, 0)
        self.edited.emit()

    def remove_row(self) -> None:
        r = self.currentRow() if self.currentRow() >= 0 else self.rowCount() - 1
        if self.rowCount() > 1 and not (self.fixed_first and r == 0):
            rows = self.rows()
            del rows[r]
            self.show_rows(self.columns_, rows)
            self.edited.emit()

    def _changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        column = self.columns_[item.column()]
        value = read_number(item.text(), column.unit, column.hint)
        self._filling = True
        item.setData(VALUE, value)
        if value is not None:
            item.setText(us.display_text(value, column.unit, column.hint))
        self._filling = False
        self.edited.emit()

    def apply_units(self) -> None:
        self._filling = True
        units = [us.current().shown(c.unit, c.hint) if c.unit else "" for c in self.columns_]
        self.setHorizontalHeaderLabels([f"{c.title}\n({unit})" if unit else c.title
                                        for c, unit in zip(self.columns_, units)])
        for c, column in enumerate(self.columns_):
            header = self.horizontalHeaderItem(c)
            if header is not None:
                header.setToolTip(column.tip)
            for r in range(self.rowCount()):
                item, value = self.item(r, c), self._value(r, c)
                if item is not None and value is not None:
                    item.setText(us.display_text(value, column.unit, column.hint))
        self._filling = False

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.matches(QKeySequence.StandardKey.Paste):
            self.paste(QGuiApplication.clipboard().text())
            return
        super().keyPressEvent(e)

    def paste(self, text: str) -> None:
        """Cells of a spreadsheet from the current one on, in the units shown; the table grows to take them. One value
        goes into every cell selected."""
        cells = [line.split("\t") for line in text.rstrip("\r\n").splitlines()]
        chosen = self.selectedIndexes()
        if len(chosen) > 1 and len(cells) == len(cells[0]) == 1:
            self._fill([(i.row(), i.column()) for i in chosen], cells[0][0])
            return
        r0, c0 = max(self.currentRow(), 0), max(self.currentColumn(), 0)
        width = min(max((len(row) for row in cells), default=0), self.columnCount() - c0)
        if width <= 0:
            return
        rows = self.rows()
        rows += [[None] * self.columnCount() for _ in range(r0 + len(cells) - len(rows))]
        for c in range(width):
            column = self.columns_[c0 + c]
            texts = [row[c] if c < len(row) else "" for row in cells]
            try:
                texts = numbers.pasted(texts)
            except numbers.AmbiguousNumber:
                pass  # what cannot be read stays empty, and the form says so
            for r, cell in enumerate(texts):
                if not (self.fixed_first and r0 + r == 0 and c0 + c == 0):
                    rows[r0 + r][c0 + c] = read_number(cell, column.unit, column.hint)
        self.show_rows(self.columns_, rows)
        self.edited.emit()

    def _fill(self, cells: list[tuple[int, int]], text: str) -> None:
        rows = self.rows()
        for r, c in cells:
            if not (self.fixed_first and r == c == 0):
                rows[r][c] = read_number(text, self.columns_[c].unit, self.columns_[c].hint)
        self.show_rows(self.columns_, rows)
        self.edited.emit()
