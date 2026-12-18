"""Table of the selected node."""

from __future__ import annotations

import html
import re

from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QPushButton,
    QStyledItemDelegate, QTableView, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, UnitAware
from ...core import jsonpointer as jp
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.jsondoc import Node
from ...core.presentation import format_cell
from ..table_tools import TableTools
from .. import icons
from ..components.breadcrumb import Breadcrumb
from ..widgets import HelpCard, Panel, alive, engine_unit, ghost_button, help_tooltip
from .. import controller as controller_mod

PAGE_SIZE = 200
MAX_CELL_PROBLEMS = 3  # schema messages in a cell's tooltip
MAX_PROBLEM_CHARS = 240  # oneOf/anyOf messages quote the whole value
POINTER_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass
class Layout:
    mode: str = "empty"  # empty | object | objects | scalars | scalar
    base: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[Node | tuple[str, Node]] = field(default_factory=list)  # object: (key, node)
    total: int = 0
    paths: list[tuple[str, ...]] = field(default_factory=list)  # objects: each column's keys inside a row


def build_layout(node: Node | None, pointer: str) -> Layout:
    if node is None:
        return Layout()
    if node.kind == "object":
        rows = [(m.key, m.value) for m in node.members]
        return Layout("object", pointer, [tr("table.key"), tr("table.value")], rows, len(rows))
    if node.kind == "array":
        items = node.items
        if items and all(i.kind == "object" for i in items):
            cols: dict[str, None] = {}
            for i in items:
                for m in i.members:
                    cols.setdefault(m.key, None)
            return Layout("objects", pointer, list(cols), list(items), len(items))
        return Layout("scalars", pointer, [tr("table.value")], list(items), len(items))
    return Layout("scalar", pointer, [tr("table.value")], [node], 1)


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


class TableModel(QAbstractTableModel):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.layout = Layout()
        self.page = 0
        self._defaults: dict[str, bool] = {}  # pointer -> the value equals the schema default (per layout)

    # ---- layout

    def build(self, node: Node | None, pointer: str) -> Layout:
        """The layout of ``node`` (at ``pointer``) in this table."""
        return build_layout(node, pointer)

    def set_layout(self, layout: Layout, keep_page: bool) -> None:
        self.beginResetModel()
        if not keep_page or layout.base != self.layout.base:
            self.page = 0
        self.layout = layout
        self._defaults = {}
        self.page = min(self.page, max(0, self.pages - 1))
        self.endResetModel()

    @property
    def pages(self) -> int:
        return max(1, -(-self.layout.total // PAGE_SIZE))

    def set_page(self, page: int) -> None:
        page = max(0, min(page, self.pages - 1))
        if page != self.page:
            self.beginResetModel()
            self.page = page
            self.endResetModel()

    def absolute_row(self, row: int) -> int:
        return self.page * PAGE_SIZE + row

    def _row(self, row: int):
        return self.layout.rows[self.absolute_row(row)]

    def pointer_at(self, row: int, col: int) -> str | None:
        lay = self.layout
        if lay.mode == "object":
            key, _node = self._row(row)
            return jp.child(lay.base, key)
        if lay.mode == "objects":
            ptr = jp.child(lay.base, self.absolute_row(row))
            for key in self.column_path(col):
                ptr = jp.child(ptr, key)
            return ptr
        if lay.mode == "scalars":
            return jp.child(lay.base, self.absolute_row(row))
        if lay.mode == "scalar":
            return lay.base
        return None

    def column_path(self, col: int) -> tuple[str, ...]:
        """The keys, inside a row of a list of objects, of column ``col`` (one key, or a nested path)."""
        paths = self.layout.paths
        return paths[col] if col < len(paths) else (self.layout.columns[col],)

    def unit_of(self, pointer: str | None) -> tuple[str | None, str]:
        """The engine's unit of the value at ``pointer`` (its schema) and its key (which flow it is)."""
        if pointer is None:
            return None, ""
        return engine_unit(self.controller, pointer), us.key_of(pointer)

    def engine_text(self, pointer: str | None, text: str) -> str:
        """``text`` typed in the cell at ``pointer`` (in the unit shown, or its own) in the engine's unit;
        values the user did not change keep their stored text."""
        unit, hint = self.unit_of(pointer)
        doc = self.controller.doc
        node = doc.node(pointer) if doc is not None and pointer is not None and doc.visual_ok else None
        return us.engine_text(text, unit, hint, previous=node.to_python() if node is not None else None)

    def problems(self, pointer: str | None) -> list[str]:
        """What the schema says is wrong with the value at ``pointer`` (found once per document parse)."""
        docs = self.controller
        if pointer is None or docs.doc is None or not docs.doc.visual_ok or docs.schema is None:
            return []
        return controller_mod.schema_problems(docs).get(pointer, [])

    def node_at(self, row: int, col: int) -> Node | None:
        lay = self.layout
        if lay.mode == "object":
            return self._row(row)[1] if col == 1 else None
        if lay.mode == "objects":
            node: Node | None = self._row(row)
            for key in self.column_path(col):
                node = node.child(key) if node is not None else None
            return node
        if lay.mode in ("scalars", "scalar"):
            return self._row(row)
        return None

    def is_value_editable(self, row: int, col: int) -> bool:
        lay = self.layout
        if lay.mode == "object" and col == 0:
            return False
        node = self.node_at(row, col)
        if node is None:
            # A missing key in a list of objects can be filled (inserted), inside an object the row has.
            if lay.mode != "objects":
                return False
            parent: Node | None = self._row(row)
            for key in self.column_path(col)[:-1]:
                parent = parent.child(key) if parent is not None else None
            return parent is not None and parent.kind == "object"
        if node.kind == "object":
            return False
        if node.kind == "array" and any(i.kind == "object" for i in node.items):
            return False
        return True

    # ---- Qt API

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return max(0, min(PAGE_SIZE, self.layout.total - self.page * PAGE_SIZE))

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.layout.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            if role == Qt.ToolTipRole and orientation == Qt.Horizontal and self.layout.mode == "objects":
                ptr = jp.join([*jp.split(self.layout.base), 0, *self.column_path(section)])
                return help_tooltip(self.controller.help_for(ptr), ptr)
            return None
        if orientation == Qt.Horizontal:
            if section >= len(self.layout.columns):
                return None
            key = self.layout.columns[section]
            if self.layout.mode == "objects":  # the unit in the header, so the cells hold only numbers
                unit = self.unit_of(jp.join([*jp.split(self.layout.base), 0, *self.column_path(section)]))[0]
                if unit:
                    return f"{key} ({us.current().shown(unit, key)})"
            return key
        if self.layout.mode in ("objects", "scalars"):
            return str(self.absolute_row(section) + 1)  # visual index starts at 1
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.AccessibleTextRole):
            if self.layout.mode == "object" and c == 0:
                key = self._row(r)[0]
                if role == Qt.ItemDataRole.EditRole:  # copying keeps the bare key
                    return key
                unit = self.unit_of(jp.child(self.layout.base, key))[0]  # the unit, as in a column header
                return f"{key} ({us.current().shown(unit, key)})" if unit else key
            node = self.node_at(r, c)
            if node is None:
                return ""
            if node.kind == "object":
                return f"{{…}} {len(node.members)}" if role == Qt.ItemDataRole.DisplayRole else format_cell(node.to_python())
            if node.kind == "array" and any(i.kind == "object" for i in node.items):
                return f"[{len(node.items)} × {{…}}]"
            if role == Qt.ItemDataRole.DisplayRole:  # an id shows its item's label; editing and copying keep the id
                ref = self.reference_at(r, c)
                if ref is not None:
                    return ref.text
            unit, hint = self.unit_of(self.pointer_at(r, c))
            return us.display_text(node.to_python(), unit, hint) if unit else format_cell(node.to_python())
        if role == POINTER_ROLE:
            return self.pointer_at(r, c)
        if role == Qt.ItemDataRole.DecorationRole and not (self.layout.mode == "object" and c == 0):
            ref = self.reference_at(r, c)
            if (ref is not None and ref.dangling) or self.problems(self.pointer_at(r, c)):
                return icons.status_icon("warning")  # the message is in the tooltip
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            ptr = self.pointer_at(r, c)
            if ptr is None:
                return None
            tip = help_tooltip(self.controller.help_for(ptr), ptr)
            ref = self.reference_at(r, c)
            if ref is not None:
                tip += "<br><br>" + html.escape(reference_note(ref))
            if self.is_default(r, c):
                tip += "<br><br><i>" + html.escape(tr("table.isDefault")) + "</i>"
            for message in self.problems(ptr)[:MAX_CELL_PROBLEMS]:
                short = message if len(message) <= MAX_PROBLEM_CHARS else message[:MAX_PROBLEM_CHARS - 1] + "…"
                tip += f"<br><br><b>{html.escape(tr('table.problem'))}</b> {html.escape(short)}"
            return tip
        if role == Qt.ItemDataRole.FontRole:
            return self.cell_font(r, c)
        if role == Qt.ItemDataRole.ForegroundRole and self.is_invalid(r, c):
            from PySide6.QtGui import QColor

            from ..theme import tokens
            return QColor(tokens().status("error"))  # the schema does not accept it (the model still runs)
        if role == Qt.ItemDataRole.ForegroundRole:
            ref = self.reference_at(r, c) if not (self.layout.mode == "object" and c == 0) else None
            if ref is not None and ref.target is None:
                from PySide6.QtGui import QColor

                from ..theme import tokens
                return QColor(tokens().status("error"))
        if role == Qt.ItemDataRole.ForegroundRole and self.layout.mode == "object" and c == 0:
            from PySide6.QtGui import QColor

            from ..theme import tokens
            return QColor(tokens().muted)
        return None

    def is_invalid(self, row: int, col: int) -> bool:
        """The schema does not accept the cell's value: shown in bold red (the model can still be run)."""
        if self.layout.mode == "object" and col == 0:
            return False
        return bool(self.problems(self.pointer_at(row, col)))

    def cell_font(self, row: int, col: int):
        """Italic: the schema default (the value the engine would use anyway); bold: a value it rejects."""
        default, invalid = self.is_default(row, col), self.is_invalid(row, col)
        if not (default or invalid):
            return None
        from PySide6.QtGui import QFont

        font = QFont()
        font.setItalic(default)
        font.setBold(invalid)
        return font

    def is_default(self, row: int, col: int) -> bool:
        """The cell holds a scalar equal to its schema default."""
        if self.layout.mode == "object" and col == 0:
            return False
        ptr = self.pointer_at(row, col)
        if ptr is None:
            return False
        known = self._defaults.get(ptr)
        if known is None:
            node = self.node_at(row, col)
            help_ = self.controller.help_for(ptr) if node is not None and node.kind not in ("object", "array") else None
            known = bool(help_ is not None and help_.has_default and node is not None
                         and same_value(node.to_python(), help_.default))
            self._defaults[ptr] = known
        return known

    def reference_at(self, row: int, col: int):
        node = self.node_at(row, col)
        if node is None or node.kind in ("object", "array"):
            return None
        return self.controller.reference(self.pointer_at(row, col), node.to_python())

    def flags(self, index: QModelIndex | QPersistentModelIndex):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.is_value_editable(index.row(), index.column()):
            f |= Qt.ItemFlag.ItemIsEditable
        return f

    def setData(self, index: QModelIndex | QPersistentModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        if not self.is_value_editable(index.row(), index.column()):
            return False
        if str(value) == self.data(index, Qt.ItemDataRole.EditRole) and self.node_at(index.row(), index.column()) is not None:
            return False
        ptr = self.pointer_at(index.row(), index.column())
        try:
            cells = self.cell_edits(index.row(), index.column(), str(value))
        except us.UnitError as e:
            self.controller.error.emit(tr("units.err.typed", unit=str(e), expected=self.unit_of(ptr)[0] or "—"))
            return False
        except ValueError as e:  # a cell that writes several values was given the wrong number of them
            self.controller.error.emit(str(e))
            return False
        if len(cells) != 1:
            return self.controller.edit_block(cells)
        before = self.node_at(index.row(), index.column())
        old = before.to_python() if before is not None else None
        done = self.controller.edit_text(*cells[0])
        node = self.controller.doc.node(ptr) if done and self.controller.doc is not None else None
        new = node.to_python() if node is not None else None
        if isinstance(old, list) and isinstance(new, list) and len(old) != len(new):
            # a comma separates values: "30,5" in a one-value list makes it two (Desfazer takes it back)
            self.controller.notice.emit(tr("table.countChanged", key=jp.display(ptr or ""), before=len(old),
                                           after=len(new)))
        return done

    def cell_edits(self, row: int, col: int, text: str) -> list[tuple[str, str]]:
        """The (document pointer, engine text) writes for ``text`` typed (or pasted) in a cell: one, for a
        plain cell. ``us.UnitError``: a typed unit of another quantity; ``ValueError``: text it cannot take."""
        ptr = self.pointer_at(row, col)
        if ptr is None:
            raise ValueError(tr("table.keyNotEditable"))
        return [(ptr, self.engine_text(ptr, text))]


def same_value(value, default) -> bool:
    """``value`` equals the schema ``default`` (true is not 1; 1 and 1.0 are the same number)."""
    if isinstance(value, bool) or isinstance(default, bool):
        return isinstance(value, bool) and isinstance(default, bool) and value is default
    return bool(value == default)


def reference_note(ref) -> str:
    """Tooltip line: what the id points to, or that nothing has it."""
    if ref.target is None:
        return tr("ref.missing", id=ref.value, list=jp.display(ref.collection))
    return tr("ref.points", target=jp.display(ref.target.pointer), label=ref.target.label or "—")


class _Delegate(QStyledItemDelegate):
    """Remembers the open editor so drafts can be committed on demand.

    Ids that point into another list (``idMaterial``…) edit with an editable
    list of the existing items (``0 · Aço``); the id alone is stored.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.editor = None

    def createEditor(self, parent, option, index):
        model = index.model()
        choices = []
        if isinstance(model, TableModel):
            ptr = model.pointer_at(index.row(), index.column())
            choices = model.controller.reference_choices(ptr)  # [] for keys that are not references
        if choices:
            combo = QComboBox(parent)
            combo.setEditable(True)
            combo.setInsertPolicy(QComboBox.NoInsert)
            for t in choices:
                combo.addItem(f"{t.id}" + (f" · {t.label}" if t.label else ""), str(t.id))
            combo.setProperty("referenceEditor", True)
            self.editor = combo
        else:
            self.editor = super().createEditor(parent, option, index)
        self.editor.destroyed.connect(self._forget)
        return self.editor

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox) and editor.property("referenceEditor"):
            raw = str(index.data(Qt.EditRole) or "")
            i = editor.findData(raw)
            editor.setCurrentIndex(i) if i >= 0 else editor.setEditText(raw)
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox) and editor.property("referenceEditor"):
            text = editor.currentText()
            i = editor.findText(text)
            model.setData(index, editor.itemData(i) if i >= 0 else text.split(" · ")[0].strip(), Qt.EditRole)
            return
        super().setModelData(editor, model, index)

    def _forget(self, *_):
        self.editor = None

    def destroyEditor(self, editor, index):
        if editor is self.editor:
            self.editor = None
        super().destroyEditor(editor, index)

    def flush(self) -> None:
        editor = self.editor
        if editor is not None:
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
            self.editor = None


class _Table(QTableView):
    def __init__(self, panel: TablePanel):
        super().__init__()
        self.panel = panel

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self.panel.copy()
            return
        if event.matches(QKeySequence.Paste):
            self.panel.paste()
            return
        super().keyPressEvent(event)


class TablePanel(Retranslatable, UnitAware, Panel):
    """Edição: the table of the selected node (``base_pointer``), with its path, rows and clipboard."""

    model_class: type[TableModel] = TableModel

    def __init__(self, controller, parent: QWidget | None = None, compact_help: bool = True):
        super().__init__(tr("table.title"), parent)
        self.controller = controller
        self.model = self.model_class(controller, self)
        self.delegate = _Delegate(self)
        self.goto_text = None  # callable(pointer), set by the document tab
        self.show_help = None  # callable(): bring Ajuda Contextual into view
        self._refresh_pending = False

        self.up_btn = QPushButton(icons.icon("up-level"), tr("table.up"))
        self.up_btn.clicked.connect(self.go_up)
        self.add_btn = ghost_button("+", tr("table.addRow"))
        self.add_btn.clicked.connect(self.add_row)
        self.remove_btn = ghost_button("\u2212", tr("table.removeRow"))
        self.remove_btn.clicked.connect(self.remove_row)
        self.copy_btn = ghost_button(tr("table.copy"), tr("table.copy"))
        self.copy_btn.clicked.connect(self.copy)
        self.paste_btn = ghost_button(tr("table.paste"), tr("table.paste"))
        self.paste_btn.clicked.connect(self.paste)
        for w in (self.add_btn, self.remove_btn, self.copy_btn, self.paste_btn):
            self.add_action(w)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        nav = QHBoxLayout()
        nav.addWidget(self.up_btn)
        self.path_label = QLabel(objectName="muted")
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setWordWrap(True)
        nav.addWidget(self.path_label, 1)
        self.crumb = Breadcrumb(accessible=tr("table.path"))  # where the table is; a level goes there
        self.crumb.activated.connect(self._go_to_level)
        nav.addWidget(self.crumb, 1)
        lay.addLayout(nav)

        self.view = _Table(self)
        self.view.setModel(self.model)
        self.view.setItemDelegate(self.delegate)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)  # rectangular, Shift extends
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                                  | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.view.setWordWrap(False)
        self.view.setAlternatingRowColors(True)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.view.horizontalHeader().setDefaultSectionSize(130)
        self.view.verticalHeader().setDefaultSectionSize(26)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.view.clicked.connect(self._clicked)
        self.view.doubleClicked.connect(self._double_clicked)
        self.view.selectionModel().currentChanged.connect(self._current_changed)
        self.view.setAccessibleName(tr("table.title"))
        # Hidden columns are remembered per kind of table (same path, any index); copy/paste stay the panel's.
        self.tools = TableTools(self.view, "edit", dynamic=True, copy=False,
                                context=lambda: f"{self.model.layout.mode}:{re.sub(r'/[0-9]+', '/*', self.model.layout.base)}")
        lay.addWidget(self.view, 1)

        pager = QHBoxLayout()
        self.prev_btn = ghost_button(tr("table.prev"))
        self.prev_btn.setIcon(icons.icon("collapse-left", "muted", active="text"))
        self.prev_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.prev_btn.clicked.connect(lambda: self._page(-1))
        self.next_btn = ghost_button(tr("table.next"))
        self.next_btn.setIcon(icons.icon("collapse-right", "muted", active="text"))
        self.next_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.next_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the arrow after the word
        self.next_btn.clicked.connect(lambda: self._page(1))
        self.page_label = QLabel(objectName="muted")
        pager.addWidget(self.page_label, 1)
        pager.addWidget(self.prev_btn)
        pager.addWidget(self.next_btn)
        lay.addLayout(pager)

        # The help card stays outside the table scroll area.
        self.help = HelpCard()
        self.help.setVisible(compact_help)  # Edição shows the full help table instead
        lay.addWidget(self.help)
        self.body_layout.addWidget(content)

        controller.register_flusher(self.delegate.flush)
        controller.changed.connect(self._schedule_refresh)
        controller.selectionChanged.connect(self.selection_changed)
        controller.helpChanged.connect(self._show_help)
        self.refresh()

    def retranslate(self) -> None:
        self.set_title(tr("table.title"))
        self.up_btn.setText(tr("table.up"))
        self.prev_btn.setText(tr("table.prev"))
        self.next_btn.setText(tr("table.next"))
        for b, k in ((self.add_btn, "table.addRow"), (self.remove_btn, "table.removeRow"),
                     (self.copy_btn, "table.copy"), (self.paste_btn, "table.paste")):
            b.setToolTip(tr(k))
            b.setAccessibleName(tr(k))
        self.copy_btn.setText(tr("table.copy"))
        self.paste_btn.setText(tr("table.paste"))
        self.refresh()

    def apply_units(self) -> None:
        self.refresh(keep_page=True)  # the cells and headers in the units now shown

    def base_pointer(self) -> str:
        """The node the table shows: the selection."""
        return self.controller.selection

    def selection_changed(self, _pointer: str, _reveal: bool) -> None:
        self.refresh(keep_page=False)

    # ---- refresh

    def _schedule_refresh(self) -> None:
        # Deferred: an edit committed from an open editor must not reset the
        # model underneath that editor.
        if not self._refresh_pending:
            self._refresh_pending = True
            QTimer.singleShot(0, self._deferred_refresh)

    def _deferred_refresh(self) -> None:
        self._refresh_pending = False
        if alive(self.view):  # the tab's window may have closed meanwhile
            self.refresh(keep_page=True)

    def refresh(self, keep_page: bool = False) -> None:
        c = self.controller
        doc = c.doc
        base = self.base_pointer()
        node = doc.node(base) if doc and doc.visual_ok else None
        current = self.view.currentIndex()
        pos = (current.row(), current.column()) if current.isValid() else None
        self.model.set_layout(self.model.build(node, base), keep_page)
        if keep_page and pos and pos[0] < self.model.rowCount() and pos[1] < self.model.columnCount():
            self.view.setCurrentIndex(self.model.index(*pos))
        if self.model.layout.mode == "object":
            self.view.horizontalHeader().resizeSection(0, 190)
        lay = self.model.layout
        self.view.verticalHeader().setVisible(lay.mode in ("objects", "scalars"))
        if doc is None:
            self.path_label.setText("")
        elif not doc.visual_ok:
            self.path_label.setText(tr("table.invalidDoc"))
        else:
            self.path_label.setText(jp.display(base))
        valid = bool(doc and doc.visual_ok)
        self.path_label.setVisible(not valid)
        self.crumb.setVisible(valid)
        if valid:
            self.crumb.set_parts(["/", *jp.split(base)])
        self.up_btn.setEnabled(bool(doc and doc.visual_ok and base))
        is_array = lay.mode in ("objects", "scalars") or (node is not None and node.kind == "array")
        self.add_btn.setEnabled(bool(is_array and c.editor and c.editor.can_add_row(base)))
        self.remove_btn.setEnabled(bool(is_array and lay.total > 0))
        self.add_btn.setVisible(is_array)
        self.remove_btn.setVisible(is_array)
        self.copy_btn.setEnabled(lay.total > 0)
        self.paste_btn.setEnabled(lay.total > 0)
        pages = self.model.pages
        self.page_label.setText(
            tr("table.rows", count=lay.total)
            + ("  ·  " + tr("table.page", page=self.model.page + 1, pages=pages) if pages > 1 else "")
        )
        self.prev_btn.setVisible(pages > 1)
        self.next_btn.setVisible(pages > 1)
        self.prev_btn.setEnabled(self.model.page > 0)
        self.next_btn.setEnabled(self.model.page < pages - 1)

    def _page(self, delta: int) -> None:
        self.controller.flush()
        self.model.set_page(self.model.page + delta)
        self.refresh(keep_page=True)

    def _show_help(self, pointer: str) -> None:
        self.help.show_help(pointer, self.controller.help_for(pointer))

    # ---- interactions

    def _go_to_level(self, level: int) -> None:
        """Breadcrumb level ``level`` (0 is the root) becomes the table."""
        self.controller.select(jp.join(jp.split(self.controller.selection)[:level]))

    def go_up(self) -> None:
        parent = jp.parent(self.controller.selection)
        if parent is not None:
            self.controller.select(parent)

    def _clicked(self, index: QModelIndex) -> None:
        ptr = index.data(POINTER_ROLE)
        if ptr is None:
            return
        lay = self.model.layout
        if lay.mode == "object" and index.column() == 0 and lay.base == "":
            self.controller.select(ptr)  # root table: a key navigates
        else:
            self.controller.set_help(ptr)  # inside an object: only the help follows

    def _current_changed(self, current: QModelIndex, _prev: QModelIndex) -> None:
        ptr = current.data(POINTER_ROLE) if current.isValid() else None
        if ptr is not None:
            self.controller.set_help(ptr)

    def _double_clicked(self, index: QModelIndex) -> None:
        node = self.model.node_at(index.row(), index.column())
        lay = self.model.layout
        if lay.mode == "object" and index.column() == 0:
            node = self.model._row(index.row())[1]
        has_objects = node is not None and node.kind == "array" and any(i.kind == "object" for i in node.items)
        if node is not None and (node.kind == "object" or has_objects):
            self.controller.select(node.pointer)
        elif lay.mode == "object" and index.column() == 0:
            QMessageBox.information(self, tr("table.title"), tr("table.keyNotEditable"))

    def _selected_array_index(self) -> int | None:
        idx = self.view.currentIndex()
        if not idx.isValid() or self.model.layout.mode not in ("objects", "scalars"):
            return None
        return self.model.absolute_row(idx.row())

    def add_row(self) -> None:
        self.controller.add_row(self.base_pointer())

    def remove_row(self) -> None:
        index = self._selected_array_index()
        if index is None:
            return  # never guess: only the selected row is removed
        self.controller.remove_row(self.base_pointer(), index)

    @staticmethod
    def _menu_action(menu: QMenu, text: str, slot) -> None:
        action = QAction(text, menu)
        action.triggered.connect(slot)
        menu.addAction(action)

    def _context_menu(self, pos) -> None:
        menu = self.build_context_menu(pos)
        menu.exec(self.view.viewport().mapToGlobal(pos))

    def build_context_menu(self, pos) -> QMenu:
        idx = self.view.indexAt(pos)
        if idx.isValid():
            self.view.setCurrentIndex(idx)
        menu = QMenu(self)
        rows_mode = self.model.layout.mode in ("objects", "scalars")
        pointer = self.model.pointer_at(idx.row(), idx.column()) if idx.isValid() else None
        if idx.isValid():
            self._menu_action(menu, tr("table.copyCell"), lambda: QGuiApplication.clipboard().setText(
                str(self.model.data(idx, Qt.ItemDataRole.EditRole) or "")))
            self._menu_action(menu, tr("table.copyRow"), lambda: self.copy_row(idx.row()))
        self._menu_action(menu, tr("table.copy"), self.copy)
        self._menu_action(menu, tr("table.paste"), self.paste)
        if rows_mode:
            menu.addSeparator()
            a_add = QAction(tr("table.addRow"), menu, enabled=self.add_btn.isEnabled())
            a_add.triggered.connect(self.add_row)
            a_rem = QAction(tr("table.removeRow"), menu, enabled=idx.isValid())
            a_rem.triggered.connect(self.remove_row)
            menu.addAction(a_add)
            menu.addAction(a_rem)
        if pointer is not None:
            menu.addSeparator()
            help = self.controller.help_for(pointer)
            default = help.default_text if help is not None and help.has_default else None
            a_def = QAction(tr("table.restoreDefault") + (f" ({default})" if default is not None else ""), menu,
                            enabled=default is not None and self.model.is_value_editable(idx.row(), idx.column()))
            a_def.triggered.connect(lambda: self.controller.edit_text(pointer, default))
            menu.addAction(a_def)
            self._menu_action(menu, tr("table.showHelp"), lambda: self._show_help_for(pointer))
            ref = self.model.reference_at(idx.row(), idx.column()) if idx.isValid() else None
            if ref is not None and ref.target is not None:
                target = ref.target.pointer
                self._menu_action(menu, tr("ref.goto", target=jp.display(target), label=ref.target.label or "—"),
                                  lambda: self.controller.select(target, reveal=True))
            if self.goto_text is not None:
                self._menu_action(menu, tr("table.gotoText"), lambda: self.goto_text(pointer))
        return menu

    def _show_help_for(self, pointer: str) -> None:
        self.controller.set_help(pointer)
        if self.show_help is not None:
            self.show_help()

    def copy_row(self, row: int) -> None:
        self.controller.flush()
        cells = [tsv_escape(self.model.data(self.model.index(row, c), Qt.ItemDataRole.EditRole) or "")
                 for c in range(self.model.columnCount())]
        QGuiApplication.clipboard().setText("\t".join(cells))

    # ---- clipboard (TSV)

    def copy(self) -> None:
        self.controller.flush()
        indexes = self.view.selectionModel().selectedIndexes()
        if not indexes:
            cur = self.view.currentIndex()
            indexes = [cur] if cur.isValid() else []
        if not indexes:
            return
        rows = sorted({i.row() for i in indexes})
        cols = sorted({i.column() for i in indexes})
        r0, r1, c0, c1 = rows[0], rows[-1], cols[0], cols[-1]
        lines = []
        for r in range(r0, r1 + 1):
            cells = []
            for c in range(c0, c1 + 1):
                cells.append(tsv_escape(self.model.data(self.model.index(r, c), Qt.ItemDataRole.EditRole) or ""))
            lines.append("\t".join(cells))
        QGuiApplication.clipboard().setText("\r\n".join(lines))

    def paste(self) -> None:
        self.controller.flush()
        text = QGuiApplication.clipboard().text()
        if not text:
            return
        block = tsv_parse(text.rstrip("\r\n") if "\t" in text or "\n" in text.rstrip("\r\n") else text)
        if not block:
            return
        cur = self.view.currentIndex()
        if not cur.isValid():
            return
        nrows, ncols = len(block), max(len(r) for r in block)
        if cur.row() + nrows > self.model.rowCount() or cur.column() + ncols > self.model.columnCount():
            self.controller.error.emit(tr("table.pasteTooBig", rows=nrows, cols=ncols))
            return
        cells: list[tuple[str, str]] = []
        for dr, row in enumerate(block):
            for dc, value in enumerate(row):
                r, c = cur.row() + dr, cur.column() + dc
                if not self.model.is_value_editable(r, c):
                    where = jp.display(self.model.pointer_at(r, c) or '')
                    self.controller.error.emit(f"{where}: {tr('table.keyNotEditable')}")
                    return
                ptr = self.model.pointer_at(r, c)
                try:
                    cells += self.model.cell_edits(r, c, value)  # pasted in the units shown
                except us.UnitError as e:
                    self.controller.error.emit(tr("units.err.typed", unit=str(e),
                                                  expected=self.model.unit_of(ptr)[0] or "—"))
                    return
                except ValueError as e:
                    self.controller.error.emit(str(e))
                    return
        if len(cells) > 1:
            answer = QMessageBox.question(self, tr("table.paste"), tr("table.pasteConfirm", rows=nrows, cols=ncols))
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.controller.edit_block(cells)
