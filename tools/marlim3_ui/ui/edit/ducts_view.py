"""Dutos: the ducts of the production line (or of the service line) as a table, beside Tramo's XY.

A row over the table, as wide as it, holds the start of the line shown (``xProdInicio``/``yProdInicio`` or
``xServInicio``/``yServInicio``, editable with ``modoXY``, the only mode that reads them) and, on the
service line, *Service line on* (``linhaGas``).

The table is Edição's (``TablePanel``) on ``dutosProducao`` / ``dutosServico``, with two changes:

* a read-only **length** column after the coordinates (``xCoor``/``yCoor``) or the angle: the length the
  XY draws, from the coordinates (``modoXY``) or the sum of the discretization's cells;
* **Expand nested objects** opens ``condicoesIniciais`` into one column per member and ``discretizacao``
  into one column per field (``nCelulas``, ``comprimento``), each cell the list of its groups' values.

A right click on cells of temperature or speed also offers the profiles saved in Biblioteca: the ducts selected take
their values, by elevation.

Edits go to the document as in Tabela, so the XY beside the table follows them as they are made.
"""

from __future__ import annotations

import html
import json
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMenu, QSplitter, QToolButton, QVBoxLayout, QWidget

from ..live import Retranslatable, UnitAware
from ...app.services import services
from ...core import geometry, library
from ...core import jsonpointer as jp
from ...core import steady as st
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.jsondoc import Node
from ...core.presentation import format_cell
from .. import controller as controller_mod
from .. import icons
from ..calculated import library_folder
from ..cell_paste import selected_cells
from ..components.segmented import SegmentedControl
from ..overview.table_view import PAGE_SIZE, Layout, TableModel, TablePanel, build_layout
from ..theme import tokens
from ..widgets import FlowLayout, help_tooltip
from .steady_view import NumberField, model_of, shown_unit, write

LINES = {geometry.PRODUCTION: "dutosProducao", geometry.SERVICE: "dutosServico"}
LENGTH = "\0length"  # the first key of the computed length column's path
GROUP = "\0group"  # (GROUP, discretizacao's key, field): one field of every discretization group
NESTED = "condicoesIniciais"
GROUPS = "discretizacao"
AFTER = ("xCoor", "yCoor", "angulo")  # the length column follows the last of these
LENGTH_UNIT = "m"


def line_of(pointer: str) -> tuple[str, int] | None:
    """(line, row) of a duct's pointer, or of a pointer inside one (Portuguese keys)."""
    tokens = jp.split(pointer) if pointer.startswith("/") else []
    for line, key in LINES.items():
        if len(tokens) >= 2 and tokens[0] == key and tokens[1].isdigit():
            return line, int(tokens[1])
    return None


def _lengths(ctl, line: str) -> dict[str, float]:
    """Each drawn duct's length by its Portuguese pointer, once per parse."""
    def compute(_doc) -> dict[str, float]:
        built = controller_mod.line(ctl, line)
        return {seg.pointer: seg.length for seg in built.segments}
    return controller_mod.cached(ctl, "lengths:" + line, compute) or {}


class DuctsModel(TableModel):
    """Tabela's model of a list of ducts, with the length column and, expanded, the nested columns."""

    expanded = False
    line = geometry.PRODUCTION

    def build(self, node: Node | None, pointer: str) -> Layout:
        lay = build_layout(node, pointer)
        if lay.mode != "objects":
            return lay
        pt = {key: jp.leaf(self.controller.model_pointer(jp.join([*jp.split(pointer), 0, key])))
              for key in lay.columns}
        rows = [r for r in lay.rows if isinstance(r, Node)]
        paths: list[tuple[str, ...]] = []
        for key in lay.columns:
            paths += self._expand(key, pt[key], rows) if self.expanded else [(key,)]
        after = [i for i, p in enumerate(paths) if len(p) == 1 and pt.get(p[0]) in AFTER]
        at = after[-1] + 1 if after else next((i + 1 for i, p in enumerate(paths) if pt.get(p[0]) == "id"), 0)
        paths.insert(at, (LENGTH,))
        lay.paths = paths
        lay.columns = [self._label(p) for p in paths]
        return lay

    @staticmethod
    def _expand(key: str, pt_key: str, rows: list[Node]) -> list[tuple[str, ...]]:
        """The columns of ``key``: its members (``condicoesIniciais``), its groups' fields (``discretizacao``),
        or itself."""
        names: dict[str, None] = {}
        for row in rows:
            child = row.child(key)
            if pt_key == NESTED and child is not None and child.kind == "object":
                names.update((m.key, None) for m in child.members or [])
            if pt_key == GROUPS and child is not None and child.kind == "array":
                for group in child.items or []:
                    names.update((m.key, None) for m in group.members or [] if group.kind == "object")
        if not names:
            return [(key,)]
        return [(key, n) if pt_key == NESTED else (GROUP, key, n) for n in names]

    @staticmethod
    def _label(path: tuple[str, ...]) -> str:
        if path[0] == LENGTH:
            return tr("ducts.length")
        return path[-1]

    def kind(self, col: int) -> str:
        path = self.column_path(col) if self.layout.mode == "objects" else ()
        return {LENGTH: "length", GROUP: "group"}.get(path[0] if path else "", "plain")

    # ---- the computed and the group columns

    def _groups(self, row: int, col: int) -> tuple[str, str, list[Node]]:
        """(discretizacao's pointer, the field, its groups) of a group cell."""
        _g, key, name = self.column_path(col)
        ptr = jp.child(jp.child(self.layout.base, self.absolute_row(row)), key)
        node = self.controller.doc.node(ptr) if self.controller.doc is not None else None
        items = [g for g in (node.items or []) if g.kind == "object"] if node is not None and node.kind == "array" \
            else []
        return ptr, name, items

    def _group_values(self, row: int, col: int) -> list:
        _ptr, name, items = self._groups(row, col)
        return [field.to_python() if (field := g.child(name)) is not None else None for g in items]

    def _group_pointers(self, row: int, col: int) -> list[str]:
        ptr, name, items = self._groups(row, col)
        return [jp.child(jp.child(ptr, i), name) for i in range(len(items))]

    def pointer_at(self, row: int, col: int) -> str | None:
        kind = self.kind(col)
        if kind == "length":
            return None
        if kind == "group":
            return self._groups(row, col)[0]  # its help is discretizacao's
        return super().pointer_at(row, col)

    def node_at(self, row: int, col: int) -> Node | None:
        return super().node_at(row, col) if self.kind(col) == "plain" else None

    def is_value_editable(self, row: int, col: int) -> bool:
        kind = self.kind(col)
        if kind == "length":
            return False
        if kind == "group":
            return bool(self._groups(row, col)[2])
        return super().is_value_editable(row, col)

    def is_invalid(self, row: int, col: int) -> bool:
        if self.kind(col) == "group":
            return any(self.problems(p) for p in self._group_pointers(row, col))
        return self.kind(col) == "plain" and super().is_invalid(row, col)

    def length(self, row: int) -> float | None:
        ptr = self.controller.model_pointer(jp.child(self.layout.base, self.absolute_row(row)))
        return _lengths(self.controller, self.line).get(ptr)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802 - Qt API
        if orientation == Qt.Horizontal and self.layout.mode == "objects" and section < len(self.layout.columns):
            kind = self.kind(section)
            if kind == "length" and role == Qt.DisplayRole:
                return us.titled(tr("ducts.length"), LENGTH_UNIT, "comprimento")
            if kind == "length" and role == Qt.ToolTipRole:
                return tr("ducts.length.tip")
            if kind == "group" and role == Qt.DisplayRole:
                name = self.column_path(section)[2]
                ptr = jp.join([*jp.split(self.layout.base), 0, self.column_path(section)[1], 0, name])
                unit = self.unit_of(ptr)[0]
                return us.titled(name, unit)
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.kind(index.column()) == "plain":
            return super().data(index, role)
        r, c = index.row(), index.column()
        text_roles = (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.AccessibleTextRole)
        if self.kind(c) == "length":
            if role in text_roles:
                length = self.length(r)
                return "—" if length is None else us.display_text(us.tidy(length), LENGTH_UNIT, "comprimento")
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor(tokens().muted)  # computed, not typed
            if role == Qt.ItemDataRole.ToolTipRole:
                return tr("ducts.length.tip")
            return None
        if role in text_roles:
            ptrs = self._group_pointers(r, c)
            unit = self.unit_of(ptrs[0])[0] if ptrs else None
            values = self._group_values(r, c)
            name = self.column_path(c)[2]
            return us.display_text(values, unit, name) if unit else format_cell(values)
        if role == Qt.ItemDataRole.ToolTipRole:
            problems = [m for p in self._group_pointers(r, c) for m in self.problems(p)]
            return "<br><br>".join(html.escape(t) for t in (tr("ducts.group.tip"), *problems[:3]))
        if role == Qt.ItemDataRole.FontRole:
            return self.cell_font(r, c)
        if role == Qt.ItemDataRole.ForegroundRole and self.is_invalid(r, c):
            return QColor(tokens().status("error"))
        if role == Qt.ItemDataRole.DecorationRole and self.is_invalid(r, c):
            return icons.status_icon("warning")
        return None

    def cell_edits(self, row: int, col: int, text: str) -> list[tuple[str, str]]:
        if self.kind(col) != "group":
            return super().cell_edits(row, col, text)
        ptrs = self._group_pointers(row, col)
        name = self.column_path(col)[2]
        unit = self.unit_of(ptrs[0])[0] if ptrs else None
        engine = us.engine_text(text, unit, name, previous=self._group_values(row, col)) if unit else text
        try:
            values = json.loads("[" + engine.strip() + "]")
        except ValueError:
            values = None
        if not isinstance(values, list) or len(values) != len(ptrs):
            raise ValueError(tr("ducts.group.count", key=name, count=len(ptrs)))
        return [(p, format_cell(v)) for p, v in zip(ptrs, values)]


class DuctsTable(TablePanel):
    """Edição's table, always on the ducts of one line; the selection elsewhere picks its row."""

    model_class = DuctsModel
    model: DuctsModel

    def __init__(self, controller, parent: QWidget | None = None):
        self.line = geometry.PRODUCTION
        self.open_table = None  # callable(pointer): a nested object opens in Tabela
        super().__init__(controller, parent, compact_help=True)
        self.up_btn.hide()

    def base_pointer(self) -> str:
        return self.controller.doc_pointer("/" + LINES[self.line])

    def refresh(self, keep_page: bool = False) -> None:
        self.model.line = self.line
        super().refresh(keep_page)
        self.up_btn.hide()
        self.crumb.hide()
        self.path_label.hide()
        self.set_title(tr("ducts.title." + self.line))

    def retranslate(self) -> None:
        super().retranslate()
        self.set_title(tr("ducts.title." + self.line))

    def selection_changed(self, pointer: str, _reveal: bool) -> None:
        """A duct selected elsewhere (the XY, the tree) becomes the current row; the table stays as it is."""
        found = line_of(self.controller.model_pointer(pointer))
        if found is None or found[0] != self.line:
            return
        row = found[1]
        if row // PAGE_SIZE != self.model.page:
            self.model.set_page(row // PAGE_SIZE)
            self.refresh(keep_page=True)
        local = row - self.model.page * PAGE_SIZE
        if 0 <= local < self.model.rowCount():
            col = max(0, self.view.currentIndex().column())
            self.view.setCurrentIndex(self.model.index(local, col))

    # ---- the temperatures and speeds of the library

    def _library_cells(self) -> dict[str, set[str]]:
        """The ducts selected in a column of temperatures or speeds, by the key of ``condicoesIniciais`` it shows. In
        the column of the whole object, every one of them."""
        found: dict[str, set[str]] = {}
        for r, c in selected_cells(self.view):
            path = jp.split(self.controller.model_pointer(self.model.pointer_at(r, c) or ""))
            if len(path) not in (3, 4) or path[2] != library.CI:
                continue
            for kind in library.APPLIED:
                for key in library.KINDS[kind].fields:
                    if len(path) == 3 or path[3] == key:
                        found.setdefault(key, set()).add(jp.join(path[:2]))
        return found

    def build_context_menu(self, pos) -> QMenu:
        """Tabela's, with what the saved profiles of Biblioteca give the cells selected."""
        menu = super().build_context_menu(pos)
        cells = self._library_cells()
        before = next((a for a in menu.actions() if a.isSeparator()), None)
        for kind in library.APPLIED:
            files = library.profile_files(library_folder(), kind) if cells else []
            for key in (k for k in library.KINDS[kind].fields if k in cells):
                sub = QMenu(tr(f"ducts.library.{kind}", key=key), menu)
                for path in files:
                    self._menu_action(sub, path.stem, partial(self.paste_profile, path, key, cells[key]))
                if not files:
                    sub.addAction(tr("ducts.library.none")).setEnabled(False)
                if before is not None:
                    menu.insertMenu(before, sub)
                else:
                    menu.addMenu(sub)
        return menu

    def paste_profile(self, path: Path, key: str, ducts: set[str], *_checked) -> bool:
        """The values of the profile at ``path`` into ``key`` of ``ducts``, by their elevation: one step to undo."""
        model = model_of(self.controller)
        try:
            profile = library.load_profile(path)
        except (OSError, ValueError) as e:
            self.controller.error.emit(tr("lib.err.read", error=e))
            return False
        plans = library.plan(model, profile, only=ducts)
        if not plans:
            self.controller.error.emit(tr("lib.err.noDucts"))
            return False
        done = write(self.controller, library.changes(model, plans, key))
        services().notice.emit(tr("lib.applied", ducts=len(plans), field=key) if done else tr("lib.nothing"))
        return done

    def _double_clicked(self, index) -> None:
        node = self.model.node_at(index.row(), index.column())
        nested = node is not None and (node.kind == "object" or (
            node.kind == "array" and any(i.kind == "object" for i in node.items or [])))
        if nested and self.open_table is not None:
            self.open_table(node.pointer)  # an object inside a duct: Tabela, at that object


def _cell(*widgets: QWidget, after: int = 0) -> QWidget:
    """``widgets`` side by side, kept together when their row wraps; ``after``: a gap to the right of them."""
    cell = QWidget()
    lay = QHBoxLayout(cell)
    lay.setContentsMargins(0, 0, after, 0)
    lay.setSpacing(6)
    for w in widgets:
        lay.addWidget(w)
    return cell


class LineStart(Retranslatable, UnitAware, QWidget):
    """The row over the table: *Service line on* (``linhaGas``, on the service line only) and the start of
    the line shown, disabled unless the geometry comes from XY coordinates (``modoXY``). In a narrow pane it goes on
    in a second row."""

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.line = geometry.PRODUCTION
        self.labelled: object = None  # the schema the labels were written with (its units and help)
        self.service = QCheckBox()
        self.service.clicked.connect(self._service)
        self.service_box = _cell(self.service, after=10)  # hidden with the gap after it
        self.start_label = QLabel()
        self.labels: dict[str, QLabel] = {}
        self.fields: dict[str, NumberField] = {}
        self.cells: dict[str, QWidget] = {}
        row = FlowLayout(spacing=12)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.service_box)
        row.addWidget(_cell(self.start_label))
        for keys in st.START.values():
            for key in keys:
                self.labels[key], self.fields[key] = QLabel(), NumberField(docs, st.setting_pointer(key))
                self.fields[key].setMaximumWidth(120)
                self.cells[key] = _cell(self.labels[key], self.fields[key])
                row.addWidget(self.cells[key])
        self.hint = QLabel(objectName="muted", wordWrap=True)  # wraps rather than widen a narrow window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addLayout(row)
        lay.addWidget(self.hint)
        docs.changed.connect(self.refresh)
        self.retranslate()
        self.refresh()  # built when Dutos is first shown, the model already open

    def set_line(self, line: str) -> None:
        self.line = line
        self.refresh()

    def _service(self, on: bool) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, st.set_changes(model, st.setting_pointer(st.SERVICE_LINE), on))

    def refresh(self) -> None:
        model = model_of(self.docs)
        self.setEnabled(model is not None)
        if model is None:
            return
        if self.docs.schema is not self.labelled:
            self.retranslate()
        xy = st.value(model, st.setting_pointer(st.XY_MODE)) is True
        self.service.setChecked(st.value(model, st.setting_pointer(st.SERVICE_LINE)) is True)
        self.service_box.setVisible(self.line == geometry.SERVICE)
        for key, field in self.fields.items():
            shown = key in st.START[self.line]
            field.show_value(st.value(model, st.setting_pointer(key)))
            self.cells[key].setVisible(shown)
            self.cells[key].setEnabled(xy)
        self.start_label.setEnabled(xy)
        self.hint.setVisible(not xy)

    def apply_units(self) -> None:
        self.labelled = None  # labels and values in the units now shown
        self.refresh()

    def retranslate(self) -> None:
        self.labelled = self.docs.schema
        pointer = st.setting_pointer(st.SERVICE_LINE)
        self.service.setText(tr("ducts.serviceOn"))
        self.service.setToolTip(help_tooltip(self.docs.help_for(pointer), pointer))
        self.start_label.setText(tr("ducts.start"))
        self.hint.setText(tr("ducts.start.xyOnly"))
        for key, field in self.fields.items():
            pointer = st.setting_pointer(key)
            unit, axis = shown_unit(self.docs, pointer), key[0]  # x or y
            self.labels[key].setText(f"{axis} ({unit})" if unit else axis)
            help_ = self.docs.help_for(pointer)
            tip = help_tooltip(help_, pointer)
            self.labels[key].setToolTip(tip)
            field.setToolTip(tip)
            field.setAccessibleName(f"{tr('ducts.start')} {axis}")
            field.setPlaceholderText(help_.default_text or "" if help_ is not None else "")  # its default, greyed


class DuctsView(Retranslatable, QWidget):
    """Dutos: the line switch and the expand button, then the line's start (``LineStart``) over the table │
    ``slot`` (Tramo's XY, moved here)."""

    def __init__(self, docs, open_table, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        self.lines = SegmentedControl(((geometry.PRODUCTION, tr("ducts.production")),
                                       (geometry.SERVICE, tr("ducts.service"))), geometry.PRODUCTION,
                                      accessible=tr("ducts.line"))
        self.lines.changed.connect(self.set_line)
        self.expand = QToolButton()
        self.expand.setObjectName("segment")
        self.expand.setCheckable(True)
        self.expand.setProperty("position", "only")
        self.expand.setIcon(icons.icon("table", "muted", active="text"))
        self.expand.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.expand.toggled.connect(self.set_expanded)
        self.note = QLabel()
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        bar.addWidget(self.lines)
        bar.addSpacing(12)
        bar.addWidget(self.expand)
        bar.addSpacing(12)
        bar.addWidget(self.note, 1)
        lay.addLayout(bar)
        self.start = LineStart(docs)
        self.table = DuctsTable(docs)
        self.table.open_table = open_table
        self.left = QWidget()  # the start belongs to the table: not over the XY
        self.left.setMinimumWidth(320)
        left = QVBoxLayout(self.left)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        left.addWidget(self.start)
        left.addWidget(self.table, 1)
        self.slot = QWidget()
        self.slot_layout = QVBoxLayout(self.slot)
        self.slot_layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(6)
        self.split.addWidget(self.left)
        self.split.addWidget(self.slot)
        self.split.setCollapsible(0, False)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        lay.addWidget(self.split, 1)
        docs.changed.connect(self._note)
        self.retranslate()

    def retranslate(self) -> None:
        self.lines.set_text(geometry.PRODUCTION, tr("ducts.production"))
        self.lines.set_text(geometry.SERVICE, tr("ducts.service"))
        self.lines.setAccessibleName(tr("ducts.line"))
        self.expand.setText(tr("ducts.expand"))
        self.expand.setToolTip(tr("ducts.expand.tip"))
        self.expand.setAccessibleName(tr("ducts.expand"))
        self._note()

    def _note(self) -> None:
        """Says when the service line is off (``linhaGas``) or a line has no ducts."""
        model = self.docs.model if self.docs.has_document and self.docs.doc.visual_ok else None
        line = self.table.line
        text = ""
        if isinstance(model, dict):
            cfg = model.get("configuracaoInicial")
            cfg = cfg if isinstance(cfg, dict) else {}
            if line == geometry.SERVICE and cfg.get("linhaGas") is not True:
                text = tr("ducts.serviceOff")
            elif not model.get(LINES[line]):
                text = tr("ducts.none")
        self.note.setText(text)

    def set_line(self, line: str) -> None:
        self.docs.flush()
        if line != self.table.line:
            self.table.line = line
            self.lines.set_value(line)
            self.start.set_line(line)
            self.table.refresh(keep_page=False)
            self._note()

    def set_expanded(self, on: bool) -> None:
        self.docs.flush()
        self.table.model.expanded = on
        self.table.refresh(keep_page=True)

    def show_duct(self, pointer: str) -> None:
        """The line of the duct at ``pointer`` (Portuguese keys), with its row current."""
        found = line_of(pointer)
        if found is None:
            return
        self.set_line(found[0])
        self.table.selection_changed(pointer, False)
