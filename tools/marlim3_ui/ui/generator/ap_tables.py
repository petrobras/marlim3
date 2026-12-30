"""The tables of the AP and VFP tabs, and the check beside them.

* ``SectionEditor``: one section of the AP file, a row per instance and a column per sweep.
* ``SweepTable``: sweeps side by side, their values down the rows. The row after the last value adds one;
  Ctrl+C, Ctrl+V and Delete work on the selected cells, spreadsheet columns included.
* ``ChecksPanel``: how many cases, the problems, and the file as it will be written.

A cell takes one value or several: ``10, 20, 30``, ``10:30:10`` (start:end:step) or ``1::1000::10``
(start::end::multiplier). Values are shown and typed in the units of Preferências (or with their own:
``10:30:10 bar``); the file, and its preview, stay in the engine's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core import ap_input as ap
from ...core import numbers
from ...core import unit_system as us
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable
from ..cell_paste import CellPaste, clipboard_block, confirmed, selected_cells
from ...app.services import VALUE, services
from ..table_tools import TableTools, paste_columns
from ..theme import mono_font

if TYPE_CHECKING:
    from .ap_file import APFilePage


def section_of(sections: list[ap.Section], pointer: str) -> ap.Section:
    return next(s for s in sections if s.key == pointer.strip("/").split("/")[0])


def read_series(section: ap.Section, key: str, text: str, previous: Any = None) -> list[int | float] | None:
    """What was typed for sweep ``key``, in the engine's unit; None, with the reason told, when it is no series."""
    unit = ap.sweep_unit(section.key, key)
    try:
        return ap.typed_series(text, unit, key, key in section.integer_sweeps, previous)
    except us.UnitError as e:
        shown = us.current().shown(unit, key) if unit else "—"
        services().problem.emit(VALUE, tr("units.err.typed", unit=str(e), expected=shown))
    except ap.DecimalComma as e:
        services().problem.emit(VALUE, f"{key}: {numbers.refusal(str(e))}")
    except ap.SeriesError:
        services().problem.emit(VALUE, tr("ap.badSeries", key=key, text=text))
    return None


def resolve(data: dict[str, Any], pointer: str) -> Any:
    node: Any = data
    for token in pointer.strip("/").split("/"):
        node = node[int(token)] if isinstance(node, list) else node.get(token) if isinstance(node, dict) else None
    return node


def sweep_label(pointer: str, data: dict[str, Any]) -> str:
    """``/FonteLiquido/0/vazLiq`` → ``FonteLiquido[2] · vazLiq``, with the index the item has in the model
    (``indiceFL`` 2); ``/psep/pressao`` → ``psep · pressao``."""
    parts = pointer.strip("/").split("/")
    if len(parts) == 3:
        item = resolve(data, "/" + "/".join(parts[:2]))
        index = next((v for k, v in item.items() if k.startswith("indice")), "?") if isinstance(item, dict) else "?"
        return f"{parts[0]}[{index}] · {parts[2]}"
    return " · ".join(parts)


# ---------------------------------------------------------------- one section


class SectionEditor(Retranslatable, QWidget):
    """One row per instance of the section (one for a single object), one column per sweep."""

    def __init__(self, page: APFilePage):
        super().__init__()
        self.page = page
        self.section: ap.Section | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.description = QLabel(objectName="muted", wordWrap=True)
        lay.addWidget(self.description)
        self.table = QTableWidget(0, 0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.tools = TableTools(self.table, "ap.section", dynamic=True,
                                context=lambda: self.section.key if self.section else "")
        self.table.itemChanged.connect(lambda cell: self._edited([cell]))
        CellPaste(self.table, self._pasted, self.tools)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.add_btn = QPushButton(icons.icon("add"), "")
        self.add_btn.clicked.connect(self.add)
        self.remove_btn = QPushButton(icons.icon("remove"), "")
        self.remove_btn.clicked.connect(self.remove)
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        row.addWidget(self.hint, 1)
        lay.addLayout(row)
        self._filling = False
        self.retranslate()

    def columns(self) -> list[str]:
        s = self.section
        if s is None:
            return []
        return ([s.index_key] if s.index_key else []) + list(s.sweeps)

    def items(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        s = self.section
        if s is None:
            return []
        value = data.get(s.key)
        if s.multiple:
            return [i if isinstance(i, dict) else {} for i in value] if isinstance(value, list) else []
        return [value] if isinstance(value, dict) else []

    def help_of(self, s: ap.Section) -> dict[str, str]:
        """The schema's description of each key of the section."""
        sub = self.page.schema.get("properties", {}).get(s.key, {})
        props = (sub.get("items", {}) if s.multiple else sub).get("properties", {})
        return {k: str(v.get("description", "")) for k, v in props.items()}

    def show_section(self, section: ap.Section, data: dict[str, Any]) -> None:
        self.section = section
        self.fill(data)

    def fill(self, data: dict[str, Any]) -> None:
        s = self.section
        if s is None:
            return
        self._filling = True
        self.description.setText(s.description)
        cols = self.columns()
        model_list = ap.MODEL_LISTS.get(s.key) if s.multiple else None
        self.table.setColumnCount(len(cols) + (1 if model_list else 0))
        self.table.setHorizontalHeaderLabels([us.titled(k, ap.sweep_unit(s.key, k)) for k in cols]
                                             + ([tr("ap.col.object")] if model_list else []))
        descriptions = self.help_of(s)
        for c, key in enumerate(cols):
            header = self.table.horizontalHeaderItem(c)
            if header is not None:
                header.setToolTip(descriptions.get(key, ""))
        items = self.items(data)
        model_items = ap.active_items(self.page.model(), model_list) if model_list else []
        self.table.setRowCount(len(items))
        for r, item in enumerate(items):
            for c, key in enumerate(cols):
                value = item.get(key)
                text = ap.shown_series(value, ap.sweep_unit(s.key, key), key) if key != s.index_key else (
                    "" if value is None else str(value))
                cell = QTableWidgetItem(text)
                cell.setData(Qt.ItemDataRole.UserRole, key)
                self.table.setItem(r, c, cell)
            if model_list:
                index = item.get(s.index_key or "")
                label = (ap.item_label(model_items[index]) or f"{model_list}[{index}]"
                         if isinstance(index, int) and 0 <= index < len(model_items) else "—")
                cell = QTableWidgetItem(label)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cell.setToolTip(tr("ap.objectTip", list=model_list))
                self.table.setItem(r, len(cols), cell)
        self.add_btn.setEnabled(s.multiple or not items)
        self.remove_btn.setEnabled(bool(items))
        self._filling = False

    def _pasted(self, cells: list[tuple[QTableWidgetItem, str]]) -> None:
        self._filling = True
        for cell, text in cells:
            cell.setText(text)
        self._filling = False
        self._edited([cell for cell, _text in cells])

    def _edited(self, cells: list[QTableWidgetItem]) -> None:
        """The section with the texts of ``cells``, as one undo step; one that cannot be read leaves all as they were."""
        s = self.section
        if self._filling or s is None:
            return
        found: list[tuple[int, str, Any]] = []
        for cell in cells:
            row, key, text = cell.row(), cell.data(Qt.ItemDataRole.UserRole), cell.text().strip()
            if not key:
                continue
            value: Any = None
            if key == s.index_key:
                if not text.isdigit():
                    services().problem.emit(VALUE, tr("ap.badIndex", key=key, text=text))
                    self.page.refresh()
                    return
                value = int(text)
            elif text:
                value = read_series(s, key, text, self.items(self.page.history.data)[row].get(key))
                if value is None:
                    self.page.refresh()
                    return
            found.append((row, key, value))

        def apply(data: dict[str, Any]) -> None:
            for row, key, value in found:
                item = data[s.key][row] if s.multiple else data[s.key]
                if value is None:
                    item.pop(key, None)
                else:
                    item[key] = value

        if found:
            self.page.change(apply)

    def add(self) -> None:
        s = self.section
        if s is None:
            return

        def apply(data: dict[str, Any]) -> None:
            if s.multiple:
                items = data.setdefault(s.key, [])
                used = {i.get(s.index_key) for i in items if isinstance(i, dict)}
                index = next(n for n in range(len(items) + 1) if n not in used)
                items.append({s.index_key: index} if s.index_key else {})
            else:
                data.setdefault(s.key, {})

        self.page.change(apply)

    def remove(self) -> None:
        s = self.section
        if s is None:
            return
        row = self.table.currentRow()

        def apply(data: dict[str, Any]) -> None:
            if s.multiple:
                items = data.get(s.key) or []
                if items:
                    items.pop(row if 0 <= row < len(items) else len(items) - 1)
                if not items:
                    data.pop(s.key, None)
            else:
                data.pop(s.key, None)

        self.page.change(apply)

    def retranslate(self) -> None:
        self.add_btn.setText(tr("ap.addRow"))
        self.remove_btn.setText(tr("ap.removeRow"))
        self.hint.setText(tr("ap.seriesHint"))


# ---------------------------------------------------------------- Tabela: every sweep side by side


class SweepTable(QTableWidget):
    """Every sweep of the file as a column, its values down the rows; the last row adds a value."""

    sectionRequested = Signal(str)  # the header of one of its sweeps was clicked

    def __init__(self, page: APFilePage, key: str):
        super().__init__(0, 0)
        self.page = page
        self.pointers: list[str] = []
        self._filling = False
        self.tools = TableTools(self, key, dynamic=True)
        self.tools.header.MAX_LINES = 4  # section, sweep and unit: ``FonteLiquido[0] · vazLiq (Sm3/d)``
        self.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.itemChanged.connect(self._edited)

    # ---- which columns (a VFP file has its own)

    def series(self, data: dict[str, Any]) -> list[tuple[str, list[Any]]]:
        return ap.series_of(data, self.page.sections)

    def label(self, pointer: str, data: dict[str, Any]) -> str:
        return sweep_label(pointer, data)

    def tip(self, pointer: str, count: int) -> str:
        return tr("ap.sweepTip", pointer=pointer, n=count)

    # ----

    def fill(self, data: dict[str, Any]) -> None:
        self._filling = True
        series = self.series(data)
        self.pointers = [p for p, _v in series]
        rows = max((len(v) for _p, v in series), default=0) + (1 if series else 0)
        self.setColumnCount(len(series))
        self.setRowCount(rows)
        units = [self._unit(p) for p in self.pointers]
        self.setHorizontalHeaderLabels([us.titled(self.label(p, data), *unit) for p, unit in zip(self.pointers, units)])
        self.setVerticalHeaderLabels([str(r + 1) for r in range(rows)])
        for c, (pointer, values) in enumerate(series):
            header = self.horizontalHeaderItem(c)
            if header is not None:
                header.setToolTip(self.tip(pointer, len(values)))
            for r in range(rows):
                item = QTableWidgetItem(ap.shown_series([values[r]], *units[c]) if r < len(values) else "")
                if r > len(values):  # only the row right after the values takes a new one
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.setItem(r, c, item)
        self._filling = False

    @staticmethod
    def _unit(pointer: str) -> tuple[str | None, str]:
        """(the engine's unit, the sweep's name) of a column."""
        tokens = pointer.strip("/").split("/")
        return ap.sweep_unit(tokens[0], tokens[-1]), tokens[-1]

    def _header_clicked(self, column: int) -> None:
        if 0 <= column < len(self.pointers):
            self.sectionRequested.emit(self.pointers[column].strip("/").split("/")[0])

    def _read(self, column: int, text: str) -> list[int | float] | None:
        pointer = self.pointers[column]
        return read_series(section_of(self.page.sections, pointer), pointer.rsplit("/", 1)[1], text,
                           resolve(self.page.history.data, pointer) if self._has(pointer) else None)

    def _has(self, pointer: str) -> bool:
        return any(p == pointer for p, _v in ap.series_of(self.page.history.data, self.page.sections))

    def _put(self, changes: list[tuple[int, int, list[int | float], int]]) -> None:
        """(column, row, values, how many they replace) of every change, as one undo step."""
        targets = [(self.pointers[c], row, values, n) for c, row, values, n in changes]

        def apply(data: dict[str, Any]) -> None:
            for pointer, row, values, n in targets:
                section = section_of(self.page.sections, pointer)
                ap.put_values(data, section, pointer, row, list(values), n)
                self.emptied(data, section)

        self.page.change(apply)

    def emptied(self, data: dict[str, Any], section: ap.Section) -> None:
        """After an edit of ``section``: here a section without values stays, as its box in Seções is ticked."""

    def _edited(self, item: QTableWidgetItem) -> None:
        if self._filling or not 0 <= item.column() < len(self.pointers):
            return
        text = item.text().strip()
        values = self._read(item.column(), text) if text else []  # emptied: the value goes
        if values is None:
            self.page.refresh()
            return
        self._put([(item.column(), item.row(), values, 1)])  # one value, or a list / range typed in one cell

    def paste(self) -> None:
        """The clipboard's cells from the first one selected on: they take the place of the values there. One value goes
        into every cell selected."""
        block = clipboard_block()
        width = max((len(r) for r in block), default=0)
        if not width:
            return
        cells = selected_cells(self)
        if len(cells) > 1 and len(block) == width == 1:
            self._fill(cells, block[0][0].strip())
            return
        row = cells[0][0]
        columns = paste_columns(self, width, cells[0][1])
        if columns is None:
            services().problem.emit(VALUE, tr("gen.err.pasteCols"))
            return
        changes = []
        for c, column in enumerate(columns):
            texts = [r[c].strip() for r in block if c < len(r) and r[c].strip()]
            try:
                texts = numbers.pasted(texts)  # each cell is one value: the comma in it makes the decimals
            except numbers.AmbiguousNumber as e:
                services().problem.emit(VALUE, tr("edit.ambiguousPaste", text=str(e)))
                return
            values = self._read(column, " ".join(texts)) if texts else []
            if values is None:
                return
            if values:
                changes.append((column, row, values, len(texts)))
        self._put(changes)

    def _fill(self, cells: list[tuple[int, int]], text: str) -> None:
        """``text`` into each of ``cells``; every one on its own row, so a list or a range does not go in."""
        try:
            text = numbers.pasted([text])[0]
        except numbers.AmbiguousNumber as e:
            services().problem.emit(VALUE, tr("edit.ambiguousPaste", text=str(e)))
            return
        changes = []
        for r, c in cells:
            values = self._read(c, text) if text else []
            if values is None:
                return
            if len(values) > 1:
                services().problem.emit(VALUE, tr("ap.fillOne"))
                return
            changes.append((c, r, values, 1))
        if confirmed(self, [(r, c, text) for r, c in cells]):
            self._put(changes)

    def clear_cells(self) -> None:
        cells = sorted({(i.column(), i.row()) for i in self.selectedItems() if i.text()}, reverse=True)
        self._put([(c, r, [], 1) for c, r in cells])  # from the bottom up: the rows above keep their place

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        editing = self.state() == QAbstractItemView.State.EditingState
        if e.matches(QKeySequence.StandardKey.Paste) and not editing:
            self.paste()
        elif e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not editing:
            self.clear_cells()
        else:
            super().keyPressEvent(e)


# ---------------------------------------------------------------- Verificação


def issue_text(issue: ap.Issue) -> str:
    text = tr(issue.message, **dict(issue.args)) if issue.message.startswith("ap.issue.") else issue.message
    return f"{issue.pointer}: {text}" if issue.pointer else text[:1].upper() + text[1:]


class ChecksPanel(Retranslatable, QWidget):
    """The number of cases, the problems and the file as it will be written."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.cases = QLabel(objectName="sectionTitle")
        self.issues = QListWidget()
        self.issues.setWordWrap(True)
        self.issues.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview = QPlainTextEdit(readOnly=True)
        self.preview.setFont(mono_font())
        self.preview_label = QLabel(objectName="muted")
        lay.addWidget(self.cases)
        lay.addWidget(self.issues, 1)
        lay.addWidget(self.preview_label)
        lay.addWidget(self.preview, 2)
        self.retranslate()

    def fill(self, data: dict[str, Any], count: ap.Count, issues: list[ap.Issue]) -> None:
        if count.mismatch:
            self.cases.setText(tr("ap.cases.mismatch"))
        else:
            self.cases.setText(tr("ap.cases", cases=f"{count.cases:,}".replace(",", "\u202f"), sweeps=count.sweeps))
        self.issues.clear()
        for issue in issues:
            self.issues.addItem(QListWidgetItem(icons.icon(issue.severity, issue.severity), issue_text(issue)))
        if not issues:
            self.issues.addItem(QListWidgetItem(icons.icon("success", "success"), tr("ap.noIssues")))
        self.preview.setPlainText(ap.dumps(data))

    def retranslate(self) -> None:
        self.preview_label.setText(tr("ap.preview"))
