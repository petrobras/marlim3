"""One open model: its controller, its run state and its views.

Layout (Tramo)::

    view switcher (Tramo, Permanente…; at the end, ▥ and ⋯)
    timeline (every change over simulated time on one line, and the run's progress)
    banner (parse errors, run messages; only while there is one)
    ┌XY (controls + plot)──┐┌Árvore──┐┌Edição───┐
    │                      ││        ││         │
    ├Ambiente──────────────┤├────────┴┴─────────┤
    │                      ││ Ajuda Contextual  │
    └──────────────────────┘└───────────────────┘

The view switcher (Tramo · Permanente · Dutos · Seções…, ▥ and ⋯) is ``view_bar``: the
first row of the tab, under the line of open models. Running, the run state and the results live in the
window's command bar.

The right block (Árvore | Edição over Ajuda Contextual) is one widget, the
*workbench*. Tabela shows the same workbench at full size: it moves between
the two views, so tree expansion, cell drafts and splitter sizes carry over.
Every pane collapses from its header (see ``PaneSplitter``); the ▥ button
lists the panes of the current view to show or hide them. Texto has its own
Árvore for navigation.

A ``DocumentTab`` owns everything that belongs to one file, so it can move
between windows (detach) without losing undo history, drafts or run state.
Widgets inside it use the tab, never the window, for saving and as the
parent of their dialogs.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMessageBox, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from .live import Retranslatable, Themed
from ..app.preferences import Preferences
from ..core import jsonpointer as jp
from ..core.i18n import tr
from .controller import DocumentController, nearest
from .document_parts import (  # noqa: F401 - VIEW_KEYS, DEFAULT_SIZES and reveal_in_folder are imported from here
    DEFAULT_SIZES, PANEL_KEYS, VIEW_KEYS, VIEW_PANES, VIEWS, DocumentKind, FileActions, LayoutMemory, TabMessages, ViewBar,
    reveal_in_folder,
)
from .edit.text_view import TextView
from .edit.ducts_view import DuctsView, line_of
from .edit.fluids_view import FluidsView
from .edit.timeline import TimelineBar, with_timeline
from .edit.equipment_dialog import open_equipment
from .edit.network_view import NetworkView
from .edit.output_view import OutputView
from .edit.steady_view import SteadyView
from .edit.transients_view import TransientsView
from .edit.views import SectionsView, SummaryView
from .edit.xy_full import FullXYView
from .inspector import InspectorPanel
from .overview.table_view import TablePanel
from .overview.tree_view import TreePanel
from .run_controller import RunController
from .tree_actions import build_menu
from .components.segmented import SegmentedControl
from .overview.responsive import TramoLayout
from .widgets import Banner, BannerSlot, LazyRefresh, PaneSplitter, swap_in

DEFAULT_VIEW = "overview"
WORKBENCH_VIEWS = ("overview", "table")  # views that show Árvore, Edição and Ajuda Contextual


class OverviewView(Retranslatable, QWidget):
    """Tramo: XY + Ambiente on the left and the workbench slot on the right."""

    def __init__(self, docs, runs, tab: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        # narrow windows: the two columns as tabs
        self.columns = SegmentedControl((("plot", tr("tramo.plot")), ("model", tr("tramo.model"))), "plot",
                                        accessible=tr("tramo.columns"))
        self.columns.hide()
        lay.addWidget(self.columns, 0, Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        lay.addLayout(row, 1)
        self.split = QSplitter(Qt.Orientation.Horizontal, self)  # in place before the columns (see DocumentTab)
        self.split.setHandleWidth(6)
        row.addWidget(self.split, 1)
        self.full = FullXYView(docs, self.split)  # built in the splitter (a widget made in one joins it)
        self.xy = self.full.xy
        self.slot = _Slot(self.split)
        self.split.addWidget(self.full)
        self.split.addWidget(self.slot)
        self.split.setCollapsible(1, False)  # the XY column can be dragged closed; the workbench cannot
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 1)

    def retranslate(self) -> None:
        self.full.split.refresh_labels()
        self.columns.set_text("plot", tr("tramo.plot"))
        self.columns.set_text("model", tr("tramo.model"))
        self.columns.setAccessibleName(tr("tramo.columns"))


class _Slot(QWidget):
    """Holds the workbench while its view is shown."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)


def place_xy(tab, name: str) -> None:
    """Tramo's XY and Ambiente go with the view: beside the form in Permanente, beside the table in Dutos,
    else in Tramo."""
    split = tab.overview.split
    host = getattr(tab, name) if name in ("steady", "ducts") else None
    if host is not None and tab.xy.parent() is not host.slot:
        if tab.xy.parent() is split:
            tab.overview_sizes = split.sizes()
        host.slot_layout.addWidget(tab.xy)
        tab.xy.show()
    elif host is None and tab.xy.parent() is not split:
        split.insertWidget(0, tab.xy)
        if len(tab.overview_sizes) == split.count() and sum(tab.overview_sizes) > 0:
            split.setSizes(tab.overview_sizes)


def _tree(tab) -> TreePanel:
    """An Árvore of ``tab`` (the workbench and Texto each have one)."""
    tree = TreePanel(tab.docs)
    tree.setMinimumWidth(200)
    tree.menu_provider = lambda ptr: build_menu(tab, tab.docs, ptr, overview=False, goto_text=tab.goto_text)
    tree.add_btn.clicked.connect(lambda: open_equipment(tab.docs, tab.window()))
    return tree


def open_xy_item(tab, pointer: str) -> None:
    """A double click in the XY: a duct opens in Dutos (its row current); equipment is edited beside the
    plot in Tramo, and in Tabela from the other views."""
    duct = tab.docs.model_pointer(pointer)
    if line_of(duct) is not None and len(jp.split(duct)) == 2:  # the duct itself, not equipment on it
        tab.show_view("ducts")
        tab.ducts.show_duct(duct)
    elif tab.current_view() == "overview":
        tab.focus_edit(pointer)
    else:
        tab.open_table(pointer)


LAZY_VIEWS = ("steady", "ducts", "summary", "text", "sections", "fluids", "output", "transients", "network")
_VIEW_OF_PART = {"text_tree": "text", "text_split": "text", "fluids_main": "fluids", "fluids_split": "fluids",
                 "output_split": "output", "transients_split": "transients",
                 "network_left": "network", "network_right": "network"}


class _LazyPart:
    """A view of the tab (or a part of one) that is built on first use: ``tab.output`` builds Saída."""

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def __get__(self, tab, owner=None):  # noqa: ANN001 - a DocumentTab
        if tab is None:
            return self
        if self.name not in tab.__dict__:
            build_view(tab, _VIEW_OF_PART.get(self.name, self.name))
        return tab.__dict__[self.name]


def built_part(tab, name: str):  # noqa: ANN001, ANN201 - a DocumentTab; the part or None
    """``tab``'s view or part ``name`` if it was built (``None`` otherwise, without building it)."""
    return tab.__dict__.get(name)


def _build_parts(tab, name: str) -> tuple[dict, dict]:  # noqa: ANN001 - a DocumentTab
    """The attributes of view ``name`` and its splitters (remembered sizes). Each view is built in the view
    stack it goes into (see ``DocumentTab``: a filled widget moved into another parent is styled again)."""
    docs, open_table, views = tab.docs, tab.open_table, tab.views
    if name == "steady":
        steady = SteadyView(docs, views)  # Tramo's XY moves into it while it is shown
        return {"steady": steady}, {"steady": steady.split}
    if name == "ducts":
        ducts = DuctsView(docs, open_table, views)  # Tramo's XY moves into it while it is shown
        return {"ducts": ducts}, {"ducts": ducts.split}
    if name == "output":
        output = OutputView(docs, views)  # Saída: profiles and trends
        return {"output": output, "output_split": output.split}, {"output": output.split}
    if name == "transients":
        transients = TransientsView(docs, open_table, views)  # Transientes: inputs over time
        return {"transients": transients, "transients_split": transients.split}, {"transients": transients.split}
    if name == "network":
        network = NetworkView(docs, tab.runs, tab.kind.open_branch, views)
        return ({"network": network, "network_left": network.left, "network_right": network.right},
                {"network": network.split, "network_left": network.left, "network_right": network.right})
    if name == "fluids":
        fluids = FluidsView(docs, open_table, views)
        return ({"fluids": fluids, "fluids_main": fluids.main, "fluids_split": fluids.split},
                {"fluids_main": fluids.main, "fluids_split": fluids.split})
    if name == "summary":
        return {"summary": SummaryView(docs, open_table, views)}, {}
    if name == "sections":
        return {"sections": SectionsView(docs, open_table, views)}, {}
    split = PaneSplitter(Qt.Orientation.Horizontal, views)  # Texto: an Árvore of its own beside the text
    tree = _tree(tab)
    tree.revealing.connect(lambda: split.set_collapsed("tree", False))
    split.add_pane("tree", tree, 0)
    text = TextView(docs, split)  # built in the splitter, after the Árvore (a widget made in one joins it)
    text.reveal_in_tree = lambda ptr: docs.select(ptr, reveal=True)
    text.edit.cursorPositionChanged.connect(tab.textCursorMoved)
    split.addWidget(text)
    split.setStretchFactor(1, 1)
    return {"text": text, "text_tree": tree, "text_split": split}, {"text": split}


def build_view(tab, name: str) -> None:  # noqa: ANN001 - a DocumentTab
    """Build view ``name`` of ``tab`` if it is one built on first use and not built yet: its placeholder in
    the view stack gives way to it, and its splitters take their remembered sizes."""
    if name not in LAZY_VIEWS or name in tab.__dict__:
        return
    parts, splitters = _build_parts(tab, name)
    tab.__dict__.update(parts)
    swap_in(tab.views, VIEWS.index(name), tab.view(name))
    for key, sp in splitters.items():
        tab.memory.add(key, sp)
    view = parts[name]
    if isinstance(view, LazyRefresh):  # built after the model was read: filled when shown
        view.request_refresh()


def _file_gone(doc) -> bool:  # noqa: ANN001 - a Document or None
    """The file was deleted (or moved) outside the interface: the tab holds the only copy."""
    return bool(doc and doc.path and not doc.path.exists())


class DocumentTab(Retranslatable, Themed, QWidget):
    # the views other than Tramo and Tabela (and their parts), built when first shown or used
    steady, ducts, summary, sections, fluids, fluids_main, fluids_split = (_LazyPart() for _ in range(7))
    text, text_tree, text_split, output, output_split, transients, transients_split = (_LazyPart() for _ in range(7))
    network, network_left, network_right = (_LazyPart() for _ in range(3))
    titleChanged = Signal()  # name, unsaved marker or path changed
    textCursorMoved = Signal()  # in Texto, once it is built
    remember = Signal(object)  # Path to add to the recent files
    panelToggled = Signal(str, bool)  # "explorer" | "inspector", visible
    viewChanged = Signal(str)  # the view now shown

    def __init__(self, prefs: Preferences | QSettings | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.prefs = Preferences.of(prefs) if prefs is not None else None
        self.docs = DocumentController(self)
        self.runs = RunController(self.docs, self)
        self.kind = DocumentKind(self)
        self.files = FileActions(self)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.view_bar = ViewBar(self)
        lay.addWidget(self.view_bar)
        self.view_buttons, self.view_group = self.view_bar.buttons, self.view_bar.group
        self.panels_btn, self.panels_menu = self.view_bar.panels_btn, self.view_bar.panels_menu
        self.more_btn, self.more_menu = self.view_bar.more_btn, self.view_bar.more_menu

        # Each container is in its place before it is filled: Qt styles a filled widget again, all of it, each
        # time it moves into another parent (the application's style sheet), and building the parts first and
        # then putting each into the next one up restyled most of the tab five times over.
        body = QWidget(self)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(12, 0, 12, 12)
        lay.addWidget(body, 1)
        # the timeline: a pane the whole width of the tab, above every view (and the banner)
        self.timeline = TimelineBar(self.docs, self.runs)
        rest = QWidget()
        rl = QVBoxLayout(rest)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.top = with_timeline(self.timeline, rest, body)
        bl.addWidget(self.top)
        self.banner = Banner()
        rl.addWidget(BannerSlot(self.banner, (0, 8, 0, 0)))
        self.views = QStackedWidget(rest)
        rl.addWidget(self.views, 1)

        # Views
        self.overview = OverviewView(self.docs, self.runs, self, self.views)
        self.xy = self.overview.full
        # double click: a duct opens in Dutos; equipment is edited beside the plot (elsewhere: in Tabela)
        self.overview.xy.open_table = lambda p: open_xy_item(self, p)
        self.overview.xy.menu_open_table = self.open_table
        self.overview.xy.menu_goto_text = self.goto_text
        self.table_view = _Slot()
        self.overview_sizes: list[int] = []

        # Workbench: Árvore | Edição over Ajuda Contextual (Visão Geral and Tabela), built in Tramo's slot
        self.work = PaneSplitter(Qt.Orientation.Vertical, self.overview.slot)
        self.overview.slot.layout().addWidget(self.work)
        self.work_top = PaneSplitter(Qt.Orientation.Horizontal, self.work)
        self.work.addWidget(self.work_top)
        self.work.setStretchFactor(0, 1)
        self.workbench = self.work
        self.tree = _tree(self)
        # Revealing from Tramo/Tabela opens a collapsed Árvore there; from Texto, the Texto tree opens.
        self.tree.revealing.connect(
            lambda: self.current_view() in WORKBENCH_VIEWS and self.set_panel_visible("explorer", True))
        self.table = TablePanel(self.docs, compact_help=False)
        self.table.goto_text = self.goto_text
        self.table.show_help = lambda: self.set_panel_visible("inspector", True)
        self.inspector = InspectorPanel(self.docs)
        self.work_top.add_pane("tree", self.tree, 0)
        self.work_top.add_pane("table", self.table, 1)
        self.table.setMinimumWidth(280)
        self.work.add_pane("help", self.inspector, 0)
        for name in VIEWS:  # the other views are built the first time they are shown or used
            self.views.addWidget(_Slot() if name in LAZY_VIEWS else self.view(name))

        self.xy_split = self.xy.split
        self.memory = LayoutMemory(self, {"top": self.top, "overview": self.overview.split, "xy": self.xy.split,
                                          "work": self.work, "work_top": self.work_top})
        self.memory.restore()
        self.overview.retranslate()
        self.tramo = TramoLayout(self)
        self.view_bar.set_ends()
        self.view_group.idClicked.connect(self.show_view_index)
        self.show_view(DEFAULT_VIEW)

        self.messages = TabMessages(self)
        self.docs.pathChanged.connect(self.titleChanged)
        self.docs.selectionChanged.connect(self._selection)
        self.docs.changed.connect(self.kind.look)
        self.retranslate()

    # ---- identity

    @property
    def path(self) -> Path | None:
        doc = self.docs.doc
        return doc.path if doc else None

    @property
    def dirty(self) -> bool:
        self.docs.flush()
        return bool(self.docs.doc and self.docs.doc.dirty) or _file_gone(self.docs.doc)

    def title(self) -> str:
        doc = self.docs.doc
        return doc.path.name if doc and doc.path else "—"

    def is_dirty_now(self) -> bool:
        """Unsaved state without flushing drafts (for repaints)."""
        return bool(self.docs.doc and self.docs.doc.dirty) or _file_gone(self.docs.doc)

    # ---- views and panels

    def view(self, name: str) -> QWidget:
        return getattr(self, {"table": "table_view", "text": "text_split"}.get(name, name))

    def show_view(self, name: str) -> None:
        self.show_view_index(VIEWS.index(name if name in self.kind.views else self.kind.views[0]))

    def show_view_index(self, index: int) -> None:
        self.docs.flush()  # drafts of the view being left are consolidated first
        name = VIEWS[index]
        build_view(self, name)
        if name in WORKBENCH_VIEWS:
            slot = self.overview.slot if name == "overview" else self.table_view
            if self.workbench.parent() is not slot:
                slot.layout().addWidget(self.workbench)
                self.workbench.show()
        place_xy(self, name)
        self.views.setCurrentIndex(index)
        self.view_buttons[name].setChecked(True)
        self.view_bar.refit()
        if name == "text":
            self.text.reveal(self.docs.selection)
        if hasattr(self, "tramo"):
            self.tramo.update()
        self.viewChanged.emit(name)

    def current_view(self) -> str:
        return VIEWS[self.views.currentIndex()]

    def panel_visible(self, name: str) -> bool:
        splitter, key = PANEL_KEYS[name]
        return not getattr(self, splitter).is_collapsed(key)

    def set_panel_visible(self, name: str, visible: bool) -> None:
        """Expand or collapse Árvore ("explorer") or Ajuda Contextual ("inspector")."""
        splitter, key = PANEL_KEYS[name]
        if not visible:
            self.docs.flush()  # apply drafts before hiding
        getattr(self, splitter).set_collapsed(key, not visible)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self.memory.apply_sizes()

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        if hasattr(self, "tramo"):
            self.tramo.update()

    # ---- navigation

    def open_table(self, pointer: str) -> None:
        self.docs.select(pointer)
        self.show_view("table")

    def focus_edit(self, pointer: str) -> None:
        """Select ``pointer`` and put the focus on Edição without leaving the current view."""
        self.docs.select(pointer)
        self.work_top.set_collapsed("table", False)
        self.table.view.setFocus()

    def goto_text(self, pointer: str) -> None:
        self.docs.select(pointer, reveal=False)
        self.show_view("text")
        self.text.reveal(pointer)

    def goto_issue(self, pointer: str, offset: int | None) -> None:
        self.show_view("text")
        if offset is not None:
            self.text.reveal_offset(offset)
        else:
            self.text.reveal(nearest(self.docs, pointer))  # the problem may be that something is missing

    def _selection(self, pointer: str, _reveal: bool) -> None:
        if self.current_view() == "text" and not self.text.has_pending:
            self.text.reveal(pointer)

    # ---- file commands (also used by the views inside the tab)

    def open(self, path: str | Path) -> bool:
        ok = self.docs.open(path)
        if ok:
            self.remember.emit(self.docs.doc.path)
        return ok

    def save(self) -> bool:
        if self.docs.doc and self.docs.doc.path is None:
            return self.save_as()
        return self.docs.save()

    def save_as(self) -> bool:
        if not self.docs.doc:
            return False
        start = str(self.docs.doc.path or Path.home())
        path, _ = QFileDialog.getSaveFileName(self, tr("dialog.saveAs.title"), start, tr("dialog.open.filter"))
        if not path:
            return False
        ok = self.docs.save(path)
        if ok:
            self.remember.emit(self.docs.doc.path)
        return ok

    def maybe_close(self) -> bool:
        """True when the tab may close: saved, discarded, or nothing to lose."""
        if not self.dirty:
            return True
        doc = self.docs.doc
        text = (tr("dialog.unsaved.text", name=self.title()) if doc is not None and doc.dirty
                else tr("dialog.fileGone.text", name=self.title()))
        answer = QMessageBox.question(
            self, tr("dialog.unsaved.title"), text,
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def shutdown(self) -> None:
        self.runs.shutdown()

    # ---- theme and language

    def apply_theme(self) -> None:  # a view built later is built in the current theme
        self.tree.view.viewport().update()  # domain icons follow the theme
        if built_part(self, "text_tree") is not None:
            self.text_tree.view.viewport().update()
        self.table.refresh(keep_page=True)
        if built_part(self, "sections") is not None:
            self.sections.refresh()  # icons and drawing follow the theme

    def retranslate(self) -> None:
        self.view_bar.set_texts()
        self.table.set_title(tr("table.title"))
        for sp in (self.top, self.work, self.work_top, self.xy.split, *(built_part(self, n) for n in (
                "text_split", "fluids_main", "fluids_split"))):
            if sp is not None:
                sp.refresh_labels()
        if built_part(self, "summary") is not None:
            self.summary.refresh()
