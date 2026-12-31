"""Edição › full contextual help.

A documentation table generated from the local canonical schema (property,
type, required, options, default, description, unit). The selected property
is highlighted and scrolled to inside the panel; the raw schema JSON is never
shown.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView, QVBoxLayout, QWidget

from ..live import Retranslatable, say
from ...core import jsonpointer as jp
from ...core.i18n import tr
from ...core.presentation import format_cell
from ..theme import tokens
from ..components.search_field import SearchField
from ..table_tools import TableTools
from ..widgets import Panel


@dataclass
class HelpRow:
    path: str
    type: str
    required: bool
    options: str
    default: str
    description: str
    unit: str


def _type_text(sub: dict) -> str:
    t = sub.get("type")
    if isinstance(t, list):
        return " | ".join(map(str, t))
    if isinstance(t, str):
        if t == "array" and isinstance(sub.get("items"), dict):
            inner = sub["items"].get("type")
            return f"array<{inner}>" if isinstance(inner, str) else "array"
        return t
    return "object" if "properties" in sub else ""


def schema_rows(schema: dict) -> list[HelpRow]:
    rows: list[HelpRow] = []

    def visit(node: dict, prefix: str, depth: int) -> None:
        if depth > 12 or not isinstance(node, dict):
            return
        props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
        required = node.get("required") if isinstance(node.get("required"), list) else []
        for key, sub in props.items():
            if not isinstance(sub, dict):
                continue
            path = f"{prefix}.{key}" if prefix else key
            items = sub.get("items")
            enum = sub.get("enum")
            unit = sub.get("unit") or (items.get("unit") if isinstance(items, dict) else None)  # a list's: its items'
            options = " ".join(format_cell(v) or '""' for v in enum) if isinstance(enum, list) else ""
            rows.append(HelpRow(
                path, _type_text(sub), key in required, options,
                format_cell(sub["default"]) if "default" in sub else "",
                sub.get("description", "") if isinstance(sub.get("description"), str) else "",
                unit if isinstance(unit, str) else ""))
            visit(sub, path, depth + 1)
            if isinstance(items, dict):
                visit(items, path + "[]", depth + 1)

    visit(schema, "", 0)
    return rows


def pointer_to_path(pointer: str) -> str:
    out = ""
    for token in jp.split(pointer):
        if jp.array_index(token) is not None:
            out += "[]"
        else:
            out = f"{out}.{token}" if out else token
    return out


COLUMNS = ("help.col.property", "help.col.type", "help.col.required", "help.col.options",
           "help.col.default", "help.col.description", "help.col.unit")


class HelpModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[HelpRow] = []
        self.current = -1
        self.compact = False

    def set_rows(self, rows: list[HelpRow]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.current = -1
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(COLUMNS[section])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        if role == Qt.ToolTipRole and self.compact:
            return self.row_tooltip(r)
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            values = (r.path, r.type, tr("help.yes") if r.required else "", r.options, r.default, r.description,
                      r.unit)
            return values[index.column()]
        if role == Qt.BackgroundRole and index.row() == self.current:
            c = QColor(tokens().accent)
            c.setAlpha(60)
            return c
        return None

    @staticmethod
    def row_tooltip(r: HelpRow) -> str:
        parts = [f"<b>{html.escape(r.path)}</b>"]
        for key, value in (("help.col.type", r.type), ("help.col.unit", r.unit), ("help.col.default", r.default),
                           ("help.col.options", r.options)):
            if value:
                parts.append(f"{html.escape(tr(key))}: {html.escape(value)}")
        if r.required:
            parts.append(html.escape(tr("help.col.required")))
        if r.description:
            parts.append(f"<p style='max-width:420px'>{html.escape(r.description)}</p>")
        return "<qt>" + "<br>".join(parts) + "</qt>"

    def mark(self, row: int) -> None:
        old, self.current = self.current, row
        for r in (old, row):
            if r >= 0:
                self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLUMNS) - 1))


COMPACT_COLUMNS = (0, 1, 6, 4, 5)  # property, type, unit, default, description; the rest in the tooltip


class FullHelpPanel(Retranslatable, Panel):
    """The schema documentation table. ``compact`` keeps property/type/unit for a narrow side panel."""

    def __init__(self, controller, parent: QWidget | None = None, compact: bool = False):
        super().__init__(tr("help.full.title"), parent)
        self.controller = controller
        self._schema_id = None
        self.compact = compact
        self.model = HelpModel(self)
        self.model.compact = compact
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 8, 8, 8)
        self.filter = SearchField(tr("help.full.filter"))
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        lay.addWidget(self.filter)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setWordWrap(True)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.verticalHeader().hide()
        hh = self.view.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate((260, 110, 70, 150, 90, 520, 80)):
            hh.resizeSection(col, width)
        hh.setStretchLastSection(True)
        if compact:
            self.header.hide()
            lay.setContentsMargins(0, 8, 0, 0)
            self.view.setWordWrap(False)
            for visual, col in enumerate(COMPACT_COLUMNS):  # description last, so it takes the free width
                hh.moveSection(hh.visualIndex(col), visual)
            for col, width in ((0, 220), (1, 70), (6, 60), (4, 80)):
                hh.resizeSection(col, width)
        say(self.view, setAccessibleName="help.full.title")
        hidden = tuple(c for c in range(len(COLUMNS)) if c not in COMPACT_COLUMNS) if compact else ()
        self.tools = TableTools(self.view, "help.compact" if compact else "help", default_hidden=hidden)
        lay.addWidget(self.view, 1)
        self.body_layout.addWidget(content)
        controller.helpChanged.connect(self.show_pointer)
        controller.pathChanged.connect(self._reload)
        controller.changed.connect(self._reload)
        self._reload()

    def retranslate(self) -> None:
        self.set_title(tr("help.full.title"))
        self.filter.set_placeholder(tr("help.full.filter"))
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(COLUMNS) - 1)

    def _reload(self) -> None:
        schema = self.controller.schema
        if schema is None:
            if self._schema_id is not None:
                self.model.set_rows([])
                self._schema_id = None
            return
        if id(schema) != self._schema_id:
            self._schema_id = id(schema)
            self.model.set_rows(schema_rows(schema.schema))
            if not self.compact:
                self.view.resizeRowsToContents()
        self.show_pointer(self.controller.help_pointer)

    def show_pointer(self, pointer: str) -> None:
        path = pointer_to_path(pointer)
        row = next((i for i, r in enumerate(self.model.rows) if r.path == path), -1)
        self.model.mark(row)
        if row >= 0:
            idx = self.proxy.mapFromSource(self.model.index(row, 0))
            if idx.isValid():
                self.view.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)  # scrolls inside the panel only
