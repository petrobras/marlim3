"""JSON tree: filter, root, collapse all, reveal by pointer."""

from __future__ import annotations

from PySide6.QtCore import (
    QPersistentModelIndex,
    QAbstractItemModel, QItemSelectionModel, QModelIndex, QSize, QSortFilterProxyModel, Qt, Signal,
)
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeView, QVBoxLayout, QWidget

from ..live import Retranslatable, say
from ...core import jsonpointer as jp
from ...core.i18n import tr
from ...core.jsondoc import Node
from ...core.network import is_network
from ...core.presentation import format_cell
from ..tree_icons import icon_for
from ..components.search_field import SearchField
from ..table_tools import TableTools
from ..widgets import Panel, ghost_button, help_tooltip, icon_button

POINTER_ROLE = Qt.ItemDataRole.UserRole + 1
FILTER_ROLE = Qt.ItemDataRole.UserRole + 2


class _Item:
    __slots__ = ("node", "key", "parent", "row", "_children")

    def __init__(self, node: Node, key: str, parent: _Item | None, row: int):
        self.node, self.key, self.parent, self.row = node, key, parent, row
        self._children: list[_Item] | None = None

    @property
    def children(self) -> list[_Item]:
        if self._children is None:
            n = self.node
            if n.kind == "object":
                self._children = [_Item(m.value, m.key, self, i) for i, m in enumerate(n.members)]
            elif n.kind == "array":
                self._children = [_Item(c, str(i), self, i) for i, c in enumerate(n.items)]
            else:
                self._children = []
        return self._children

    def count(self) -> int:
        n = self.node
        if n.kind == "object":
            return len(n.members)
        if n.kind == "array":
            return len(n.items)
        return 0


def preview(node: Node) -> str:
    if node.kind == "object":
        return f"{{{len(node.members)}}}"
    if node.kind == "array":
        return f"[{len(node.items)}]"
    text = format_cell(node.value)
    return text if len(text) <= 80 else text[:77] + "…"


class JsonTreeModel(QAbstractItemModel):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.root: _Item | None = None

    def rebuild(self) -> None:
        self.beginResetModel()
        doc = self.controller.doc
        node = doc.parsed.root if doc and doc.visual_ok else None
        self.root = _Item(node, "", None, 0) if node is not None else None
        self.endResetModel()

    # ---- Qt model API

    def _item(self, index: QModelIndex) -> _Item | None:
        return index.internalPointer() if index.isValid() else self.root

    def index(self, row: int, column: int, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> QModelIndex:
        p = self._item(parent)
        if p is None or not 0 <= row < p.count():
            return QModelIndex()
        return self.createIndex(row, column, p.children[row])

    def parent(self, index: QModelIndex) -> QModelIndex:  # type: ignore[override]
        if not index.isValid():
            return QModelIndex()
        p = index.internalPointer().parent
        if p is None or p is self.root:
            return QModelIndex()
        return self.createIndex(p.row, 0, p)

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        if parent.column() > 0:
            return 0
        p = self._item(parent)
        return p.count() if p else 0

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:
        return 2

    def hasChildren(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> bool:
        return self.rowCount(parent) > 0

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr("table.key") if section == 0 else tr("table.value")
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item: _Item = index.internalPointer()
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 0:
                return item.key
            if item.node.kind not in ("object", "array"):  # an id shows its item's label (0 · Aço)
                ref = self.controller.reference(item.node.pointer, item.node.value)
                if ref is not None:
                    return ref.text
            return preview(item.node)
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0 and item.parent is self.root:
            return icon_for(item.key)  # domain icon on the top-level keys
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 1 and item.node.kind not in ("object", "array"):
            ref = self.controller.reference(item.node.pointer, item.node.value)
            if ref is not None and ref.dangling:
                from .. import icons

                return icons.status_icon("warning")
        if role == POINTER_ROLE:
            return item.node.pointer
        if role == FILTER_ROLE:
            return f"{item.key}\u0000{preview(item.node)}"
        if role == Qt.ItemDataRole.ToolTipRole:
            ptr = item.node.pointer
            return help_tooltip(self.controller.help_for(ptr), ptr)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f"{item.key}: {preview(item.node)}"
        return None

    def index_for(self, pointer: str) -> QModelIndex:
        if self.root is None or not pointer:
            return QModelIndex()
        item = self.root
        index = QModelIndex()
        for token in jp.split(pointer):
            match = None
            for child in item.children:
                if child.key == token:
                    match = child  # last wins, like the parser
            if match is None:
                return QModelIndex()
            item = match
            index = self.createIndex(item.row, 0, item)
        return index


class _Filter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRecursiveFilteringEnabled(True)  # keeps ancestors of matches
        self.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.setFilterRole(FILTER_ROLE)
        self.setFilterKeyColumn(0)


class TreePanel(Retranslatable, Panel):
    MAX_FILTER_EXPAND = 2000
    revealing = Signal()  # about to reveal a node: hidden containers should show the tree

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(tr("tree.title"), parent)
        self.controller = controller
        self.model = JsonTreeModel(controller, self)
        self.proxy = _Filter(self)
        self.proxy.setSourceModel(self.model)
        self._expanded: set[str] = set()
        self._syncing = False

        self.root_btn = say(ghost_button("/"), setToolTip="tree.rootTip", setAccessibleName="tree.root")
        self.root_btn.clicked.connect(lambda: controller.select("", reveal=False))
        # right click: the root's menu (add from the schema at the root, add a key, paste), as on the tree
        self.root_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.root_btn.customContextMenuRequested.connect(self._root_menu)
        self.add_btn = icon_button("add-equipment", key="equip.title")  # connected by the page
        self.collapse_btn = icon_button("collapse-all", key="tree.collapseAll")
        self.collapse_btn.clicked.connect(self.collapse_all)
        self.add_action(self.add_btn)
        self.add_action(self.root_btn)
        self.add_action(self.collapse_btn)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        self.filter = SearchField(tr("tree.filter"))
        self.filter.searched.connect(lambda _t: self._apply_filter())
        lay.addWidget(self.filter)

        self.view = QTreeView()
        self.view.setIconSize(QSize(16, 16))
        self.view.setModel(self.proxy)
        self.view.setUniformRowHeights(True)
        self.view.setAlternatingRowColors(False)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.header().setStretchLastSection(True)
        self.view.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.view.header().resizeSection(0, 170)
        say(self.view, setAccessibleName="tree.title")
        self.view.expanded.connect(lambda i: self._expanded.add(i.data(POINTER_ROLE)))
        self.view.collapsed.connect(lambda i: self._expanded.discard(i.data(POINTER_ROLE)))
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.menu_provider = None  # callable(pointer) -> QMenu, set by the page
        self.tools = TableTools(self.view, "tree")
        lay.addWidget(self.view, 1)
        self.body_layout.addWidget(content)

        controller.changed.connect(self._on_doc_changed)
        controller.pathChanged.connect(self._on_path_changed)
        controller.selectionChanged.connect(self._on_selection)
        if controller.has_document:  # made after the model was read (Texto's tree, built when first shown)
            self._on_doc_changed()

    def retranslate(self) -> None:
        self.set_title(tr("tree.title"))
        self.filter.set_placeholder(tr("tree.filter"))

    # ---- model refresh

    def _on_path_changed(self) -> None:
        self._expanded.clear()  # a new document starts collapsed

    def _on_doc_changed(self) -> None:
        self.add_btn.setHidden(is_network(self.controller.value))
        scroll = self.view.verticalScrollBar().value()
        self.model.rebuild()
        self._syncing = True
        try:
            for ptr in sorted(self._expanded, key=len):
                idx = self.proxy.mapFromSource(self.model.index_for(ptr))
                if idx.isValid():
                    self.view.expand(idx)
            self._select_silently(self.controller.selection)
        finally:
            self._syncing = False
        self.view.verticalScrollBar().setValue(scroll)

    def _apply_filter(self) -> None:
        text = self.filter.text()
        self.proxy.setFilterFixedString(text)
        if text:
            self._expand_matches()

    def _expand_matches(self) -> None:
        budget = [self.MAX_FILTER_EXPAND]

        def walk(parent: QModelIndex) -> None:
            for r in range(self.proxy.rowCount(parent)):
                if budget[0] <= 0:
                    return
                idx = self.proxy.index(r, 0, parent)
                if self.proxy.hasChildren(idx):
                    budget[0] -= 1
                    self.view.expand(idx)
                    walk(idx)

        walk(QModelIndex())

    # ---- selection

    def _on_current(self, current: QModelIndex, _prev: QModelIndex) -> None:
        if self._syncing or not current.isValid():
            return
        self.controller.select(current.data(POINTER_ROLE), reveal=False)

    def _select_silently(self, pointer: str) -> QModelIndex:
        idx = self.proxy.mapFromSource(self.model.index_for(pointer))
        sm = self.view.selectionModel()
        if idx.isValid():
            sm.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        else:
            sm.clearSelection()
        return idx

    def _on_selection(self, pointer: str, reveal: bool) -> None:
        if reveal:
            self.reveal(pointer)
            return
        self._syncing = True
        try:
            self._select_silently(pointer)
        finally:
            self._syncing = False

    def reveal(self, pointer: str) -> None:
        """Reopen the tree, clear the filter, expand ancestors and scroll minimally."""
        self.revealing.emit()  # the document tab expands a collapsed Árvore
        if self.filter.text():
            self.filter.blockSignals(True)
            self.filter.clear()
            self.filter.blockSignals(False)
            self.proxy.setFilterFixedString("")
        self._syncing = True
        try:
            for anc in jp.ancestors(pointer)[1:]:
                idx = self.proxy.mapFromSource(self.model.index_for(anc))
                if idx.isValid():
                    self.view.expand(idx)
            idx = self._select_silently(pointer)
            if idx.isValid():
                self.view.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)
        finally:
            self._syncing = False

    def _context_menu(self, pos) -> None:
        if self.menu_provider is None:
            return
        idx = self.view.indexAt(pos)
        pointer = idx.data(POINTER_ROLE) if idx.isValid() else ""
        if idx.isValid():
            self.controller.select(pointer, reveal=False)
        menu = self.menu_provider(pointer)
        if menu is not None:
            menu.exec(self.view.viewport().mapToGlobal(pos))  # stays until action, click outside or Escape

    def root_menu(self):
        """The root's menu (what a right click on "/" opens), the root selected."""
        if self.menu_provider is None:
            return None
        self.controller.select("", reveal=False)
        return self.menu_provider("")

    def _root_menu(self, pos) -> None:
        menu = self.root_menu()
        if menu is not None:
            menu.exec(self.root_btn.mapToGlobal(pos))

    def collapse_all(self) -> None:
        self.view.collapseAll()
        self._expanded.clear()
