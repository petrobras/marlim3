"""Modelos › Fluidos: the model's fluids in three panes (rules in ``core/fluids.py``).

* **Fluidos** (main): one row per fluid object (each production fluid, the complementary fluid, the
  gas), one column per key; cells are edited in place (a key the object does not have yet shows its
  default, greyed, and is added when written). A row's button opens the fluid in Tabela.
* **Opções de fluido**: the fluid options of ``configuracaoInicial``, the PVT file first.
* **Usos**: where the model uses each fluid; a row selects that object, a double click opens it in
  Tabela. The uses of the fluid selected in Fluidos are highlighted.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QItemSelectionModel, QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QScrollArea, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, UnitAware
from ...core import fluids as fl
from ...core import jsonpointer as jp
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.model import as_dict
from ...core.presentation import format_cell
from .. import icons
from ..cell_paste import CellPaste
from ..problems import schema_problems
from ..theme import tokens
from ..table_tools import TableTools
from ..widgets import (LazyRefresh, PaneSplitter, Panel, context_menu, engine_unit, icon_button, shown_value,
                       typed_value)

POINTER = Qt.ItemDataRole.UserRole
FIRST_KEYS = ("id", "rotulo", "ativo")
KIND_KEYS = {fl.PRODUCTION: "fluids.kind.production", fl.COMPLEMENTARY: "fluids.kind.complementary",
             fl.GAS: "fluids.kind.gas"}


def _usable(controller) -> dict | None:
    if not controller.has_document or not controller.doc.visual_ok:
        return None
    value = controller.model  # an English document is read with Portuguese keys; writes are mapped back
    return value if isinstance(value, dict) else None


def _fluid_name(f: fl.Fluid | None, pointer: str | None = None) -> str:
    if f is None:
        return jp.display(pointer) if pointer else "—"
    name = tr(KIND_KEYS[f.kind])
    if f.kind == fl.PRODUCTION:
        name += f" {format_cell(f.id)}" if f.id is not None else ""
    return name + (f" · {f.label}" if f.label else "")


def _open_button(pointer: str, open_table) -> QToolButton:
    b = QToolButton(objectName="rowAction")
    b.setIcon(icons.icon("table", "text", active="accent"))
    b.setIconSize(QSize(20, 20))
    b.setAutoRaise(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip(tr("sections.openTable"))
    b.setAccessibleName(tr("sections.openTable"))
    b.clicked.connect(lambda: open_table(pointer))
    return b


# ---------------------------------------------------------------- Fluidos (main pane)


class FluidTable(QTableWidget):
    """One row per fluid, one column per key; edits go straight to the model."""

    FIXED = 3  # open button, kind, uses

    def __init__(self, controller, open_table, parent: QWidget | None = None):
        super().__init__(0, self.FIXED, parent)
        self.controller, self.open_table = controller, open_table
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)  # to paste a value in several fluids
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.fluids: list[fl.Fluid] = []
        self.keys: list[str] = []
        self._filling = False
        self.itemChanged.connect(self._edited)
        self.tools = TableTools(self, "fluids", fixed=(0,))
        CellPaste(self, self._put, self.tools)
        context_menu(self, self.build_menu)

    def fill(self, value: dict | None, uses: list[fl.Use]) -> None:
        current, column = self.current_pointer(), self.currentColumn()
        self._filling = True
        self.fluids = fl.fluids(value) if value is not None else []
        keys: list[str] = [k for k in FIRST_KEYS if any(k in f.value for f in self.fluids)]
        for f in self.fluids:
            keys += [k for k in f.value if k not in keys]
        self.keys = keys
        self.setColumnCount(self.FIXED + len(keys))
        heads, owners = [], []
        for key in keys:  # the unit each column is shown in: from a fluid that has the key (complementary
            # fluids have keys production fluids lack, and the other way round)
            owner = next((f for f in self.fluids if key in f.value), self.fluids[0] if self.fluids else None)
            owners.append(owner)
            unit = engine_unit(self.controller, jp.child(owner.pointer, key)) if owner is not None else None
            heads.append(us.titled(key, unit))
        self.setHorizontalHeaderLabels(["", tr("fluids.col.kind"), tr("fluids.col.uses")] + heads)
        self.horizontalHeader().resizeSection(0, 36)
        for c, (key, owner) in enumerate(zip(keys, owners), self.FIXED):
            header = self.horizontalHeaderItem(c)
            if header is not None and owner is not None:
                h = self.controller.help_for(jp.child(owner.pointer, key))
                header.setToolTip(h.description or key if h is not None else key)
        self.setRowCount(len(self.fluids))
        for r, f in enumerate(self.fluids):
            self._fill_row(r, f, uses)
        self._filling = False
        rows = [r for r, f in enumerate(self.fluids) if f.pointer == current]
        if rows or self.fluids:
            row = rows[0] if rows else 0
            self.selectRow(row)
            self.setCurrentCell(row, min(max(0, column), self.columnCount() - 1),  # where the next paste goes
                                QItemSelectionModel.SelectionFlag.NoUpdate)

    def _fill_row(self, r: int, f: fl.Fluid, uses: list[fl.Use]) -> None:
        fixed = ["", tr(KIND_KEYS[f.kind]), str(fl.use_count(uses, f))]
        tips = ["", tr("fluids.inactive") if not f.active else "", tr("fluids.usesTip")]
        for c, text in enumerate(fixed):
            item = QTableWidgetItem(text)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setData(POINTER, f.pointer)
            item.setToolTip(tips[c])
            self.setItem(r, c, item)
        self.setCellWidget(r, 0, _open_button(f.pointer, self.open_table))
        for c, key in enumerate(self.keys, self.FIXED):
            self.setItem(r, c, self._cell(f, key))

    def _cell(self, f: fl.Fluid, key: str) -> QTableWidgetItem:
        pointer = jp.child(f.pointer, key)
        item = QTableWidgetItem()
        item.setData(POINTER, pointer)
        if key in f.value:
            item.setText(shown_value(self.controller, pointer, f.value[key]))
            if isinstance(f.value[key], (dict, list)) and not _flat_list(f.value[key]):
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)  # nested: edit in Tabela
            return item
        h = self.controller.help_for(pointer)
        if h is not None and h.known:  # the object may have it: its default, greyed; written when edited
            item.setText(shown_value(self.controller, pointer, h.default) if h.has_default else "")
            item.setForeground(self.palette().placeholderText())
            item.setToolTip(tr("fluids.missingKey", key=key))
        else:
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setToolTip(tr("fluids.notApplicable"))
        return item

    def _edited(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() < self.FIXED:
            return
        self._put([(item, item.text())])

    def _put(self, cells: list[tuple[QTableWidgetItem, str]]) -> None:
        """The values typed or pasted, as one undo step."""
        edits = []
        for item, typed in cells:
            pointer = item.data(POINTER)
            text = typed_value(self.controller, pointer, typed) if pointer else None
            if text is None:
                self.controller.changed.emit()  # rejected: the view shows the model again
                return
            edits.append((self.controller.doc_pointer(pointer), text))
        if not self.controller.edit_block(edits):
            self.controller.changed.emit()

    def current_pointer(self) -> str | None:
        r = self.currentRow()
        return self.fluids[r].pointer if 0 <= r < len(self.fluids) else None

    def build_menu(self, pos) -> QMenu | None:
        menu = QMenu(self)
        item = self.itemAt(pos)
        fluid = self.fluids[item.row()] if item is not None and item.row() < len(self.fluids) else None
        if fluid is not None:
            menu.addAction(tr("sections.openTable"), lambda: self.open_table(fluid.pointer))
            menu.addAction(tr("fluids.remove"), lambda: self.controller.remove(fluid.pointer))
            menu.addSeparator()
        menu.addAction(tr("fluids.add"), self.add_production)
        return menu

    def add_production(self) -> bool:
        """A new production fluid: a copy of the selected one (or the first), with a free id and no label."""
        value = _usable(self.controller)
        if value is None:
            return False
        production = [f for f in fl.fluids(value) if f.kind == fl.PRODUCTION]
        current = self.current_pointer()
        base = next((f for f in production if f.pointer == current), production[0] if production else None)
        item: dict[str, Any] = copy.deepcopy(base.value) if base is not None else {}
        item.pop("rotulo", None)
        item["id"] = fl.next_id(value)
        if isinstance(value.get(fl.PRODUCTION), list):
            return self.controller.insert(jp.join([fl.PRODUCTION]), None, item)
        return self.controller.insert("", fl.PRODUCTION, [item])


def _flat_list(v: Any) -> bool:
    return isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v)


# ---------------------------------------------------------------- Opções de fluido


class OptionsForm(QWidget):
    """The fluid options of ``configuracaoInicial`` (``core.fluids.OPTIONS``), one row each."""

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.form = QFormLayout(self)
        self.form.setContentsMargins(12, 8, 12, 12)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.labels: dict[str, QLabel] = {}
        self.fields: dict[str, QWidget] = {}
        self._filling = False
        self._schema: object = None  # the fields follow the schema's types: built (again) when it changes

    def _build(self) -> None:
        schema = getattr(self.controller, "schema", None)
        if self.fields and schema is self._schema:
            return
        self._schema = schema
        while self.form.rowCount():
            self.form.removeRow(0)
        self.labels, self.fields = {}, {}
        for key in fl.OPTIONS:
            label = QLabel(key)
            self.labels[key] = label
            self.fields[key] = self._field(key)
            self.form.addRow(label, self.fields[key])

    @staticmethod
    def pointer(key: str) -> str:
        return jp.join([fl.CONFIG, key])

    def _field(self, key: str) -> QWidget:
        h = self.controller.help_for(self.pointer(key))
        if key == "iniFluidoP":
            combo = QComboBox()
            combo.activated.connect(lambda _i, key=key, w=combo: self._write(key, w.currentData()))
            return combo
        if h is not None and h.type == "boolean":
            box = QCheckBox()
            box.toggled.connect(lambda on, key=key: self._write(key, on))
            return box
        if h is not None and h.enum:
            combo = QComboBox()
            for v in h.enum:
                combo.addItem(format_cell(v), v)
            combo.activated.connect(lambda _i, key=key, w=combo: self._write(key, w.currentData()))
            return combo
        edit = QLineEdit()
        edit.editingFinished.connect(lambda key=key, w=edit: self._text(key, w.text()))
        if key not in fl.FILE_OPTIONS:
            return edit
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(edit, 1)
        browse = icon_button("open-folder", key="fluids.browse")
        browse.clicked.connect(lambda _c=False, key=key: self.browse(key))
        rl.addWidget(browse)
        row.setProperty("edit", edit)
        return row

    def _edit_of(self, key: str) -> QLineEdit | None:
        w = self.fields[key]
        edit = w.property("edit") if not isinstance(w, QLineEdit) else w
        return edit if isinstance(edit, QLineEdit) else None

    def fill(self, value: dict | None) -> None:
        self._build()
        cfg = value.get(fl.CONFIG) if value is not None else None
        self.setEnabled(isinstance(cfg, dict))
        cfg = cfg if isinstance(cfg, dict) else {}
        self._filling = True
        for key in fl.OPTIONS:
            h = self.controller.help_for(self.pointer(key))
            present = key in cfg
            current = cfg[key] if present else (h.default if h is not None and h.has_default else None)
            label = self.labels[key]
            label.setEnabled(True)
            self._show(key, current, present, value)
        self._filling = False
        self.mark()

    def mark(self) -> None:
        """The values the schema rejects in bold red, with the reason in their tooltips (the model still runs);
        the names of those left at their defaults in italic."""
        cfg = as_dict((_usable(self.controller) or {}).get(fl.CONFIG))
        problems = schema_problems(self.controller)
        for key, label in self.labels.items():
            h = self.controller.help_for(self.pointer(key))
            tip = h.description if h is not None and h.description else tr("help.noDescription")
            if key not in cfg:
                tip += "\n\n" + tr("fluids.defaultUsed")
            found = problems.get(self.controller.doc_pointer(self.pointer(key)), [])
            for message in found[:3]:
                tip += "\n\n" + tr("table.problem") + " " + message
            # in the style: with the application's style sheet, the label's own font would not last
            label.setStyleSheet(("" if key in cfg else "font-style: italic;")
                                + (f"font-weight: bold; color: {tokens().status('error')}" if found else ""))
            label.setToolTip(tip)
            self.fields[key].setToolTip(tip)

    def _show(self, key: str, current: Any, present: bool, value: dict | None) -> None:
        w = self.fields[key]
        if isinstance(w, QCheckBox):
            w.setChecked(current is True)
        elif isinstance(w, QComboBox) and key == "iniFluidoP":
            w.clear()
            for f in fl.fluids(value):
                if f.kind == fl.PRODUCTION:
                    w.addItem(_fluid_name(f), f.id)
            index = next((i for i in range(w.count()) if w.itemData(i) == current), -1)
            if index < 0 and current is not None:
                w.addItem(format_cell(current), current)  # an id no fluid has: shown as it is
                index = w.count() - 1
            w.setCurrentIndex(index)
        elif isinstance(w, QComboBox):
            w.setCurrentIndex(w.findData(current))
        else:
            edit = self._edit_of(key)
            if edit is not None:
                edit.setText(format_cell(current) if present and current is not None else "")
                edit.setCursorPosition(0)  # a long file name shows its start
                edit.setPlaceholderText(format_cell(current) if not present and current is not None else "")

    def _write(self, key: str, value: Any) -> None:
        if self._filling or value is None:
            return
        if not self.controller.set_values([(self.pointer(key), value)]):
            self.controller.changed.emit()

    def _text(self, key: str, text: str) -> None:
        if self._filling:
            return
        cfg = (_usable(self.controller) or {}).get(fl.CONFIG)
        cfg = cfg if isinstance(cfg, dict) else {}
        present = key in cfg
        if present and format_cell(cfg[key]) == text:
            return
        if not text.strip():
            if present:
                self.controller.remove(self.pointer(key))
            return
        if not self.controller.edit_text(self.pointer(key), text):
            self.controller.changed.emit()

    def browse(self, key: str) -> None:
        doc = self.controller.doc
        folder = doc.path.parent if doc is not None and doc.path is not None else Path.home()
        filters = tr("fluids.pvtFilter") if key == "pvtsimArq" else tr("fluids.anyFilter")
        path, _ = QFileDialog.getOpenFileName(self, key, str(folder), filters)
        if path:
            self.set_file(key, Path(path))

    def set_file(self, key: str, path: Path) -> None:
        """The engine reads these names relative to the model's folder: written relative to it."""
        doc = self.controller.doc
        folder = doc.path.parent if doc is not None and doc.path is not None else None
        try:
            name = os.path.relpath(path, folder) if folder is not None else str(path)
        except ValueError:  # another drive (Windows)
            name = str(path)
        self._write(key, name.replace(os.sep, "/"))


# ---------------------------------------------------------------- Usos


class UsageTable(QTableWidget):
    COLUMNS = ("fluids.col.fluid", "fluids.col.object", "fluids.col.key", "fluids.col.state")

    def __init__(self, controller, open_table, parent: QWidget | None = None):
        super().__init__(0, len(self.COLUMNS), parent)
        self.controller, self.open_table = controller, open_table
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self.uses: list[fl.Use] = []
        self.cellClicked.connect(lambda r, _c: self._select(r))
        self.cellDoubleClicked.connect(lambda r, _c: self._open(r))
        self.tools = TableTools(self, "fluidUses")

    def fill(self, value: dict | None, uses: list[fl.Use], highlight: str | None) -> None:
        self.setHorizontalHeaderLabels([tr(k) for k in self.COLUMNS])
        self.uses = uses
        by_pointer = {f.pointer: f for f in fl.fluids(value)} if value is not None else {}
        self.setRowCount(len(uses))
        bold = QFont(self.font())
        bold.setBold(True)
        for r, u in enumerate(uses):
            fluid = by_pointer.get(u.fluid) if u.fluid else None
            name = _fluid_name(fluid, u.fluid) if fluid is not None else tr("fluids.dangling", id=format_cell(u.ref))
            node: Any = value or {}
            for token in jp.split(u.key):
                node = node.get(token) if isinstance(node, dict) else (
                    node[int(token)] if isinstance(node, list) and token.isdigit() and int(token) < len(node) else None)
            state = tr("fluids.state.dangling") if u.fluid is None else (
                tr("fluids.state.inactive") if not u.active else tr("fluids.state.used"))
            cells = [name, jp.display(u.owner), f"{jp.leaf(u.key)} = {format_cell(node)}", state]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(POINTER, u.owner)
                tip = tr(u.note) if u.note else ""
                if u.fluid is None:
                    tip = tr("fluids.danglingTip", id=format_cell(u.ref))
                elif not u.active:
                    item.setForeground(self.palette().placeholderText())
                if highlight is not None and u.fluid == highlight:
                    item.setFont(bold)
                item.setToolTip(tip)
                self.setItem(r, c, item)
            if u.fluid is None:
                warn = self.item(r, 3)
                if warn is not None:
                    warn.setIcon(icons.icon("warning", "warning"))

    def _select(self, row: int) -> None:
        if 0 <= row < len(self.uses):
            self.controller.select(self.uses[row].key, reveal=True)

    def _open(self, row: int) -> None:
        if 0 <= row < len(self.uses):
            self.open_table(self.uses[row].owner)


# ---------------------------------------------------------------- the view


class FluidsView(Retranslatable, UnitAware, LazyRefresh, QWidget):
    """Fluidos | Opções de fluido, over Usos; every pane hides and comes back (▥)."""

    def __init__(self, controller, open_table, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.table = FluidTable(controller, open_table)
        self.form = OptionsForm(controller)
        self.usage = UsageTable(controller, open_table)
        self.fluids_panel = Panel(tr("fluids.title"))
        self.add_btn = icon_button("add", tr("fluids.add"))
        self.add_btn.clicked.connect(self.table.add_production)
        self.fluids_panel.add_action(self.add_btn)
        self.fluids_panel.body_layout.addWidget(self.table)
        self.options_panel = Panel(tr("fluids.options"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.form)
        self.options_panel.body_layout.addWidget(scroll)
        self.options_panel.setMinimumWidth(300)
        self.usage_panel = Panel(tr("fluids.usage"))
        self.usage_panel.body_layout.addWidget(self.usage)
        self.main = PaneSplitter(Qt.Orientation.Vertical)  # Fluidos over Usos
        self.main.add_pane("fluids", self.fluids_panel, 3, scroll=False)
        self.main.add_pane("usage", self.usage_panel, 2, scroll=False)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)  # … beside Opções de fluido
        self.split.addWidget(self.main)
        self.split.add_pane("options", self.options_panel, 0)
        self.split.setStretchFactor(0, 1)
        self.message = QLabel(objectName="muted")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.message)
        lay.addWidget(self.split, 1)
        self.table.currentCellChanged.connect(lambda *_a: self._highlight())
        controller.changed.connect(self.request_refresh)
        controller.checked.connect(self.form.mark)  # only the marks: a value may be being typed
        self.request_refresh()

    def apply_units(self) -> None:
        self.request_refresh()

    def retranslate(self) -> None:
        self.fluids_panel.set_title(tr("fluids.title"))
        self.options_panel.set_title(tr("fluids.options"))
        self.usage_panel.set_title(tr("fluids.usage"))
        self.add_btn.setToolTip(tr("fluids.add"))
        self.add_btn.setAccessibleName(tr("fluids.add"))
        for sp in (self.main, self.split):
            sp.refresh_labels()
        self.refresh()

    def refresh(self) -> None:
        value = _usable(self.controller)
        self.message.setText("" if value is not None else tr("fluids.unavailable"))
        self.message.setVisible(value is None)
        self.add_btn.setEnabled(value is not None)
        uses = fl.uses(value) if value is not None else []
        self.table.fill(value, uses)
        self.form.fill(value)
        self.usage.fill(value, uses, self.table.current_pointer())

    def _highlight(self) -> None:
        value = _usable(self.controller)
        if value is not None:
            self.usage.fill(value, self.usage.uses, self.table.current_pointer())
