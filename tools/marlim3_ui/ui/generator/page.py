"""Gerador de casos, laid out as input → options → output → run.

::

    Entrada   Caso base: …/base.mr3                          ┌Pré-visualização──────┐
    Opções    Modo (•) Combinação ( ) Agrupado ( ) Misto     │ 25 casos             │
              Chaves [1] Linhas [5]        [+][⧉][×][⇅]     │ 1. base_1 …          │
              ┌grid: one column per key─────────────────┐    │ …                    │
              └─────────────────────────────────────────┘    │                      │
              ┌Coluna 1: caminho, relação, chave/valor, sequência┐                   │
    Saída     Diretório […]  Nome dos casos […]  %n %k1 …    │                      │
    [Gerar] [progress] [Cancelar]                     [⋯]    │ [‹ Anterior][Próx ›] │

The grid holds only values, in the units of Preferências (the headers name them); the column state
and the rules live in ``app/viewmodels/generator.py``. The base is a copy of the current revision,
unsaved edits included; it is never modified or run.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QRadioButton, QScrollArea,
    QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from ...app.services import INPUT, TOOL, VALUE, services
from ...app.viewmodels.generator import MAX_COLUMNS, GeneratorViewModel, pointers
from ...core import study as st
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable, UnitAware
from ..table_tools import TableTools
from ..widgets import (FlowLayout, PaneSplitter, PanesButton, WhenShown, context_menu, engine_unit, icon_button,
                       remember_panes)
from .grid import ValueGrid
from .inspector import ColumnInspector
from .preview import PreviewPanel
from .run import RunRow

SECTIONS = ("input", "options", "output")


class GeneratorPage(UnitAware, Retranslatable, QWidget):
    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        self.svc = services()
        self.vm = GeneratorViewModel(self, unit_of=lambda pointer: engine_unit(docs, pointer))
        self._loading = False
        self.titles = {k: QLabel(objectName="sectionTitle") for k in SECTIONS}

        self.base_label = QLabel(objectName="muted", wordWrap=True)
        self.grid = ValueGrid()
        self.grid.currentCellChanged.connect(lambda _r, c, *_: self._select_column(c))
        self.grid.edited.connect(self._schedule)
        self.grid.error.connect(lambda message: self.svc.problem.emit(VALUE, message))
        self.grid.rowsNeeded.connect(lambda n: self.n_rows.setValue(max(n, self.n_rows.value())))
        context_menu(self.grid, self.build_grid_menu)
        # Column items (sequence, duplicate, remove) first, then show/hide, fit and wrap; copy/paste stay the grid's.
        self.grid_tools = TableTools(self.grid, "generator", copy=False, header_menu=self.build_header_menu)
        self.inspector = ColumnInspector(self.vm, self.grid, self.base)
        self.grid.series = self.inspector.series  # a series typed in a cell
        self.inspector.changed.connect(self._schedule)
        for edited in (self.grid.edited, self.inspector.changed):  # a text refused before was typed again
            edited.connect(lambda: self.svc.settled.emit(VALUE, ""))
        self.inspector.error.connect(self.grid.error)
        self.vm.headersChanged.connect(self._headers)
        self.vm.targetsChanged.connect(self.apply_units)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.addWidget(self.titles["input"], 1)
        self.panels_btn = PanesButton(lambda: [(self.split, "preview")])  # ▥, as in the other pages
        head.addWidget(self.panels_btn)
        ll.addLayout(head)
        ll.addWidget(self.base_label)
        ll.addSpacing(8)
        ll.addWidget(self.titles["options"])
        ll.addLayout(self._toolbar())
        work = QSplitter(Qt.Orientation.Vertical)
        work.setChildrenCollapsible(False)
        work.addWidget(self.grid)
        scroll = QScrollArea(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
        scroll.setWidget(self.inspector)
        work.addWidget(scroll)
        work.setStretchFactor(0, 3)
        work.setStretchFactor(1, 2)
        ll.addWidget(work, 1)
        ll.addSpacing(8)
        ll.addWidget(self.titles["output"])
        out = QFormLayout()
        self.directory, self.template = QLineEdit(), QLineEdit()
        self.directory_label, self.template_label = QLabel(), QLabel()
        self.syntax = QLabel(objectName="muted", wordWrap=True)
        out.addRow(self.directory_label, self.directory)
        out.addRow(self.template_label, self.template)
        out.addRow("", self.syntax)
        ll.addLayout(out)
        self.run_row = RunRow(self)
        ll.addWidget(self.run_row)

        self.preview_panel = PreviewPanel(self.vm)
        self.preview_panel.pageRequested.connect(self._page)
        self.split = split = PaneSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.add_pane("preview", self.preview_panel, 2)
        split.setStretchFactor(0, 3)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 8, 4, 4)
        outer.addWidget(split)
        remember_panes(split, self.svc.prefs, "generator")

        # what the tests and older callers reach directly
        self.cells, self.set_cell = self.grid.cells, self.grid.set_cell
        self.copy_cells, self.paste_cells, self.clear_cells = (self.grid.copy_cells, self.grid.paste_cells,
                                                               self.grid.clear_cells)
        ins = self.inspector
        self.insp, self.path, self._suggest, self.seq = ins, ins.path, ins.suggest, ins.seq
        self.match_cb, self.match_key, self.match_value = ins.match_cb, ins.match_key, ins.match_value
        self._search, self._path_edited, self._fill_sequence = ins.search, ins._path_edited, ins.fill_sequence
        self.show_sequence = ins.show_sequence
        self.preview, self.total_label = self.preview_panel.list, self.preview_panel.total_label
        self.generate, self.generate_btn = self.run_row.generate, self.run_row.generate_btn
        self.columns = self.vm.columns

        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self.update_preview)
        self.n_cols.valueChanged.connect(self._resize)
        self.n_rows.valueChanged.connect(self._resize)
        self.mode_group.buttonToggled.connect(self._mode_changed)
        for w in (self.directory, self.template):
            w.textChanged.connect(self._schedule)
        self._base_later = WhenShown(self, self._base_changed)  # hidden: the list follows on the next show
        docs.pathChanged.connect(self._base_later)
        docs.changed.connect(WhenShown(self, self._schedule))
        self._resize()
        self.retranslate()

    def _toolbar(self) -> FlowLayout:
        """Modo, Chaves, Linhas and the column commands, above the grid."""
        bar = FlowLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {key: QRadioButton() for key in st.MODES}
        self.mode_label, self.keys_label, self.rows_label = QLabel(), QLabel(), QLabel()
        mode = QWidget()
        ml = QHBoxLayout(mode)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.addWidget(self.mode_label)
        for rb in self.mode_buttons.values():
            self.mode_group.addButton(rb)
            ml.addWidget(rb)
        self.mode_buttons["combination"].setChecked(True)
        bar.addWidget(mode)
        self.n_cols = QSpinBox(minimum=1, maximum=MAX_COLUMNS, value=1)
        self.n_rows = QSpinBox(minimum=1, maximum=st.SEQUENCE_LIMIT, value=5)
        for label, spin in ((self.keys_label, self.n_cols), (self.rows_label, self.n_rows)):
            box = QWidget()
            bl = QHBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(label)
            bl.addWidget(spin)
            bar.addWidget(box)
        self.column_buttons = {
            "add": icon_button("add"), "duplicate": icon_button("copy"), "remove": icon_button("remove"),
            "sequence": icon_button("sort")}
        b = self.column_buttons
        b["add"].clicked.connect(lambda: self.n_cols.setValue(self.n_cols.value() + 1))
        b["duplicate"].clicked.connect(lambda: self.duplicate_column(self._current()))
        b["remove"].clicked.connect(lambda: self.remove_column(self._current()))
        b["sequence"].clicked.connect(lambda: self.inspector.show_sequence())
        for btn in b.values():
            bar.add_trailing(btn)
        return bar

    # ---------------------------------------------------------------- base and grid

    def base(self):
        doc = self.docs.doc
        value = doc.value if doc is not None and doc.visual_ok else None
        return value if isinstance(value, dict) else None

    def _base_changed(self) -> None:
        doc, base = self.docs.doc, self.base()
        if doc is None:
            self.base_label.setText(tr("gen.noBase"))
        else:
            self.base_label.setText(tr("gen.baseText", path=doc.path or "—"))
            if doc.path is not None:
                self.directory.setPlaceholderText(st.default_directory(doc.path.name))
        self._suggest.setStringList(pointers(base) if base is not None else [])
        self.inspector.loading = True  # a new list resets the field: give the current column its path back
        self.path.setEditText(self.vm.columns[self._current()]["path"])
        self.inspector.loading = False
        self.apply_units()  # the model tells the units of the keys
        self._schedule()

    def apply_units(self) -> None:
        """The same values in the units shown now (Preferências, another model, other targets)."""
        moved = self.vm.restate(self.grid.cells)
        for col, cells in moved.items():
            self.grid.set_column(col, cells)
        if moved:
            self._headers()
            self._select_column(self._current())  # the value sought

    def _resize(self) -> None:
        if self._loading:
            return
        added = self.vm.resize(self.n_cols.value())
        self.grid.blockSignals(True)
        self.grid.setColumnCount(len(self.vm.columns))
        self.grid.setRowCount(self.n_rows.value())
        self.grid.blockSignals(False)
        self._headers()
        if added:  # the new key is the one the user is about to fill in
            self.grid.setCurrentCell(max(0, self.grid.currentRow()), len(self.vm.columns) - 1)
        elif self.grid.currentColumn() < 0:
            self.grid.setCurrentCell(0, 0)
        self._select_column(max(0, self.grid.currentColumn()))
        self._schedule()

    def _headers(self) -> None:
        labels = self.vm.headers(self.mode())
        if self.grid.columnCount() != len(labels):  # the columns changed before the grid did
            self.grid.blockSignals(True)
            self.grid.setColumnCount(len(labels))
            self.grid.blockSignals(False)
        self.grid.setHorizontalHeaderLabels([text for text, _g in labels])
        for i, (_text, grouped) in enumerate(labels):  # varies together with the column before it
            item = self.grid.horizontalHeaderItem(i)
            item.setIcon(icons.icon("link", "accent") if grouped else QIcon())
            item.setToolTip(tr("gen.rel.grouped") if grouped else "")
        n = len(self.vm.columns)
        self.column_buttons["duplicate"].setEnabled(n < MAX_COLUMNS)
        self.column_buttons["remove"].setEnabled(n > 1)

    def mode(self) -> str:
        return next(k for k, b in self.mode_buttons.items() if b.isChecked())

    def _mode_changed(self, *_a) -> None:
        self._select_column(max(0, self.grid.currentColumn()))
        self._headers()
        self._schedule()

    def _current(self) -> int:
        return max(0, min(self.grid.currentColumn(), len(self.vm.columns) - 1))

    def _select_column(self, col: int) -> None:
        if self.vm.columns and col >= 0:
            self.inspector.show_column(min(col, len(self.vm.columns) - 1), self.mode() == "mixed")

    # ---------------------------------------------------------------- columns

    def build_grid_menu(self, pos) -> QMenu:
        idx = self.grid.indexAt(pos)
        if idx.isValid() and not self.grid.selectionModel().isSelected(idx):
            self.grid.setCurrentCell(idx.row(), idx.column())
        menu = QMenu(self)
        menu.addAction(tr("table.copy"), self.grid.copy_cells)
        menu.addAction(tr("table.paste"), self.grid.paste_cells)
        menu.addAction(tr("gen.menu.clear"), self.grid.clear_cells)
        menu.addSeparator()
        return self.build_header_menu(None, menu, self._current())

    def build_header_menu(self, pos, menu: QMenu | None = None, col: int | None = None) -> QMenu | None:
        """The column items; from the header, for the column under ``pos``."""
        if col is None:
            col = self.grid.horizontalHeader().logicalIndexAt(pos)
            if col < 0:
                return None
            self.grid.setCurrentCell(max(0, self.grid.currentRow()), col)
        menu = menu or QMenu(self)
        menu.addAction(tr("gen.menu.sequence"), self.inspector.show_sequence)
        menu.addAction(tr("gen.menu.duplicate"), lambda: self.duplicate_column(col)).setEnabled(
            len(self.vm.columns) < MAX_COLUMNS)
        menu.addAction(tr("gen.menu.remove"), lambda: self.remove_column(col)).setEnabled(len(self.vm.columns) > 1)
        return menu

    def duplicate_column(self, col: int) -> None:
        values = self.grid.values()
        if self.vm.duplicate(col, values):
            self._set_columns(values, col + 1)

    def remove_column(self, col: int) -> None:
        values = self.grid.values()
        if self.vm.remove(col, values):
            self._set_columns(values, min(col, len(self.vm.columns) - 1))

    def _set_columns(self, values: list[list[str]], current: int) -> None:
        self._loading = True
        self.n_cols.setValue(len(self.vm.columns))
        self._loading = False
        self.grid.setColumnCount(len(self.vm.columns))
        self.grid.set_values(values)
        self._headers()
        self.grid.setCurrentCell(max(0, self.grid.currentRow()), current)
        self._select_column(current)

    # ---------------------------------------------------------------- configuration

    def build_config(self) -> st.StudyConfig:
        return self.vm.config(self.base(), self.docs.schema, self.directory.text(), self.mode(),
                              self.template.text(), self.grid.values())

    def load_config(self, cfg: st.StudyConfig) -> None:
        values = self.vm.load(cfg)
        self.columns = self.vm.columns
        self._loading = True
        self.directory.setText(cfg.directory)
        self.template.setText(cfg.nameTemplate)
        self.mode_buttons[cfg.mode].setChecked(True)
        self.n_cols.setValue(len(self.vm.columns))
        self.n_rows.setValue(max([len(c) for c in values] + [1]))
        self._loading = False
        self._resize()
        self.grid.set_values(values, clear=True)
        self._select_column(0)

    def save_config(self) -> None:
        doc = self.docs.doc
        if doc is None or doc.path is None:
            self.svc.problem.emit(INPUT, tr("gen.noBasePath"))
            return
        try:
            path = st.save_config(self.build_config(), doc.path)
        except (st.StudyError, OSError) as e:
            self.svc.problem.emit(TOOL, str(e))
            return
        self.svc.settled.emit(TOOL, "")
        self.svc.notice.emit(tr("gen.saved", path=path))

    def open_config(self) -> None:
        doc = self.docs.doc
        start = str(doc.path.parent) if doc and doc.path else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, tr("gen.openConfig"), start, "JSON (*.json)")
        if path:
            try:
                self.load_config(st.load_config(Path(path)))
            except st.StudyError as e:
                self.svc.problem.emit(TOOL, str(e))
            else:
                self.svc.settled.emit(TOOL, "")

    # ---------------------------------------------------------------- preview and run

    def _schedule(self) -> None:
        if not self._loading:
            self._timer.start()

    def update_preview(self) -> None:
        base, doc = self.base(), self.docs.doc
        if base is None:
            self.preview_panel.show_error(tr("gen.noBase"), kind="info")
            return
        try:
            plan, cases = self.vm.preview(self.build_config(), base, doc.path.name if doc.path else "base.mr3")
        except st.StudyError as e:
            self.preview_panel.show_error(str(e))
            return
        self.preview_panel.show_plan(plan, cases)

    def _page(self, delta: int) -> None:
        self.vm.page_index = max(0, self.vm.page_index + delta)
        self.update_preview()

    def set_busy(self, busy: bool) -> None:
        for w in (self.grid, self.inspector):
            w.setEnabled(not busy)

    def retranslate(self) -> None:
        for key, label in self.titles.items():
            label.setText(tr("gen.section." + key))
        self.split.refresh_labels()
        self.mode_label.setText(tr("gen.mode"))
        for key, rb in self.mode_buttons.items():
            rb.setText(tr("gen.mode." + key))
        self.keys_label.setText(tr("gen.keys"))
        self.rows_label.setText(tr("gen.rows"))
        for key, btn in self.column_buttons.items():
            btn.setToolTip(tr("gen.tool." + key))
            btn.setAccessibleName(tr("gen.tool." + key))
        self.directory_label.setText(tr("gen.directory"))
        self.template_label.setText(tr("gen.template"))
        self.syntax.setText(tr("gen.syntax"))
        self._base_changed()
        self._headers()
