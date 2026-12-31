"""Resultados: case folders, Tendências, Perfis, Resumo permanente, CSV and images.

Loading runs in the background; every request carries an id and a response
older than the current selection is dropped (A32).
"""

from __future__ import annotations

import json
from collections import OrderedDict
import os
import threading
from collections.abc import Callable
from functools import partial
from typing import Any, NamedTuple
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea, QSlider, QStackedWidget,
    QTabWidget, QTableView, QTreeView, QVBoxLayout, QWidget,
)

from .live import Retranslatable, Themed, UnitAware, say
from ..app import preferences as pref
from ..core import dat
from ..core import flow_patterns as fp
from ..core import results as results_mod
from ..core import results_service as rs
from ..core import unit_system as us
from ..core.calculated import MARK, Calculator
from ..core.case_model import ModelStore, shown_patterns
from ..core import measured as ms
from ..core.i18n import tr
from . import icons, tasks
from .charts import KeptCurves, MultiAxisPlot, series_colors, series_style
from .plotting import save_image_dialog
from .run_controller import export_tplppl
from ..app.services import FILE, RESULTS, TOOL, services
from .calculated import CalculatedOptions, refresh_calculator
from .calculated import notes as calculated_notes
from .components.search_field import SearchField
from .measured import MeasuredData, Run, same_variable
from .table_tools import TableTools
from .components.icon_label import IconLabel
from .results_parts import (
    OptionsDrawer, ResultsEmpty, no_instants, profiles_unread, swatch, unread_notes,
)
from .components.segmented import SegmentedControl
from .edit.timeline import StaticModel, TimelineBar, with_timeline
from ..core.jobs import Job
from .time_unit import TimeLabel, TimeUnitBox, time_text, time_unit
from .widgets import (
    ElidingComboBox, PaneSplitter, PaneRef, Panel, PanesButton, alive, connect_while, context_menu, icon_button,
    plain, plain_tip, remember_panes, swap_in,
)

LINES = ("production", "service")
TREND_MEMORY = 256 * 2**20  # bytes of trend files kept in memory (each case of each model)
CELL_BYTES = 40  # a value read from a trend file: a Python float and its place in the row


def trend_bytes(ds: dat.Dataset) -> int:
    """About the memory a trend file read takes."""
    return len(ds.rows) * len(ds.columns) * CELL_BYTES


# ---------------------------------------------------------------- shared pieces


class DatasetModel(QAbstractTableModel):
    """Read-only numeric table, paged lazily by Qt.

    ``transposed`` lists one variable per row (Variável, one value column per
    data row, Unidade), which reads better for the steady-state summary.
    """

    def __init__(self, parent=None, transposed: bool = False):
        super().__init__(parent)
        self.ds: dat.Dataset | None = None
        self.transposed = transposed

    def set_dataset(self, ds: dat.Dataset | None) -> None:
        self.beginResetModel()
        self.ds = ds
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid() or self.ds is None:
            return 0
        return len(self.ds.columns) + len(self.ds.metrics) if self.transposed else len(self.ds.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        if parent.isValid() or self.ds is None:
            return 0
        return self._values() + 2 if self.transposed else len(self.ds.columns)

    def _values(self) -> int:
        """Value columns of the transposed table: one per data row (one for metrics alone)."""
        assert self.ds is not None
        return max(len(self.ds.rows), 1 if self.ds.metrics else 0)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole or self.ds is None:
            return None
        if self.transposed:
            if orientation == Qt.Vertical:
                return str(section + 1)
            last = self._values() + 1
            if section == 0:
                return tr("results.col.variable")
            if section == last:
                return tr("results.col.unit")
            return tr("results.col.value") if self._values() == 1 else f"{tr('results.col.value')} {section}"
        if orientation == Qt.Horizontal:
            return self.ds.columns[section].name if section < len(self.ds.columns) else None
        return str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if self.ds is None or role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        if self.transposed:
            if index.row() >= len(self.ds.columns):  # the lines "name = value unit" below the table
                m = self.ds.metrics[index.row() - len(self.ds.columns)]
                if role == Qt.ToolTipRole:
                    return plain_tip(m.label)
                if index.column() == 0:
                    return m.label
                if index.column() == self._values() + 1:  # "(m3)" in the file, "m3" like the columns' units
                    return m.unit[1:-1] if m.unit.startswith("(") and m.unit.endswith(")") else m.unit
                return f"{m.value:.10g}" if index.column() == 1 else ""
            col = self.ds.columns[index.row()]
            if role == Qt.ToolTipRole:
                return plain_tip(col.name)
            if index.column() == 0:
                return dat.variable_name(col)
            if index.column() == self._values() + 1:
                return col.unit
            row = self.ds.rows[index.column() - 1]
            return f"{row[index.row()]:.10g}" if index.row() < len(row) else ""
        if role == Qt.DisplayRole:
            v = self.ds.rows[index.row()][index.column()]
            return f"{v:.10g}"
        return None


class DatasetDetails(UnitAware, QWidget):
    """Metadata, partial warning, read-only table and CSV export under a chart; the values in the units
    shown (Preferências › Unidades), in the table, its copies and the CSV."""

    def __init__(self, parent: QWidget | None = None, transposed: bool = False):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.meta = plain(QLabel(objectName="muted"))
        self.meta.setWordWrap(True)
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.partial = IconLabel(wrap=True)
        self.csv_btn = say(QPushButton(), setText="results.csv")
        self.csv_btn.clicked.connect(self._csv)
        row.addWidget(self.meta, 1)
        row.addWidget(self.csv_btn)
        lay.addLayout(row)
        lay.addWidget(self.partial)
        self.model = DatasetModel(self, transposed)
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.view.horizontalHeader().setDefaultSectionSize(130)
        # Data files have many columns: they keep their widths and scroll unless "fit to width" is chosen.
        self.tools = TableTools(self.view, "results.summary" if transposed else "results.data", dynamic=True,
                                fit=transposed)
        lay.addWidget(self.view, 1)
        self._converting = 0  # the latest conversion asked for (older ones are dropped)
        self.set_dataset(None)

    def apply_units(self) -> None:
        self._show(self.source)

    def _show(self, ds: dat.Dataset | None) -> None:
        """The table in the units shown; a large one is converted on a worker (the window stays live)."""
        self._converting += 1
        if ds is None or len(ds.rows) * max(1, len(ds.columns)) <= CONVERT_ON_WORKER:
            self.model.set_dataset(us.shown_dataset(ds) if ds is not None else None)
            return
        token, system = self._converting, us.current()
        self.model.set_dataset(None)

        def done(shown: dat.Dataset) -> None:
            if token == self._converting and self.source is ds:
                self.model.set_dataset(shown)
                self.csv_btn.setEnabled(bool(shown.columns or shown.metrics))

        self.csv_btn.setEnabled(False)
        tasks.run(lambda: us.shown_dataset(ds, system), done, lambda e: services().error.emit(str(e)), owner=self)

    def set_dataset(self, ds: dat.Dataset | None, state_note: str = "") -> None:
        self.source = ds  # as the engine wrote it
        self._show(ds)
        if self.model.ds is not None or ds is None:  # else enabled once converted
            self.csv_btn.setEnabled(ds is not None and bool(ds.columns or ds.metrics))
        if ds is None:
            self.meta.setText("")
            self.partial.hide()
            return
        md = ds.metadata
        bits = [Path(ds.file).name]
        if md.label:
            bits.append(f"{tr('results.label')}: {md.label}")
        if md.length is not None:
            bits.append(f"{tr('results.length')}: {md.length:g} m")
        if md.cell_index is not None:
            bits.append(f"{tr('results.cell')}: {md.cell_index:g}")
        if md.version:
            bits.append(f"{tr('results.version')}: {md.version}")
        if md.input_path:
            bits.append(f"{tr('results.input')}: {md.input_path}")
        if ds.encoding != "utf-8":
            bits.append(ds.encoding)
        self.meta.setText("  ·  ".join(bits))
        self.meta.setToolTip(plain_tip(ds.file + "\n" + "\n".join(md.lines[:20])))
        if ds.partial or ds.error:
            text = tr("results.partial", rows=ds.incomplete_rows)
            if ds.error:
                text += f" — {ds.error}"
            if state_note:
                text += f" — {state_note}"
            self.partial.set_message("warning", text)
            self.partial.show()
        else:
            self.partial.hide()

    def _csv(self) -> None:
        ds = self.model.ds
        if ds is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("results.csv"), Path(ds.file).with_suffix(".csv").name,
                                              "CSV (*.csv)")
        if path:
            def write() -> None:
                dat.write_csv(path, dat.csv_rows(ds))  # the whole file, not just the visible curve/instant

            svc = services()  # on a worker: a large file takes seconds
            tasks.run(write, lambda _: svc.settled.emit(FILE, ""), lambda e: svc.problem.emit(FILE, str(e)))


CONVERT_ON_WORKER = 200_000  # cells: a larger table is converted to the units shown off the GUI thread


def _job_note(folder: Path) -> str:
    """When the folder's last job did not complete, say so next to partial data."""
    for job in services().jobs.visible():
        if Path(job.output) == folder and job.shown_state == "partial":
            return tr("status.partialCount", count=job.failedCases)
        if Path(job.output) == folder and job.state != "completed":
            _icon, _r, key = results_mod.DISPLAY.get(job.state, results_mod.DISPLAY["pending"])
            return tr(key)
    return ""


def _variables(columns: list[dat.Column], skip) -> list[dat.Column]:
    return [c for c in columns if not skip(c.name)]


def _default_variable(names: list[str]) -> list[str]:
    for n in names:
        if dat.fold(n).startswith(("pressao", "pressure")):
            return [n]
    return names[:1]


# ---------------------------------------------------------------- page


VIEW_KEYS = (("trends", "results.tab.trends"), ("profiles", "results.tab.profiles"), ("pt", "results.tab.pt"),
             ("flow3d", "results.tab.flow3d"), ("cooldown", "results.tab.cooldown"), ("summary", "results.tab.summary"),
             ("parametric", "results.tab.parametric"), ("parametric-profiles", "results.tab.parametricProfiles"))

WITH_INSTANT = ("profiles", "pt", "flow3d")  # they show one instant, marked on the timeline


class _View:
    """A view of the workspace, built the first time it is shown or used: ``ws.profiles`` builds Perfis."""

    def __set_name__(self, owner: type, name: str) -> None:
        self.key = name.replace("_", "-")  # parametric_profiles: "parametric-profiles"

    def __get__(self, ws, owner=None):  # noqa: ANN001 - a ResultsWorkspace
        return self if ws is None else view_of(ws, self.key)


def view_of(ws: ResultsWorkspace, key: str) -> QWidget:
    """The view ``key`` of ``ws`` (``VIEW_KEYS``), built now in its placeholder's place if never used before."""
    view = built_view(ws, key)
    if view is None:
        view = ws.__dict__[key.replace("-", "_")] = _make_view(key, ws)
        swap_in(ws.tabs, view_index(key), view)
    return view


def built_view(ws: ResultsWorkspace, key: str) -> QWidget | None:
    """The view ``key`` of ``ws`` if it was built; nothing is built to answer."""
    return ws.__dict__.get(key.replace("-", "_"))


def view_index(key: str) -> int:
    return next(i for i, (k, _text) in enumerate(VIEW_KEYS) if k == key)


def _make_view(key: str, ws: ResultsWorkspace) -> QWidget:
    if key == "trends":
        return TrendsView(ws)
    if key == "profiles":
        return ProfilesView(ws)
    if key == "summary":
        return SummaryResultsView(ws)
    if key == "flow3d":
        from .results_3d import FlowSceneView

        return FlowSceneView(ws)
    if key == "cooldown":
        from .results_cooldown import CooldownView

        return CooldownView(ws)
    from .results_parametric import ParametricView  # they build on _ChartTab, below
    from .results_parametric_profiles import ParametricProfilesView
    from .results_pt import PTProfilesView

    kind = {"pt": PTProfilesView, "parametric": ParametricView}.get(key, ParametricProfilesView)
    return kind(ws)


class ResultsWorkspace(Retranslatable, Themed, QWidget):
    """One Resultados tab: the timeline, Pastas / casos and the charts, in panes like a model tab.

    ``linked``: the tab follows the model open in Modelos (its last run's folder, else where it will
    be written), refreshes when that model's run ends, and starts with Pastas / casos hidden.
    Otherwise folders and files are added by hand to compare cases, and the timeline shows the model
    of the case chosen in the list (named in the folder's run manifest).
    """

    viewChanged = Signal(str)
    trends = _View()  # Tendências
    profiles = _View()  # Perfis
    pt = _View()  # Perfis pT
    flow3d = _View()  # 3D
    cooldown = _View()  # Resfriamento
    summary = _View()  # Resumo permanente
    parametric = _View()  # Análise paramétrica
    parametric_profiles = _View()  # Perfis paramétricos

    def __init__(self, docs, window, linked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.window_ = window
        self.linked = linked
        self.mode = "linked" if linked else "folders"
        self.svc = services()
        self.results = rs.ResultSet()
        self.store = rs.ProfileStore()  # Perfis, Perfis pT and 3D: each profile file read once, kept until it changes
        self.calculator_problem = ""  # why the user's calculations or the hydrate curve were not read
        self.models = ModelStore()  # the model of each case: what its flow pattern numbers mean
        self._auto_added: set[str] = set()
        self.defaulted_for: tuple = ()  # the cases the view was last chosen for (``_default_view``)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)

        self.link = _ModelLink(self) if linked else None  # follows the model open in Modelos
        self.source = None if linked else _CaseSource(self)  # the model and run of the chosen case
        if self.source is None:  # the open model and the run of its tab
            self.timeline = TimelineBar(docs, lambda: getattr(window.current_tab(), "runs", None))
            self.timeline.request_refresh()  # built after the model was read: filled when shown
        else:
            self.timeline = TimelineBar(self.source.model, lambda: self.source)

        self.timeline.canvas.time_unit = time_unit

        # Pastas / casos, top to bottom: Adicionar (files, a folder, a typed path) · the cases (checked ones
        # are drawn) · O caso selecionado (remove it from the list, convert it to TPL/PPL)
        self.add_title = QLabel(objectName="muted")
        self.import_files_btn = QPushButton(icons.icon("file"), tr("results.importFiles"))
        self.import_files_btn.clicked.connect(self._import_files)
        self.import_folder_btn = QPushButton(icons.icon("open-folder"), tr("results.importFolder"))
        self.import_folder_btn.clicked.connect(self._import_folders)
        self.folder_edit = QLineEdit(placeholderText=tr("results.folder.placeholder"))
        self.folder_edit.returnPressed.connect(lambda: _add_typed(self))  # a folder typed or pasted
        self.folder_edit.textEdited.connect(lambda _text: self.svc.settled.emit(RESULTS, ""))  # another one
        self.pick_btn = QPushButton(icons.icon("add"), tr("results.addTyped"))
        self.pick_btn.clicked.connect(lambda: _add_typed(self) if self.folder_edit.text().strip() else self._pick())
        self.refresh_btn = QPushButton(tr("results.refresh"))  # the page's Atualizar does it: kept hidden
        self.refresh_btn.clicked.connect(self.refresh)
        self.refresh_btn.hide()
        self.selected_title = QLabel(objectName="muted")
        self.tplppl_btn = QPushButton(icons.icon("tplppl"), tr("results.tplppl"))
        self.tplppl_btn.clicked.connect(self._tplppl)
        self.cancel_tplppl_btn = QPushButton(tr("bar.tplpplCancel"))
        self.cancel_tplppl_btn.clicked.connect(self.svc.cancel_tplppl)
        bar = QHBoxLayout()
        for w in (self.import_files_btn, self.import_folder_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        path_row = QHBoxLayout()
        path_row.addWidget(self.folder_edit, 1)
        path_row.addWidget(self.pick_btn)
        tools_row = QHBoxLayout()
        self.remove_case_btn = QPushButton(icons.icon("remove"), tr("results.removeCase"))
        self.remove_case_btn.clicked.connect(self._remove_current)
        self.remove_case_btn.setVisible(not linked)
        for w in (self.remove_case_btn, self.tplppl_btn, self.cancel_tplppl_btn):
            tools_row.addWidget(w)
        tools_row.addStretch(1)
        if linked:  # the folder is the model's: nothing to import or type here
            importing: tuple[QWidget, ...] = (self.add_title, self.import_files_btn, self.import_folder_btn,
                                              self.folder_edit, self.pick_btn)
            for widget in importing:
                widget.hide()

        self.tabs = QStackedWidget()  # the views (VIEW_KEYS), switched from the page's tab strip
        for _key in VIEW_KEYS:  # each built the first time it is shown with cases, or used (``view_of``)
            self.tabs.addWidget(QWidget())
        self.tabs.currentChanged.connect(self._view_changed)
        self.empty = ResultsEmpty(self._import_folders, self._import_files)
        self.empty.foldersChosen.connect(self.add_folders)
        self.empty.filesChosen.connect(self._add_files)
        self.no_model = QLabel(tr("results.noModel"), objectName="muted")  # linked, with no model open
        self.no_model.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_model.setWordWrap(True)
        self.views = QStackedWidget()
        self.views.addWidget(self.empty)
        self.views.addWidget(self.tabs)
        self.views.addWidget(self.no_model)

        self.cases_panel = Panel(tr("results.cases"))
        self.cases_list = QListWidget()
        self.cases_list.setWordWrap(True)  # paths wrap; no horizontal scrolling
        self.cases_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cases_list.itemChanged.connect(self._case_toggled)
        if self.source is not None:
            self.cases_list.currentItemChanged.connect(lambda *_a: self.source.update())
        context_menu(self.cases_list, self.build_case_menu)
        self.cases_hint = QLabel(objectName="muted")
        self.cases_hint.setWordWrap(True)
        self.cases_list.currentItemChanged.connect(lambda *_a: _selection_state(self))
        cp = QWidget()
        cl = QVBoxLayout(cp)
        cl.setContentsMargins(8, 8, 8, 8)
        cl.addWidget(self.add_title)
        cl.addLayout(bar)
        cl.addLayout(path_row)
        cl.addSpacing(6)
        cl.addWidget(self.cases_hint)
        cl.addWidget(self.cases_list, 1)
        cl.addWidget(self.selected_title)
        cl.addLayout(tools_row)
        self.cases_panel.body_layout.addWidget(cp)
        self.cases_panel.setMinimumWidth(280)

        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("cases", self.cases_panel, 1)
        self.split.addWidget(self.views)
        self.split.setStretchFactor(1, 4)
        self.split.setSizes([340, 1100])
        self.top = with_timeline(self.timeline, self.split)  # the timeline pane over everything
        lay.addWidget(self.top, 1)
        prefs = self.svc.prefs
        remember_panes(self.top, prefs, f"results.{self.mode}.top")
        saved = prefs.get(pref.PANE_COLLAPSED.of(f"results.{self.mode}"))
        # Caso atual: Pastas / casos always starts hidden (the case is the open model's); folders: as left
        hidden = ["cases"] if linked else saved if prefs.contains(pref.PANE_COLLAPSED.of(f"results.{self.mode}")) else []
        self.split.restore(prefs.get(pref.PANE_SIZES.of(f"results.{self.mode}")), hidden)
        self.split.splitterMoved.connect(lambda *_a: _save_state(self.split, f"results.{self.mode}"))
        self.split.collapsedChanged.connect(lambda *_a: _save_state(self.split, f"results.{self.mode}"))

        connect_while(self, self.svc.toolStateChanged, lambda: _tool_state(self))
        _tool_state(self)
        self.retranslate()  # texts, tooltips and the cases
        if self.link is not None:
            self.link.start()

    # ---- the views (Tendências · Perfis · Perfis pT · 3D · Resfriamento · Resumo · Análise paramétrica…)

    def show_view(self, key: str) -> None:
        if key in dict(VIEW_KEYS) and self.current_view() != key:
            self.tabs.setCurrentIndex(view_index(key))

    def current_view(self) -> str:
        return VIEW_KEYS[max(0, self.tabs.currentIndex())][0]

    def _view_changed(self, _i: int) -> None:
        if self.current_view() not in WITH_INSTANT:
            self.timeline.canvas.set_cursor(None)
        self.update_views()
        self.viewChanged.emit(self.current_view())

    def add_folders(self, folders: list[Path], quiet: bool = False) -> None:
        missing = [f for f in folders if not Path(f).is_dir()]
        if missing and not quiet:
            self.svc.problem.emit(RESULTS, tr("results.missingFolder", path=", ".join(map(str, missing))))
        elif not quiet:
            self.svc.settled.emit(RESULTS, "")
        found = 0
        recent = list(self.svc.prefs.get(pref.RESULTS_RECENT))
        for f in folders:
            if Path(f).is_dir():
                found += len(self.results.add_folder(Path(f)))
                self.folder_edit.setText(str(f))
                recent = [str(f)] + [r for r in recent if r != str(f)]
        self.svc.prefs.set(pref.RESULTS_RECENT, recent[:pref.MAX_RECENT])
        if not found and not missing and not quiet:
            self.svc.notice.emit(tr("results.noDat"))
        self._render_cases()

    def show_folders(self, folders: list[Path]) -> None:
        self.add_folders(folders)  # the view fits the cases (``_default_view``)

    def _import_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("results.importFiles"), self.folder_edit.text(),
                                                "DAT (*.dat *.DAT)")
        if paths:
            self._add_files([Path(p) for p in paths])

    def _add_files(self, paths: list[Path]) -> None:
        self.results.add_files(paths)
        self._render_cases()

    def _import_folders(self) -> None:
        dlg = QFileDialog(self, tr("results.importFolder"), self.folder_edit.text() or str(Path.home()))
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)  # the native dialog picks one folder only
        # one type per call: PySide6 6.11 no longer takes a tuple of types (TypeError on Windows)
        for kind in (QListView, QTreeView):
            for view in dlg.findChildren(kind):
                view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        if dlg.exec():
            self.add_folders([Path(p) for p in dlg.selectedFiles()])

    def _pick(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("results.pick"), self.folder_edit.text() or str(Path.home()))
        if folder:
            self.folder_edit.setText(folder)
            self.add_folders([Path(folder)])

    def refresh(self) -> None:
        self.results.refresh()  # the profiles read stay, unless their files changed (``rs.ProfileStore``)
        self._render_cases()

    def _tplppl(self) -> None:
        item = self.cases_list.currentItem()
        case = self._case(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None
        text = str(case.path) if case is not None else self.folder_edit.text().strip()  # the selected case
        if not text or not Path(text).is_dir():
            self.svc.problem.emit(TOOL, tr("results.missingFolder", path=text))
            return
        export_tplppl(self.window_, [Path(text)], on_done=lambda _rows: self.refresh())

    def _render_cases(self) -> None:
        self.cases_list.blockSignals(True)
        current = self.cases_list.currentItem().data(Qt.ItemDataRole.UserRole) if self.cases_list.currentItem() else None
        self.cases_list.clear()
        names = rs.case_names(self.results.cases)
        kept = [c.key for c in self.results.cases]  # what was read of cases no longer here is forgotten
        self.store.retain(kept)
        self.models.retain(kept)
        for n, case in enumerate(self.results.cases):
            text = f"{names[rs.case_key(case)]}\n{case.path}\n{tr('results.files', count=len(case.files))}"
            item = QListWidgetItem(swatch(n), text)  # the case's colour on the charts when cases are compared
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if case.checked else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, rs.case_key(case))
            item.setToolTip(plain_tip("\n".join(f.name for f in case.files[:40])))
            self.cases_list.addItem(item)
            if rs.case_key(case) == current:
                self.cases_list.setCurrentItem(item)
        self.cases_list.blockSignals(False)
        _selection_state(self)
        no_model = self.linked and (self.docs.doc is None or self.docs.doc.path is None)
        self.views.setCurrentWidget(self.no_model if no_model else self.tabs if self.results.cases else self.empty)
        if not self.results.cases:
            self.empty.set_recent(self.svc.prefs.get(pref.RESULTS_RECENT))
        if self.results.cases:
            self.cases_hint.setText(tr("results.selectedCount", count=len(self.results.selected()),
                                       total=len(self.results.cases)))
        elif not self.cases_hint.text():
            self.cases_hint.setText(tr("results.empty"))
        if self.source is not None:
            self.source.update()
        if not _default_view(self):  # a view change reloads it already
            self.update_views()

    def _remove_current(self) -> None:
        item = self.cases_list.currentItem()
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        for case in list(self.results.cases):
            if rs.case_key(case) == key:
                self._remove(case)

    def _case(self, key) -> rs.CaseFolder | None:
        return next((c for c in self.results.cases if rs.case_key(c) == key), None)

    def build_case_menu(self, pos) -> QMenu | None:
        item = self.cases_list.itemAt(pos)
        if item is None:
            return None
        self.cases_list.setCurrentItem(item)
        case = self._case(item.data(Qt.ItemDataRole.UserRole))
        if case is None:
            return None
        model = case.model or case_model(case.path)
        menu = QMenu(self)
        shown = item.checkState() == Qt.CheckState.Checked
        menu.addAction(tr("results.menu.hide") if shown else tr("results.menu.show"),
                       lambda: item.setCheckState(Qt.CheckState.Unchecked if shown else Qt.CheckState.Checked))
        menu.addAction(tr("results.menu.only"), lambda: self.only_case(case))
        menu.addAction(tr("results.menu.all"), self.all_cases)
        menu.addSeparator()
        menu.addAction(tr("jobs.openModel"), lambda: self.window_.open_path(model)).setEnabled(model is not None)
        others = [m for c in self.results.selected() if c is not case and (m := c.model or case_model(c.path))]
        menu.addAction(tr("results.menu.compare"),
                       lambda: self.window_.compare_models(model, next(iter(others), None))).setEnabled(model is not None)
        menu.addAction(tr("results.menu.continue"), lambda: self.window_.continue_case(model, case.path)).setEnabled(
            model is not None and not case.branch)
        menu.addAction(tr("doc.reveal"),
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(case.path))))
        menu.addAction(tr("bar.tplppl"),
                       lambda: export_tplppl(self.window_, [case.path], on_done=lambda _rows: self.refresh()))
        menu.addSeparator()
        menu.addAction(tr("results.menu.remove"), lambda: self._remove(case))
        return menu

    def only_case(self, case: rs.CaseFolder) -> None:
        for c in self.results.cases:
            c.checked = c is case
        self._render_cases()

    def all_cases(self) -> None:
        for c in self.results.cases:
            c.checked = True
        self._render_cases()

    def _case_toggled(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        for case in self.results.cases:
            if rs.case_key(case) == key:
                case.checked = item.checkState() == Qt.CheckState.Checked
        self.cases_hint.setText(tr("results.selectedCount", count=len(self.results.selected()),
                                   total=len(self.results.cases)))
        self.update_views()

    def _remove(self, case: rs.CaseFolder) -> None:
        self.results.remove(case)
        self._render_cases()

    def update_views(self) -> None:
        """The view shown reads the cases again; one never shown is built when there are cases to show."""
        key = self.current_view()
        refresh_calculator(self)
        view = view_of(self, key) if self.views.currentWidget() is self.tabs else built_view(self, key)
        if view is not None and hasattr(view, "reload"):
            view.reload()

    def case_name(self, case: rs.CaseFolder) -> str:
        return rs.case_names(self.results.cases).get(rs.case_key(case), case.path.name)

    def case_index(self, case: rs.CaseFolder) -> int:
        """The case's place in the list: its colour (``swatch``) when cases are compared."""
        key = rs.case_key(case)
        return next((i for i, c in enumerate(self.results.cases) if rs.case_key(c) == key), 0)

    def retranslate(self) -> None:
        for b, k in ((self.import_files_btn, "results.importFiles"), (self.import_folder_btn, "results.importFolder"),
                     (self.pick_btn, "results.addTyped"), (self.refresh_btn, "results.refresh"),
                     (self.tplppl_btn, "results.tplppl"), (self.cancel_tplppl_btn, "bar.tplpplCancel"),
                     (self.remove_case_btn, "results.removeCase")):
            b.setText(tr(k))
            b.setToolTip(tr(k + ".tip") if k.startswith("results.") else "")
        self.folder_edit.setPlaceholderText(tr("results.folder.placeholder"))
        self.folder_edit.setToolTip(tr("results.folder.placeholder.tip"))
        self.add_title.setText(tr("results.addTitle"))
        self.selected_title.setText(tr("results.selectedTitle"))
        self.cases_panel.set_title(tr("results.cases"))
        self.no_model.setText(tr("results.noModel"))
        self._render_cases()

    def apply_theme(self) -> None:
        self._render_cases()  # swatches in the new colours; the charts redraw their curves


def _add_typed(ws: ResultsWorkspace) -> None:
    text = ws.folder_edit.text().strip().strip('"')  # Explorer's "Copy as path" adds quotes
    if text:
        ws.add_folders([Path(text)])


def _selection_state(ws: ResultsWorkspace) -> None:
    """Remover and TPL/PPL act on the selected case: Remover waits for one; the title names it."""
    item = ws.cases_list.currentItem()
    case = ws._case(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None
    ws.remove_case_btn.setEnabled(case is not None)
    name = ws.case_name(case) if case is not None else ""
    ws.selected_title.setText(tr("results.selectedTitle") + (f": {name}" if name else ""))


def steady_state(cases: list[rs.CaseFolder]) -> bool:
    """Cases of steady-state runs: a summary (resumoPermanente) and no trend files."""
    return bool(cases) and all(c.of("summary") and not c.of("trend") for c in cases)


def _default_view(ws: ResultsWorkspace) -> bool:
    """New cases open on the view that fits them: Análise paramétrica for a parametric analysis (VFP) run,
    Resumo permanente for steady state, Tendências when a transient case comes after a steady-state one. The
    view chosen by hand stays while the cases do. True when the view changed (and was reloaded with it)."""
    cases = ws.results.selected()
    steady = steady_state(cases)
    parametric = any(c.of("parametric") for c in cases)
    keys = (*(rs.case_key(c) for c in cases), steady, parametric)  # a run that starts writing trends changes it
    if not cases or keys == ws.defaulted_for:
        return False
    ws.defaulted_for = keys
    view = (ws.current_view() if parametric and ws.current_view() == "parametric-profiles"
            else "parametric" if parametric else "summary" if steady
            else "trends" if ws.current_view() in ("summary", "parametric", "parametric-profiles") else None)
    if view is None or view == ws.current_view():
        return False
    ws.show_view(view)
    return True


def _tool_state(ws: ResultsWorkspace) -> None:
    """Marlim3 → TPL/PPL runs one conversion at a time: the button waits, Cancelar shows."""
    busy = ws.svc.tplppl_busy
    ws.tplppl_btn.setEnabled(not busy)
    ws.cancel_tplppl_btn.setVisible(busy)


def workspace_panes(ws: ResultsWorkspace) -> list[PaneRef]:
    """What ▥ offers in a Resultados tab: the timeline, Pastas / casos and the panes of the view shown."""
    out: list[PaneRef] = [(ws.top, "timeline"), (ws.split, "cases")]
    if ws.views.currentWidget() is not ws.tabs:  # no cases: no view shown
        return out
    view = view_of(ws, ws.current_view())
    if isinstance(view, SummaryResultsView):  # steady state: no chart, no chart options
        return out + [(view.stack, "details")]
    if isinstance(view, _ChartTab):
        out += [(view.stack, k) for k in view.stack.panes]
        side = view.panes if view.panes is not None else view.split
        return out + [(side, k) for k in side.panes]
    split = getattr(view, "split", None)  # 3D: the scene stays, its controls hide
    return out + ([(split, k) for k in split.panes] if isinstance(split, PaneSplitter) else [])


def _save_state(splitter: PaneSplitter, key: str) -> None:
    st = splitter.state()
    services().prefs.set(pref.PANE_SIZES.of(key), st["sizes"])
    services().prefs.set(pref.PANE_COLLAPSED.of(key), st["collapsed"])


class _ModelLink(QObject):
    """Caso atual: the workspace shows the case of the model open in Modelos, and only it."""

    def __init__(self, ws: ResultsWorkspace):
        super().__init__(ws)
        self.ws = ws
        self.folder: Path | None = None
        self.stale: bool | str = False  # the model changed while hidden ("force": a run ended too)

    def start(self) -> None:
        docs = self.ws.docs
        docs.pathChanged.connect(self.follow)
        if hasattr(docs, "activeChanged"):  # another tab in Modelos
            docs.activeChanged.connect(self.follow)
        self.ws.svc.jobsChanged.connect(self._job_changed)
        self.ws.installEventFilter(self)
        self.follow()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if obj is self.ws and event.type() == QEvent.Type.Show and self.stale:
            self.follow(self.stale == "force")  # the model changed while another page was shown
        return False

    def model_folder(self) -> Path | None:
        """Where the open model's results are: its tab's last run, else where they will be written."""
        ws = self.ws
        doc = ws.docs.doc
        if doc is None or doc.path is None:
            return None
        tab = ws.window_.current_tab() if hasattr(ws.window_, "current_tab") else None
        runs = getattr(tab, "runs", None)
        if runs is not None and runs.input_path == doc.path:
            return runs.destination()
        engine = ws.svc.settings.default_engine()
        job = ws.svc.jobs.latest_for(doc.path, engine.id if engine else None)
        job = job or ws.svc.jobs.latest_for(doc.path, None)  # run with another engine: its folder, not a stale one
        return Path(job.output) if job else results_mod.output_base(doc.path, ws.svc.settings.outputDirectory)

    def follow(self, force: bool = False) -> None:
        """Show the open model's case (and nothing else); ``force``: read it again (a run ended)."""
        ws = self.ws
        if not alive(ws):
            return
        if not ws.isVisible():  # another page is shown: read the case when this one is shown again
            self.stale = "force" if force or self.stale == "force" else True
            return
        self.stale = False
        folder = self.model_folder()
        if folder == self.folder and not force:
            return
        self.folder = folder
        ws.results.clear()  # another case replaces it, or the same one read again
        ws.cases_hint.setText("")
        if folder is not None:
            ws.folder_edit.setText(str(folder))
            if folder.is_dir():
                ws.results.add_folder(folder)
            if not ws.results.cases:
                doc = ws.docs.doc
                job = ws.svc.jobs.latest_for(doc.path, None) if doc is not None and doc.path else None
                ws.cases_hint.setText(tr("results.missingFolder" if job else "results.notRunYet", path=folder))
        ws._render_cases()

    def _job_changed(self, job: Job) -> None:
        doc = self.ws.docs.doc
        if (doc is not None and doc.path is not None and Path(job.input) == doc.path
                and job.state in results_mod.TERMINAL):
            self.follow(force=True)  # the run wrote (or replaced) the results


class _CaseSource(QObject):
    """Pastas e casos: the model and the run of the case chosen in the list, for the timeline."""

    def __init__(self, ws: ResultsWorkspace):
        super().__init__(ws)
        self.ws = ws
        self.model = StaticModel(self)
        self.job: Job | None = None

    def current_job(self) -> Job | None:
        return self.job

    def update(self) -> None:
        """The case chosen in the list (else the first one): its model (from the run's manifest) and run."""
        ws = self.ws
        item = ws.cases_list.currentItem() or (ws.cases_list.item(0) if ws.cases_list.count() else None)
        case = ws._case(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None
        model, self.job = (None, None) if case is None else case_run(case.path)
        if case is not None and case.model is not None:  # a network's branch: the run is the network's
            model = case.model
        self.model.load(model)
        ws.timeline.update_run()


def _dat_signature(folders: list[Path]) -> tuple:
    """What the result files of ``folders`` look like now (name, size, time), and their subfolders (a new case may
    appear in one): a change means new results."""
    out = []
    for folder in folders:
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if e.is_file() and results_mod.DAT_RE.match(e.name):
                        st = e.stat()
                        out.append((str(folder), e.name, st.st_size, st.st_mtime_ns))
                    elif e.is_dir(follow_symlinks=False):
                        out.append((str(folder), e.name, -1, e.stat().st_mtime_ns))
        except OSError:
            out.append((str(folder), "", 0, 0))  # unreadable now: compared as such
    return tuple(sorted(out))


class LiveRefresh(QObject):
    """Atualizar automaticamente: while the page is shown, the case folders are looked at every few
    seconds and read again when their result files changed (a transient run writing them). Cheap when
    nothing changed: only the folder listings are compared."""

    INTERVAL_MS = 3000

    def __init__(self, page: ResultsPage):
        super().__init__(page)
        self.page = page
        self.timer = QTimer(self, interval=self.INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        self.signature: tuple | None = None

    def set_enabled(self, on: bool) -> None:
        if on:
            self.timer.start()
            self.tick()
        else:
            self.timer.stop()

    def folders(self) -> list[Path]:
        ws = self.page.ws
        if ws.link is not None:
            folder = ws.link.model_folder()
            roots = [folder] if folder is not None else []
        else:
            roots = [c.source for c in ws.results.cases if c.source is not None]
        return list(dict.fromkeys(roots + [c.path for c in ws.results.cases]))  # a case may be in a subfolder

    def tick(self) -> None:
        ws = self.page.ws
        if not alive(ws) or not self.page.isVisible():
            return
        if ws.link is not None and ws.link.model_folder() != ws.link.folder:
            ws.link.follow()  # another model, or its run moved the results
        if tasks.pending(self.page) and self.signature is not None:
            return  # the last load is still being read: no new one on top of it (seen again next tick)
        sig = _dat_signature(self.folders())
        if self.signature is not None and sig != self.signature:
            self.refresh()
        self.signature = sig

    def refresh(self) -> None:
        ws = self.page.ws
        if ws.link is not None:
            ws.link.follow(force=True)
        else:
            ws.refresh()
        self.signature = _dat_signature(self.folders())


class ResultsPage(Retranslatable, QWidget):
    """Resultados: two tabs with the same panes. **Caso atual** follows the model open in Modelos
    (Pastas / casos hidden at first); **Múltiplos resultados** takes folders and files to compare cases.
    Beside the tabs: Tendências · Perfis · Resumo, Atualizar, Atualizar automaticamente (for a run still
    writing) and ▥, for the tab shown.

    Múltiplos resultados is built the first time it is chosen or used (``folders``), and each view of a tab
    the first time it shows cases (``view_of``): most sessions open few of them."""

    tabChanged = Signal()  # another tab, or another view of the tab shown

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        lay.setSpacing(6)
        self.current = ResultsWorkspace(docs, window, linked=True)
        self.workspaces = QTabWidget()
        self.workspaces.setDocumentMode(True)
        self.workspaces.addTab(self.current, icons.icon("results"), tr("results.ws.current"))
        self.workspaces.addTab(QWidget(), icons.icon("multi"), tr("results.ws.folders"))  # until ``folders``
        self.view_switch = SegmentedControl([(k, tr(t)) for k, t in VIEW_KEYS], "trends",
                                            accessible=tr("results.views"), foldable=True)
        self.view_switch.changed.connect(lambda key: self.ws.show_view(key))
        self.refresh_btn = icon_button("refresh", tr("results.refresh"))
        self.live = LiveRefresh(self)
        self.refresh_btn.clicked.connect(self.live.refresh)
        self.auto = QCheckBox()
        self.auto.setChecked(services().prefs.get(pref.RESULTS_AUTO_REFRESH))
        self.auto.toggled.connect(self._auto_toggled)
        self.panels_btn = PanesButton(lambda: workspace_panes(self.ws))
        corner = QWidget()
        cl = QHBoxLayout(corner)
        cl.setContentsMargins(0, 0, 0, 4)
        cl.setSpacing(8)
        for w in (self.view_switch, self.refresh_btn, self.auto, self.panels_btn):
            cl.addWidget(w)
        self.workspaces.setCornerWidget(corner, Qt.Corner.TopRightCorner)
        self.workspaces.currentChanged.connect(self._tab_changed)
        self.current.viewChanged.connect(self._view_shown)
        lay.addWidget(self.workspaces, 1)
        self.live.set_enabled(self.auto.isChecked())
        self.retranslate()

    @property
    def ws(self) -> ResultsWorkspace:
        """The tab shown."""
        w = self.workspaces.currentWidget()
        return w if isinstance(w, ResultsWorkspace) else self.current

    @property
    def folders(self) -> ResultsWorkspace:
        """Múltiplos resultados, built the first time it is chosen or used, in its placeholder tab's place."""
        placeholder = self.workspaces.widget(1)
        if isinstance(placeholder, ResultsWorkspace):
            return placeholder
        ws = ResultsWorkspace(self.docs, self.window_, linked=False)
        ws.viewChanged.connect(self._view_shown)
        shown = self.workspaces.currentIndex() == 1
        blocked = self.workspaces.blockSignals(True)  # the tab shown is the same one
        self.workspaces.insertTab(1, ws, icons.icon("multi"), tr("results.ws.folders"))
        self.workspaces.setTabToolTip(1, tr("results.ws.foldersTip"))
        if shown:
            self.workspaces.setCurrentIndex(1)
        self.workspaces.removeTab(2)
        self.workspaces.blockSignals(blocked)
        if placeholder is not None:
            placeholder.deleteLater()
        return ws

    def _tab_changed(self, i: int) -> None:
        if i == 1:
            self.folders  # noqa: B018 - built the first time it is chosen
        self.view_switch.set_value(self.ws.current_view())
        self.tabChanged.emit()
        self.live.signature = None  # other folders: compared from now on
        if self.auto.isChecked():
            self.live.tick()

    def _view_shown(self, key: str) -> None:
        if self.sender() is self.ws:  # the tab shown changed its view: the switch follows
            self.view_switch.set_value(key)
            self.tabChanged.emit()

    def current_tab(self) -> str:
        """The tab and its view: ``current/profiles``, ``folders/trends``."""
        return f"{'current' if self.ws is self.current else 'folders'}/{self.ws.current_view()}"

    def show_tab(self, name: str) -> None:
        tab, _, view = name.partition("/")
        self.workspaces.setCurrentIndex(int(tab == "folders"))
        self.ws.show_view(view)

    def tab_title(self, name: str) -> str:
        tab, _, view = name.partition("/")
        title = tr(dict(VIEW_KEYS)[view])
        return title if tab == "current" else f"{tr('results.ws.folders')} › {title}"

    def _auto_toggled(self, on: bool) -> None:
        services().prefs.set(pref.RESULTS_AUTO_REFRESH, on)
        self.live.set_enabled(on)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        if self.auto.isChecked():
            self.live.tick()  # new results written while another page was shown

    def workspace(self) -> ResultsWorkspace:
        return self.ws

    def show_folders(self, folders: list[Path]) -> None:
        """Folders dropped on the window or sent from elsewhere: added to Múltiplos resultados, shown there."""
        self.workspaces.setCurrentWidget(self.folders)
        self.folders.show_folders(folders)

    def add_folders(self, folders: list[Path], quiet: bool = False) -> None:
        self.folders.add_folders(folders, quiet)

    def retranslate(self) -> None:
        for i, key in enumerate(("results.ws.current", "results.ws.folders")):
            self.workspaces.setTabText(i, tr(key))
            self.workspaces.setTabToolTip(i, tr(key + "Tip"))
        for k, text in VIEW_KEYS:
            self.view_switch.set_text(k, tr(text))
        self.view_switch.setAccessibleName(tr("results.views"))
        self.refresh_btn.setToolTip(tr("results.refresh"))
        self.refresh_btn.setAccessibleName(tr("results.refresh"))
        self.auto.setText(tr("results.autoRefresh"))
        self.auto.setToolTip(tr("results.autoRefresh.tip"))
        self.view_switch.set_overflow_text()
        self.fit_views()

    def fit_views(self) -> None:
        """The views that do not fit beside the tabs fold into the switch's menu (the current one stays)."""
        others = sum(w.sizeHint().width() for w in (self.refresh_btn, self.auto, self.panels_btn)) + 3 * 8 + 16
        self.view_switch.fit(max(0, self.workspaces.width() - self.workspaces.tabBar().sizeHint().width() - others))

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.fit_views()


class _ChartTab(Retranslatable, QWidget):
    """Common layout: chart (+ details below) on the left, the Controles panel on the right.

    Tendências and Perfis can plot Produção and Serviço together: on one chart
    (Serviço dashed) or on two stacked charts with linked X axes (``display``).
    """

    def __init__(self, page: ResultsWorkspace, legend_top: bool = False, transposed: bool = False):
        super().__init__()
        self.page = page
        self._request = 0
        self._load = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.status = plain(QLabel(objectName="muted"))
        self.status.setWordWrap(True)
        self.status_row = QHBoxLayout()
        self.status_row.addWidget(self.status, 1)
        lay.addLayout(self.status_row)
        self.controls_panel = Panel(tr("results.controls"))
        self.controls_panel.setMinimumWidth(260)
        controls = QWidget()
        self.controls = QVBoxLayout(controls)
        self.controls.setContentsMargins(12, 8, 12, 12)
        self.controls.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(controls)
        self.controls_panel.body_layout.addWidget(scroll)
        self.chart = QWidget()
        cl = QVBoxLayout(self.chart)
        cl.setContentsMargins(0, 0, 0, 0)
        key = type(self).__name__  # each chart remembers its own axis units
        self.plot = MultiAxisPlot(legend_top=legend_top, log_y=True, export_name="grafico", units_key=key)
        self.plot2 = MultiAxisPlot(legend_top=legend_top, log_y=True, export_name="grafico-servico",
                                   units_key=key + ".2")
        self.plot2.setXLink(self.plot)
        self.plot2.hide()
        cl.addWidget(self.plot, 1)
        cl.addWidget(self.plot2, 1)
        self.details = DatasetDetails(transposed=transposed)
        # panes as in a model tab: Gráfico over Dados, beside the line panes (or Controles)
        self.chart_panel = Panel(tr("results.chart"))
        self.chart_panel.body_layout.addWidget(self.chart)
        self.details_panel = Panel(tr("results.data"))
        self.details_panel.body_layout.addWidget(self.details)
        self.stack = PaneSplitter(Qt.Orientation.Vertical)
        self.stack.add_pane("chart", self.chart_panel, 3, scroll=False)
        self.stack.add_pane("details", self.details_panel, 2, scroll=False)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.stack)
        self.split.add_pane("controls", self.controls_panel, 0)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([900, 290])
        lay.addWidget(self.split, 1)
        self._remember(self.stack, "stack", hidden=("details",))  # Dados hidden at first: the chart takes the height
        self.image_btn = say(QPushButton(), setText="export.image")
        self.image_btn.clicked.connect(self.export_image)
        self.display = ElidingComboBox(self)  # placed by Tendências and Perfis; owned here in any case
        for key in DISPLAYS:
            self.display.addItem(tr("results.display." + key), key)
        saved = services().prefs.get(pref.RESULTS_DISPLAY)
        self.display.setCurrentIndex(max(0, self.display.findData(saved)))
        self.display.currentIndexChanged.connect(self._display_changed)
        self.markers = QCheckBox(tr("results.markers"), self)
        self.markers.setChecked(services().prefs.get(pref.RESULTS_MARKERS))
        self.markers.toggled.connect(self._markers_changed)
        for plot in (self.plot, self.plot2):  # the chart's own markers button is this check box
            plot.markers = self.markers.isChecked()
            plot.on_markers = self.markers.setChecked
            plot.toolbar.sync()
        self.boxes: dict[str, LinePane] = {}
        self.panes: PaneSplitter | None = None
        self.options_panel: Panel | None = None
        self.options: QVBoxLayout | None = None
        self.options_body: QWidget | None = None
        self.option_labels: list[tuple[QLabel, str]] = []
        self.options_drawer: OptionsDrawer | None = None

    # ---- Produção / Serviço / Opções

    def add_line_boxes(self, with_position: bool) -> None:
        """Replace the Controles panel by three resizable panes: Produção, Serviço and Opções.

        A line is drawn when some of its variables are selected; there is no on/off box.
        """
        self.panes = PaneSplitter(Qt.Orientation.Vertical)
        self.panes.setMinimumWidth(260)
        for line in LINES:
            box = LinePane(line, with_position)
            self.boxes[line] = box
            self.panes.add_pane(line, box, 1)
            box.variables.itemSelectionChanged.connect(self.draw)
            if box.position is not None:
                box.position.currentIndexChanged.connect(self.draw)
        self.options_panel = Panel(tr("results.options"))
        body = QWidget()
        self.options = QVBoxLayout(body)
        self.options.setContentsMargins(12, 8, 12, 12)
        self.options.setSpacing(10)
        self.options_body = body
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # the controls narrow with the pane
        scroll.setWidget(body)
        self.options_panel.body_layout.addWidget(scroll)
        self.panes.add_pane("options", self.options_panel, 0)
        self.split.replaceWidget(1, self.panes)
        self.split.panes.pop("controls", None)  # replaced by the line panes
        self.controls_panel.rail.hide()
        self.controls_panel.hide()
        self.controls_panel.setParent(self)  # kept (unused) so retranslate stays simple
        key = self._key()
        prefs = services().prefs
        self.panes.restore(prefs.get(pref.PANE_SIZES.of(key)), prefs.get(pref.PANE_COLLAPSED.of(key)))
        self.options_drawer = OptionsDrawer(self.panes, "options", self.chart)  # over the chart, when asked
        self.status_row.addWidget(self.options_drawer.button, 0, Qt.AlignmentFlag.AlignTop)
        self.panes.splitterMoved.connect(lambda *_a: self._save_panes())
        self.panes.collapsedChanged.connect(lambda *_a: self._save_panes())

    def _key(self, part: str = "") -> str:
        """Where this view keeps its panes: per Resultados tab (Caso atual, Pastas e casos) and view."""
        return f"results.{self.page.mode}.{type(self).__name__}" + (f".{part}" if part else "")

    def _save_panes(self) -> None:
        if self.panes is None:
            return
        st = self.panes.state()
        services().prefs.set(pref.PANE_SIZES.of(self._key()), st["sizes"])
        services().prefs.set(pref.PANE_COLLAPSED.of(self._key()), st["collapsed"])

    def _remember(self, splitter: PaneSplitter, part: str, hidden: tuple[str, ...] = ()) -> None:
        """Restore ``splitter``'s sizes and hidden panes (``hidden`` until the user changes them), and keep them."""
        remember_panes(splitter, services().prefs, self._key(part), hidden)

    def finish_options(self, *rows: tuple[str, QWidget]) -> None:
        """Opções: the view's rows (``(label key, field)``, e.g. Eixo X), then Exibição, markers and the image.

        Labels sit beside their fields (below them when the pane is too narrow), so the pane stays short.
        """
        self.calculated = CalculatedOptions(partial(written_names, self))
        self.calculated.changed.connect(self.page.update_views)
        form = _form()
        for key, field in (*rows, ("results.display", self.display)):
            label = QLabel(tr(key), objectName="muted")
            label.setBuddy(field)
            self.option_labels.append((label, key))
            form.addRow(label, field)
        form.addRow(self.calculated)
        self.options.addLayout(form)
        self.options.addWidget(self.markers)
        self.options.addStretch(1)
        self.options.addWidget(self.image_btn)

    def enabled_lines(self) -> list[str]:
        return [line for line, box in self.boxes.items() if box.variables.selectedItems()]

    def selected_variables(self, line: str) -> list[str]:
        return [i.text() for i in self.boxes[line].variables.selectedItems()]

    def symbol(self) -> str | None:
        return "o" if self.markers.isChecked() else None

    def _markers_changed(self, on: bool) -> None:
        services().prefs.set(pref.RESULTS_MARKERS, bool(on))
        for plot in (self.plot, self.plot2):
            plot.markers = bool(on)
            plot.toolbar.sync()
        self.draw()

    def stacked(self) -> bool:
        return self.display.currentData() == "stacked"

    def target(self, line: str) -> MultiAxisPlot:
        return self.plot2 if self.stacked() and line == "service" else self.plot

    def _display_changed(self) -> None:
        services().prefs.set(pref.RESULTS_DISPLAY, self.display.currentData())
        self.draw()

    def reset_plots(self, x_label: str = "", x_unit: str = "") -> None:
        self.plot.reset(x_label, x_unit)
        self.plot2.reset(x_label, x_unit)
        self.plot2.setVisible(self.stacked() and "service" in self.enabled_lines()
                              and "production" in self.enabled_lines())

    def finish_plots(self) -> None:
        self.plot.finish()
        self.plot2.finish()

    def curve_style(self, n: int, case, k: int, comparing: bool):
        """Comparing cases, a curve takes its case's colour (the swatch) and its ``k``-th dash within the case;
        otherwise the ``n``-th series style."""
        colours = series_colors()
        return series_style(self.page.case_index(case) % colours + colours * k if comparing else n)

    def curve_name(self, line: str, parts: list[str]) -> str:
        return " · ".join([tr("xy." + line)] + parts)

    def export_image(self) -> None:
        if not self.plot2.isVisible():
            save_image_dialog(self, self.plot.getPlotItem(), "grafico.png")
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("export.image"), "grafico.png", "PNG (*.png)")
        for plot in (self.plot, self.plot2):
            plot.toolbar.hide()
        if path and self.chart.grab().save(path):  # both stacked charts in one image
            services().settled.emit(FILE, "")
        elif path:
            services().problem.emit(FILE, tr("plot.saveFailed", path=path))

    def retranslate(self) -> None:
        self.controls_panel.set_title(tr("results.controls"))
        self.chart_panel.set_title(tr("results.chart"))
        self.details_panel.set_title(tr("results.data"))
        self.stack.refresh_labels()
        if self.options_panel is not None:
            self.options_panel.set_title(tr("results.options"))
        for label, key in self.option_labels:
            label.setText(tr(key))
        if self.panes is not None:
            self.panes.refresh_labels()
        self.markers.setText(tr("results.markers"))
        for i, key in enumerate(DISPLAYS):
            self.display.setItemText(i, tr("results.display." + key))

    def variables_list(self) -> QListWidget:
        return _variables_list()

    @staticmethod
    def fill_variables(lw: QListWidget, names: list[str], default: bool = True) -> None:
        """New names keep the current selection; ``default`` picks a first variable when nothing was kept."""
        keep = {i.text() for i in lw.selectedItems()}
        lw.blockSignals(True)
        lw.clear()
        for n in names:
            lw.addItem(n)
        wanted = [n for n in names if n in keep] or (_default_variable(names) if default else [])
        for i in range(lw.count()):
            if lw.item(i).text() in wanted:
                lw.item(i).setSelected(True)
        lw.blockSignals(False)

    def fill_line(self, line: str, names: list[str]) -> None:
        """Produção starts with a variable selected; Serviço starts empty (not drawn) until chosen."""
        box = self.boxes[line]
        if not names:
            return
        had = bool(box.variables.selectedItems())
        # Produção falls back to a first variable when its choice vanished; Serviço stays as the user left it.
        self.fill_variables(box.variables, names, default=line == "production" and (had or not box.filled))
        box.filled = True
        box.apply_filter()

    def next_request(self) -> int:
        self._request += 1
        return self._request

    def next_load(self) -> int:
        """Loads (file indexes) have their own counter, so a redraw never drops a pending load."""
        self._load += 1
        return self._load

    def draw(self) -> None:  # pragma: no cover - overridden
        pass


DISPLAYS = ("same", "stacked")


def written_names(view: _ChartTab) -> list[str]:
    """The variables of the results open that the engine wrote, for a calculation to use."""
    lists = [box.variables for box in view.boxes.values()]
    names = [lw.item(i).text() for lw in lists for i in range(lw.count())]
    return [n for n in dict.fromkeys(names) if not n.startswith(MARK)]


def _variables_list() -> QListWidget:
    lw = QListWidget()
    lw.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)  # Ctrl/Cmd+click for several
    lw.setMinimumHeight(60)
    return lw


def _form() -> QFormLayout:
    """Label beside its field; the field moves below the label when the pane is too narrow for both."""
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setHorizontalSpacing(8)
    form.setVerticalSpacing(8)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return form


class LinePane(Retranslatable, Panel):
    """One line (Produção or Serviço): filter, variables and (Tendências) position.

    Selecting variables draws the line; clearing the selection hides it.
    """

    clearAll = Signal()  # Limpar tudo (Tendências): the variables of every position

    def __init__(self, line: str, with_position: bool, parent: QWidget | None = None):
        super().__init__(tr("xy." + line), parent)
        self.line = line
        self.filled = False
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.position: QComboBox | None = None
        self.position_label: QLabel | None = None
        if with_position:
            self.position = ElidingComboBox(chars=12)
            self.position_label = QLabel(objectName="muted")
            self.position_label.setBuddy(self.position)
            form = _form()
            form.addRow(self.position_label, self.position)
            lay.addLayout(form)
        self.filter = SearchField()
        self.filter.textChanged.connect(self.apply_filter)
        lay.addWidget(self.filter)
        self.variables = _variables_list()
        lay.addWidget(self.variables, 1)
        self.clear_btn = QPushButton()
        self.clear_btn.clicked.connect(self.variables.clearSelection)
        row = QHBoxLayout()
        self.count_label = QLabel(objectName="muted")
        self.count_label.setWordWrap(True)  # never cut off beside Limpar
        row.addWidget(self.count_label, 1)
        row.addWidget(self.clear_btn)
        self.clear_all_btn: QPushButton | None = None  # Tendências: every position, not only the one shown
        if with_position:
            self.clear_all_btn = QPushButton()
            self.clear_all_btn.clicked.connect(self.clearAll)
            row.addWidget(self.clear_all_btn)
        lay.addLayout(row)
        self.variables.itemSelectionChanged.connect(self._update_count)
        self.body_layout.addWidget(body)
        self.retranslate()

    def apply_filter(self, *_a) -> None:
        words = self.filter.text().casefold().split()
        for i in range(self.variables.count()):
            item = self.variables.item(i)
            text = item.text().casefold()
            item.setHidden(not all(w in text for w in words))
        self._update_count()

    def choose(self, variable: str) -> None:
        """Draw ``variable`` too, by its name in the language of these results or in the other."""
        items = [self.variables.item(i) for i in range(self.variables.count())]
        found = [i for i in items if i.text() == variable] or [i for i in items if same_variable(i.text(), variable)]
        if found:
            found[0].setSelected(True)
            self.variables.scrollToItem(found[0])

    def _update_count(self) -> None:
        n = len(self.variables.selectedItems())
        self.count_label.setText(tr("results.variablesChosen", n=n) if n else tr("results.noneChosen"))
        self.count_label.setToolTip("" if n else tr("results.noneChosen.tip"))
        self.clear_btn.setEnabled(n > 0)

    def retranslate(self) -> None:
        self.set_title(tr("xy." + self.line))
        self.filter.set_placeholder(tr("results.filterVariables"))
        self.filter.setAccessibleName(tr("results.filterVariables"))
        self.variables.setAccessibleName(tr("results.variables"))
        self.variables.setToolTip(tr("results.variables"))
        if self.clear_all_btn is None:
            self.clear_btn.setText(tr("results.clearSelection"))
            return
        self.clear_btn.setText(tr("results.clearPosition"))
        self.clear_btn.setToolTip(tr("results.clearPosition.tip"))
        self.clear_all_btn.setText(tr("results.clearAll"))
        self.clear_all_btn.setToolTip(tr("results.clearAll.tip"))
        if self.position_label is not None:
            self.position_label.setText(tr("results.position"))
        self._update_count()


# ---------------------------------------------------------------- Tendências


def _position_key(p: rs.TrendPosition) -> str:
    """A position across reloads: its label and file (the index may change when files appear)."""
    return f"{p.label}|{p.file.name}"


class TrendsView(_ChartTab):
    """Each position keeps its own variables: the list edits the position chosen above it; *Todas as
    posições* holds variables drawn at every position. Every position with variables is drawn."""

    def __init__(self, page: ResultsWorkspace):
        super().__init__(page)
        self.add_line_boxes(with_position=True)
        self.x_axis = ElidingComboBox()
        self.finish_options(("results.xaxis", self.x_axis))
        self.whole_time = WholeTime(self, self.draw)
        self.measured = MeasuredData(self, ms.TREND, self.show_measured, self.reload)
        self.x_axis.currentIndexChanged.connect(self.draw)
        self.positions: dict[str, list[list[rs.TrendPosition]]] = {line: [] for line in LINES}
        self.loaded: OrderedDict[tuple[Any, ...], dat.Dataset] = OrderedDict()  # by file, time and size
        self._loaded_lock = threading.Lock()
        self._missing: list[str] = []  # positions some compared case does not have
        self.chosen: dict[str, dict[str, list[str]]] = {line: {} for line in LINES}  # line -> position -> variables
        self.editing: dict[str, str | None] = {line: None for line in LINES}  # the position the list shows
        for line, box in self.boxes.items():  # the list edits one position: state first, then the drawing
            box.variables.itemSelectionChanged.disconnect(self.draw)
            box.variables.itemSelectionChanged.connect(lambda line=line: self._variables_changed(line))
            if box.position is not None:
                box.position.currentIndexChanged.disconnect(self.draw)
                box.position.currentIndexChanged.connect(lambda _i, line=line: self._position_changed(line))
            box.clearAll.connect(lambda line=line: self.clear_all(line))

    def _key_of(self, line: str, data) -> str | None:
        first = next((p for p in self.positions.get(line, []) if p), [])
        if data == "*":
            return "*"
        return _position_key(first[data]) if isinstance(data, int) and 0 <= data < len(first) else None

    def _variables_changed(self, line: str) -> None:
        key = self.editing[line]
        if key is not None:
            self.chosen[line][key] = [i.text() for i in self.boxes[line].variables.selectedItems()]
            self._mark_positions(line)
        self.draw()

    def _position_changed(self, line: str) -> None:
        box = self.boxes[line]
        key = self._key_of(line, box.position.currentData() if box.position is not None else None)
        self.editing[line] = key
        wanted = set(self.chosen[line].get(key or "", []))
        box.variables.blockSignals(True)  # the list shows that position's variables
        for i in range(box.variables.count()):
            item = box.variables.item(i)
            item.setSelected(item.text() in wanted)
        box.variables.blockSignals(False)
        box._update_count()
        self.draw()

    def clear_all(self, line: str) -> None:
        """Limpar tudo: no variable at any position of ``line`` (Limpar clears the position shown only)."""
        self.chosen[line] = {}
        box = self.boxes[line]
        box.variables.blockSignals(True)
        box.variables.clearSelection()
        box.variables.blockSignals(False)
        box._update_count()
        self._mark_positions(line)
        self.draw()

    def show_measured(self, line: str, series: ms.Series) -> None:
        """The curve that ``series`` is compared with: its trend point chosen, with the variable."""
        first = next((p for p in self.positions.get(line, []) if p), [])
        place = ms.at_place(series, first)
        combo = self.boxes[line].position
        if place is not None and combo is not None:
            combo.setCurrentIndex(combo.findData(first.index(place)))
            self.boxes[line].choose(series.variable)

    def _mark_positions(self, line: str) -> None:
        """The combo says which positions have variables: ``PDG · 100 m · TENDP-1.dat (2)``."""
        combo = self.boxes[line].position
        if combo is None:
            return
        for i in range(combo.count()):
            key = self._key_of(line, combo.itemData(i))
            base = combo.itemData(i, Qt.ItemDataRole.UserRole + 1) or combo.itemText(i)
            combo.setItemData(i, base, Qt.ItemDataRole.UserRole + 1)
            n = len(self.chosen[line].get(key or "", []))
            combo.setItemText(i, f"{base} ({n})" if n else base)

    def variables_at(self, line: str, key: str) -> list[str]:
        """What is drawn at a position: its own variables, then those of every position."""
        own = self.chosen[line].get(key, [])
        return own + [v for v in self.chosen[line].get("*", []) if v not in own]

    def reload(self) -> None:
        self.calculated.fill()
        cases = self.page.results.selected()
        req = self.next_load()
        self.status.setText(tr("results.loading") if cases else tr("results.noneSelected"))

        def work():
            for c in cases:
                self.page.models.get(c)
            return {line: [rs.trend_positions(c, line) for c in cases] for line in LINES}, self.measured.read(cases)

        def done(found_) -> None:
            if req != self._load or not alive(self):
                return  # stale response
            per_line, measured = found_
            self.positions = per_line
            self.measured.take(measured)
            self.whole_time.set_cases(cases)
            found = False
            for line, box in self.boxes.items():
                first = next((p for p in per_line[line] if p), [])
                found = found or bool(first)
                current = self.editing[line]  # by its file: the index changes when files appear
                box.position.blockSignals(True)
                box.position.clear()
                if first:
                    box.position.addItem(tr("results.allPositions"), "*")
                for i, p in enumerate(first):
                    length = f"{p.length:g} m" if p.length is not None else "—"
                    box.position.addItem(f"{p.label} · {length} · {p.file.name}", i)
                keys = ["*", *map(_position_key, first)] if first else []
                box.position.setCurrentIndex(keys.index(current) if current in keys else (1 if first else -1))
                box.position.blockSignals(False)
                self.editing[line] = self._key_of(line, box.position.currentData() if box.position else None)
                self._mark_positions(line)
            self.status.setText("" if found else tr("results.noTrends"))
            self.draw()

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def _datasets(self, positions: list[rs.TrendPosition], calculator: Calculator) -> list[dat.Dataset]:
        out = []
        for p in positions:
            partner = dat.split_trend_partner(p.file)
            key = (str(p.file), rs.file_stamp(p.file), rs.file_stamp(partner) if partner else None, calculator)
            with self._loaded_lock:  # read on workers: two draws may overlap
                ds = self.loaded.get(key)
                if ds is not None:
                    self.loaded.move_to_end(key)  # least recently used goes first
            if ds is None:
                ds = calculator.trend(dat.read_trend(p.file))
                with self._loaded_lock:
                    self.loaded[key] = ds
                    used = sum(map(trend_bytes, self.loaded.values()))
                    while used > TREND_MEMORY and len(self.loaded) > 1:
                        used -= trend_bytes(self.loaded.popitem(last=False)[1])
            out.append(ds)
        return out

    def draw(self) -> None:
        req = self.next_request()
        groups = []
        missing: list[str] = []
        comparing = False
        calculator = self.page.store.calculator
        for line in LINES:  # both lines load, so their variable lists fill; only chosen variables are drawn
            per_case = self.positions.get(line, [])
            first = next((p for p in per_case if p), [])
            if not first:
                continue
            key = self.editing[line]
            if key is not None:  # the list's selection, live (filled before any signal stored it)
                self.chosen[line][key] = [i.text() for i in self.boxes[line].variables.selectedItems()]
            current = self.boxes[line].position.currentData()
            measured = self.measured.places(line, first)
            # drawn: the positions with variables; loaded too: the one the list edits, to list its variables, and the
            # measured ones, to be compared
            shown = [p for i, p in enumerate(first) if self.variables_at(line, _position_key(p))
                     or i == current or current == "*" or p in measured]
            groups += [(line, p, rs.match_positions(per_case, p)) for p in shown]
            missing += [f"{p.label} ({self.page.case_name(c)})" for p in shown for c in rs.unmatched(per_case, p)]
            comparing = comparing or sum(1 for c in per_case if c) > 1
        self._missing = missing
        if not groups:
            self.reset_plots()
            self.details.set_dataset(None)
            return

        def work():
            return [(line, p, self._datasets(matches, calculator), matches) for line, p, matches in groups]

        def done(loaded) -> None:
            if req != self._request or not alive(self):
                return
            self._render(loaded, comparing)

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def _update_choices(self, loaded) -> str:
        """Variables per line and the shared X axis from what was loaded; returns the X column name."""
        by_line: dict[str, list[str]] = {line: [] for line in LINES}
        columns: list[str] = []
        for line, _p, dss, _m in loaded:
            for ds in dss:
                for c in ds.columns:
                    if dat.is_time_column(c.name):
                        continue
                    if c.name not in by_line[line]:
                        by_line[line].append(c.name)
                    if c.name not in columns:
                        columns.append(c.name)
        for line, names in by_line.items():
            self.fill_line(line, names)
        x_current = self.x_axis.currentData()
        self.x_axis.blockSignals(True)
        self.x_axis.clear()
        self.x_axis.addItem(tr("results.xauto"), "")
        for c in columns:
            self.x_axis.addItem(c, c)
        i = self.x_axis.findData(x_current)
        self.x_axis.setCurrentIndex(i if i >= 0 else 0)
        self.x_axis.blockSignals(False)
        return self.x_axis.currentData() or ""

    def _render(self, loaded, comparing: bool) -> None:
        x_name = self._update_choices(loaded)
        for line, key in self.editing.items():  # the lists just filled (a first variable picked): keep it
            if key is not None:
                self.chosen[line][key] = [i.text() for i in self.boxes[line].variables.selectedItems()]
                self._mark_positions(line)
        self.reset_plots(x_name or "Tempo")
        n = 0
        calculated: list[tuple[str, dat.Dataset]] = []
        patterns: list[fp.Shown] = []
        runs: list[Run] = []
        for line, pos, dss, matches in loaded:
            wanted = self.variables_at(line, _position_key(pos))
            multiple = len(wanted) > 1
            plot = self.target(line)
            dashed = line == "service" and not self.stacked()
            for ds, match in zip(dss, matches):
                xi = ds.column_index(lambda name: name == x_name) if x_name else ds.column_index(dat.is_time_column)
                if xi < 0:
                    continue
                if not x_name:
                    xc = ds.columns[xi]  # unit apart, so the axis can switch units (s → h)
                    plot.getPlotItem().setLabel("bottom", dat.variable_name(xc), units=xc.unit or None)
                run = Run(line, match.case, ds, plot, self.page.models.peek(match.case).origin, match,
                          next((ps for ps in self.positions.get(line, []) if match in ps), []))
                runs.append(run)
                for k, var in enumerate(wanted):
                    yi = ds.column_index(lambda name, v=var: name == v)
                    if yi < 0:
                        continue
                    parts = [match.label]
                    if comparing:
                        parts.append(self.page.case_name(match.case))
                    if multiple:
                        parts.append(dat.variable_name(ds.columns[yi]))
                    late = self.whole_time.start(match.case) if not x_name else 0.0
                    xs = [r[xi] + late for r in ds.rows]  # original samples, no temporal interpolation
                    ys = [r[yi] for r in ds.rows]
                    style = self.curve_style(n, match.case, k, comparing)  # past six series: dashes, then markers
                    plot.add_curve(xs, ys, ds.columns[yi].unit, self.curve_name(line, parts), style.color,
                                   dashed="dash" if dashed else style.dash, symbol=self.symbol() or style.symbol,
                                   hint=dat.variable_name(ds.columns[yi]))
                    run.colors[var] = style.color
                    n += 1
                    calculated.append((var, ds))
                    if fp.is_pattern_column(var):
                        patterns.append(shown_patterns(self.page.case_name(match.case),
                                                       self.page.models.peek(match.case), ds, yi, match.length or 0.0))
        for plot, xs, ys, unit, name, color, dash, symbol, hint in self.measured.compare(
                runs, comparing, self.whole_time.start, draw=not x_name):
            plot.add_curve(xs, ys, unit, name, color, dashed=dash, symbol=symbol, hint=hint)
        self.plot.set_patterns(fp.legend(patterns))  # the engine writes them for the production line only
        self.finish_plots()
        drawn = self.enabled_lines()
        first = next((dss[0] for line, _p, dss, _m in loaded if dss and line in drawn), None)
        first = first or next((dss[0] for _l, _p, dss, _m in loaded if dss), None)
        note = _job_note(Path(first.file).parent) if first else ""
        self.details.set_dataset(first, note)
        notes = calculated_notes(self.page, calculated) if n else [tr("results.nothingToPlot")]
        notes += self.whole_time.notes() if n and not x_name else []
        if n and self._missing:
            notes.append(tr("results.trend.unmatched", names="; ".join(self._missing[:6])))
        notes += unread_notes(rs.Unread.of(ds) for _l, _p, dss, _m in loaded for ds in dss)
        self.status.setText("; ".join(notes))


# ---------------------------------------------------------------- Perfis


class WholeTime(Retranslatable, QCheckBox):
    """Tendências: a run that went on from a saved state is drawn from the instant of the state (``core.restart``).
    In Opções while such a run is shown."""

    def __init__(self, view: _ChartTab, draw: Callable[[], None]):
        super().__init__(view)
        self.view = view
        self.cases: list[rs.CaseFolder] = []
        self.setChecked(services().prefs.get(pref.RESULTS_WHOLE_TIME))
        self.toggled.connect(lambda on: services().prefs.set(pref.RESULTS_WHOLE_TIME, on))
        self.toggled.connect(lambda _on: draw())
        assert view.options is not None
        view.options.insertWidget(view.options.indexOf(view.markers) + 1, self)
        self.hide()
        self.retranslate()

    def set_cases(self, cases: list[rs.CaseFolder]) -> None:
        self.cases = [c for c in cases if self.view.page.models.peek(c).origin > 0]
        self.setVisible(bool(self.cases))

    def start(self, case: rs.CaseFolder) -> float:
        return self.view.page.models.peek(case).origin if self.isChecked() else 0.0

    def notes(self) -> list[str]:
        return [tr("results.wholeTime.note", name=self.view.page.case_name(c),
                   time=us.measure(self.start(c), "s", "tempo", 1)) for c in self.cases if self.start(c) > 0]

    def retranslate(self) -> None:
        self.setText(tr("results.wholeTime"))
        self.setToolTip(tr("results.wholeTime.tip"))


class SliderFollow:
    """The chart follows a time slider while it moves: each move draws at once, unless a drawing is still being
    read from the files; then the slider's latest position is drawn when that one is done (never one drawing for
    every position passed, and never a wait for the slider to stop)."""

    def __init__(self, draw: Callable[[], None]):
        self._draw = draw
        self.reading = 0  # the drawing (request number) being read, 0 when none
        self.again = False

    def moved(self) -> None:
        if self.reading:
            self.again = True
        else:
            self._draw()

    def drawing(self, req: int, reading: bool) -> None:
        """Drawing ``req`` starts at the slider's position; ``reading``: it reads files first (``done`` follows)."""
        self.reading, self.again = (req if reading else 0), False

    def done(self, req: int) -> None:
        """Drawing ``req`` is on the chart (or failed): if the slider moved meanwhile, draw where it is now."""
        if req != self.reading:
            return
        self.reading = 0
        if self.again:
            self.again = False
            self._draw()


class Pick(NamedTuple):
    """What a profile chart shows of one case and line: the instant nearest the slider's, and its file."""

    line: str
    case: rs.CaseFolder
    profiles: rs.ProfileSet
    time: float
    file: Path


def profile_picks(sets: dict[str, list[tuple[rs.CaseFolder, rs.ProfileSet]]], wanted: float) -> list[Pick]:
    """Per line and case, its own instant nearest ``wanted`` (no interpolation)."""
    return [Pick(line, case, ps, t, ps.where[t]) for line, per_case in sets.items() for case, ps in per_case
            if (t := ps.nearest(wanted)) is not None]


#: per chart (by id): the chart and, for each unit, the range its axis is held at
HeldRanges = dict[int, tuple[MultiAxisPlot, dict[str, tuple[float, float]]]]


def hold_range(held: HeldRanges, plot: MultiAxisPlot, unit: str, span: tuple[float, float] | None) -> None:
    """Widen the range held in ``plot`` for ``unit``, or for the key of its axis (``MultiAxisPlot.axis_key``), to take
    in ``span`` (a variable over the whole run)."""
    if span is None:
        return
    ranges = held.setdefault(id(plot), (plot, {}))[1]
    old = ranges.get(unit, span)
    ranges[unit] = (min(old[0], span[0]), max(old[1], span[1]))


def held_key(held: HeldRanges) -> tuple[Any, ...]:
    """``held`` as part of what a drawing is compared by (``KeptCurves``)."""
    return tuple((id(plot), tuple(sorted(ranges.items()))) for plot, ranges in held.values())


def show_instants(view: Any, req: int, picks: list[Pick], show: Callable[[list[dat.Dataset]], None],
                  notice: bool = True) -> None:
    """The instants of ``picks`` to ``show`` (``view``: a profile chart, its drawing ``req``): at once when their
    files are in memory (``rs.ProfileStore``), else read in a worker, the slider following (``SliderFollow``);
    ``notice``: its status says so meanwhile."""
    store = view.page.store
    ready = [store.peek(p.case, p.file, p.time) for p in picks]
    if all(ds is not None for ds in ready):
        view.follow.drawing(req, reading=False)
        show(ready)
        return
    if notice:
        view.status.setText(tr("results.loading"))
    view.follow.drawing(req, reading=True)

    def work():
        return [store.get(p.case, p.file, p.time) for p in picks]

    def done(loaded) -> None:
        if req != view._request or not alive(view):
            return  # an older, slower answer never replaces the current selection (A32)
        try:
            show(loaded)
        finally:
            view.follow.done(req)

    def failed(e: BaseException) -> None:
        if req == view._request and alive(view):
            view.status.setText(str(e))
            view.follow.done(req)

    tasks.run(work, done, failed, owner=view)


class ProfilesView(UnitAware, _ChartTab):
    def __init__(self, page: ResultsWorkspace):
        super().__init__(page, legend_top=True)
        self.add_line_boxes(with_position=False)
        self.finish_options()
        # every instant read once, so the axes stay put while the instant moves
        self.fixed_range = QCheckBox(tr("results.fixedRange"), self)
        self.fixed_range.setToolTip(tr("results.fixedRange.tip"))
        self.fixed_range.setChecked(services().prefs.get(pref.RESULTS_FIXED_RANGE))
        self.fixed_range.toggled.connect(self._fixed_toggled)
        options = self.options  # set by add_line_boxes above
        if options is not None:
            options.insertWidget(options.indexOf(self.markers) + 1, self.fixed_range)
        # The time slider sits above the chart, where the eye already is.
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(tr("results.time"))
        self.time_label = TimeLabel()
        self.time_title = QLabel(tr("results.time"), objectName="muted")
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 0, 8, 4)
        row.addWidget(self.time_title)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        row.addWidget(TimeUnitBox(bar))
        self.chart.layout().insertWidget(0, bar)
        self.follow = SliderFollow(self.draw)  # the chart moves with the slider
        self.slider.valueChanged.connect(self._slider_moved)
        self.measured = MeasuredData(self, ms.PROFILE, self.show_measured, self.reload)
        self.kept = KeptCurves(self.plot, self.plot2)  # moving the instant only replaces the curves' data
        self.indexes: dict[str, list[tuple[rs.CaseFolder, rs.ProfileSet]]] = {line: [] for line in LINES}
        self.times: list[float] = []

    def retranslate(self) -> None:
        super().retranslate()
        self.fixed_range.setText(tr("results.fixedRange"))
        self.fixed_range.setToolTip(tr("results.fixedRange.tip"))
        self.time_title.setText(tr("results.time"))
        self.slider.setAccessibleName(tr("results.time"))

    def _fixed_toggled(self, on: bool) -> None:
        services().prefs.set(pref.RESULTS_FIXED_RANGE, on)
        self.draw()

    def show_measured(self, line: str, series: ms.Series) -> None:
        """The curve that ``series`` is compared with: its variable, at its instant."""
        self.boxes[line].choose(series.variable)
        case, profiles = next(((c, ps) for c, ps in self.indexes.get(line, []) if ps.times), (None, None))
        if series.time is not None and case is not None and profiles is not None:
            nearest = rs.nearest_instant(list(profiles.times), series.time - self.page.models.peek(case).origin)
            if nearest in self.times:
                self.slider.setValue(self.times.index(nearest))

    def apply_units(self) -> None:
        self.draw()  # a curve at another instant says which in its name

    def _slider_moved(self, _v: int) -> None:
        if self.times:
            self.time_label.show_time(self.times[self.slider.value()])
        self.follow.moved()

    def reload(self) -> None:
        self.calculated.fill()
        cases = self.page.results.selected()
        req = self.next_load()
        store = self.page.store
        self.status.setText(tr("results.indexing") if cases else tr("results.noneSelected"))

        def work():  # every profile file of both lines, read once (again only when it changes)
            for c in cases:
                self.page.models.get(c)
            return {line: [(c, store.profiles(c, line)) for c in cases] for line in LINES}, self.measured.read(cases)

        def done(found) -> None:
            if req != self._load or not alive(self):
                return
            per_line, measured = found
            self.measured.take(measured)
            self.indexes = per_line
            # One slider for both lines; each line then uses its own nearest instant.
            times = sorted({t for line in LINES for _c, ps in per_line[line] for t in ps.times})
            current = self.times[self.slider.value()] if self.times else None
            self.times = times
            self.slider.blockSignals(True)
            self.slider.setRange(0, max(0, len(times) - 1))
            if times:
                self.slider.setValue(times.index(rs.nearest_instant(times, current)) if current is not None else 0)
            self.slider.blockSignals(False)
            self.time_label.show_time(times[self.slider.value()] if times else None)
            for line in self.boxes:
                cols: list[str] = []
                for _c, ps in per_line[line]:
                    cols += [name for name in ps.columns if not dat.is_time_column(name)
                             and not dat.is_length_column(name) and name not in cols]
                self.fill_line(line, cols)
            self.status.setText("" if times else no_instants(per_line))
            self.draw()

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def draw(self) -> None:
        req = self.next_request()
        if not self.times:
            self.follow.drawing(req, reading=False)
            self.reset_plots()
            self.details.set_dataset(None)
            return
        wanted_time = self.times[self.slider.value()]
        if self.page.tabs.currentWidget() is self:
            self.page.timeline.canvas.set_cursor(wanted_time)  # the instant on the timeline
        wanted = {line: self.selected_variables(line) for line in self.enabled_lines()}
        comparing = any(len(self.indexes.get(line, [])) > 1 for line in wanted)
        fixed = self.fixed_range.isChecked()  # the spans of the whole run, read with the files
        lines = [line for line in LINES if line in wanted or self.measured.of_line(line)]
        picks = profile_picks({line: self.indexes.get(line, []) for line in lines}, wanted_time)

        def show(datasets: list[dat.Dataset]) -> None:
            loaded = [(p.line, p.case, p.time, ds, p.profiles.ranges if fixed else {}) for p, ds in zip(picks, datasets)]
            self._render(loaded, wanted_time, wanted, comparing)

        show_instants(self, req, picks, show)

    def _render(self, loaded, wanted_time, wanted, comparing) -> None:
        notes = []
        curves: list[tuple[Any, ...]] = []  # chart, xs, ys, unit, name, colour, dash, marker, what it measures
        calculated: list[tuple[str, dat.Dataset]] = []
        patterns: list[fp.Shown] = []
        held: HeldRanges = {}
        runs: list[Run] = []
        for line, case, t, ds, ranges in loaded:
            variables = wanted.get(line, [])
            multiple = len(variables) > 1
            plot = self.target(line)
            instants = next((ps.times for c, ps in self.indexes.get(line, []) if c is case), [])
            run = Run(line, case, ds, plot, self.page.models.peek(case).origin, instants=instants, time=t)
            runs.append(run)
            dashed = line == "service" and not self.stacked()
            for k, var in enumerate(variables):
                yi = ds.column_index(lambda name, v=var: name == v)
                if yi < 0:
                    continue
                loc = ds.columns[yi].location
                # Boundary (F) variables against the boundary length, centre (C) against the centre one.
                xi = next((i for i, c in enumerate(ds.columns) if dat.is_length_column(c.name) and c.location == loc),
                          -1)
                if xi < 0:
                    xi = next((i for i, c in enumerate(ds.columns) if dat.is_length_column(c.name)), -1)
                    if xi >= 0 and loc and ds.columns[xi].location and ds.columns[xi].location != loc:
                        notes.append(tr("results.noMatchingAxis", var=var))
                        continue
                if xi < 0:
                    continue
                parts = []
                if comparing:
                    parts.append(self.page.case_name(case))
                if multiple:
                    parts.append(dat.variable_name(ds.columns[yi]))
                if abs(t - wanted_time) > 1e-9:
                    parts.append(tr("results.timeUsed", time=time_text(t), diff=time_text(t - wanted_time, signed=True)))
                xs = [r[xi] for r in ds.rows]
                ys = [r[yi] for r in ds.rows]
                style = self.curve_style(len(curves), case, k, comparing)  # past six series: dashes, then markers
                unit, hint = ds.columns[yi].unit, dat.variable_name(ds.columns[yi])
                curves.append((plot, xs, ys, unit, self.curve_name(line, parts), style.color,
                               "dash" if dashed else style.dash, self.symbol() or style.symbol, hint))
                run.colors[var] = style.color
                calculated.append((var, ds))
                hold_range(held, plot, MultiAxisPlot.axis_key(unit, hint), ranges.get(var))
                if fp.is_pattern_column(var):
                    patterns.append(shown_patterns(self.page.case_name(case), self.page.models.peek(case), ds, yi))
        for curve in self.measured.compare(runs, comparing):
            curves.append(curve)
            if held:  # the axis stays put, and takes the points in
                hold_range(held, curve[0], MultiAxisPlot.axis_key(curve[3], curve[8]), (min(curve[2]), max(curve[2])))
        legend = fp.legend(patterns)
        layout = (self.stacked(), tuple(self.enabled_lines()), tr("results.lengthAxis"),
                  tuple((id(c[0]), MultiAxisPlot.axis_key(c[3], c[8]), *c[5:8]) for c in curves),
                  held_key(held), legend)
        if self.kept.same(layout):  # only the instant moved: the curves take its data
            self.kept.update([(xs, ys, name) for _p, xs, ys, _u, name, *_look in curves])
        else:
            self.reset_plots(tr("results.lengthAxis"), "m")
            drawn = [(plot, plot.add_curve(xs, ys, unit, name, color, dashed=dash, symbol=symbol, hint=hint))
                     for plot, xs, ys, unit, name, color, dash, symbol, hint in curves]
            self.plot.set_patterns(legend)  # the engine writes them for the production line only
            self.finish_plots()
            for plot, units in held.values():
                plot.fix_y(units)
            self.kept.keep(layout, drawn)
        first = loaded[0][3] if loaded else None
        note = _job_note(Path(first.file).parent) if first else ""
        self.details.set_dataset(first, note)
        if not notes and not curves:
            notes = [tr("results.nothingToPlot")]
        notes += calculated_notes(self.page, calculated)
        notes += unread_notes(profiles_unread(self.indexes, wanted))
        self.status.setText("; ".join(notes))


# ---------------------------------------------------------------- Resumo permanente


class SummaryResultsView(Retranslatable, QWidget):
    """Resumo permanente: one pane, Dados (beside Pastas and under the timeline), with everything in the
    file: its header, the table (one variable per row) and the "name = value unit" lines below it. No
    chart, so no chart options."""

    def __init__(self, page: ResultsWorkspace):
        super().__init__()
        self.page = page
        self._request = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.status = plain(QLabel(objectName="muted"))
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.file_label = QLabel(tr("results.file"), objectName="muted")
        self.file = ElidingComboBox(self)  # several summaries (cases compared, or files with suffixes)
        self.file.currentIndexChanged.connect(self.draw)
        self.file_label.setBuddy(self.file)
        row = QHBoxLayout()
        row.addWidget(self.file_label)
        row.addWidget(self.file, 1)
        self.header = plain(QLabel(objectName="muted"))  # the file's header lines, all of them
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details = DatasetDetails(transposed=True)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(8, 8, 8, 8)
        bl.addLayout(row)
        bl.addWidget(self.header)
        bl.addWidget(self.details, 1)
        self.details_panel = Panel(tr("results.data"))
        self.details_panel.body_layout.addWidget(body)
        self.stack = PaneSplitter(Qt.Orientation.Vertical)
        self.stack.add_pane("details", self.details_panel, 1, scroll=False)
        lay.addWidget(self.stack, 1)
        self.retranslate()

    def reload(self) -> None:
        current = self.file.currentData()
        self.file.blockSignals(True)
        self.file.clear()
        for case in self.page.results.selected():
            for f in case.of("summary"):
                self.file.addItem(f"{self.page.case_name(case)} · {f.name}", str(f))
        i = self.file.findData(current)
        self.file.setCurrentIndex(i if i >= 0 else 0)
        self.file.blockSignals(False)
        for w in (self.file_label, self.file):
            w.setVisible(self.file.count() > 1)
        self.status.setText("" if self.file.count() else tr("results.noSummary"))
        self.status.setVisible(not self.file.count())
        self.draw()

    def draw(self) -> None:
        path = self.file.currentData()
        self._request += 1
        req = self._request
        if not path:
            self.details.set_dataset(None)
            self.header.setText("")
            return

        def tell(text: str) -> None:
            self.status.setText(text)
            self.status.setVisible(bool(text))

        def done(ds: dat.Dataset) -> None:
            if req != self._request or not alive(self):
                return
            tell("; ".join(unread_notes([rs.Unread.of(ds)])))
            self.details.set_dataset(ds, _job_note(Path(path).parent))
            lines = [line.lstrip("#").strip() for line in ds.metadata.lines]
            self.header.setText("\n".join(x for x in lines if x))
            self.header.setVisible(bool(self.header.text()))

        def failed(e: BaseException) -> None:
            if req == self._request:
                tell(str(e))

        tasks.run(lambda: dat.read(path), done, failed, owner=self)

    def retranslate(self) -> None:
        self.file_label.setText(tr("results.file"))
        self.details_panel.set_title(tr("results.data"))
        self.stack.refresh_labels()


def case_model(folder: Path) -> Path | None:
    """The model a result folder came from: ``<name>.mr3`` (or ``.json``) beside the folder."""
    for suffix in (".mr3", ".json"):
        p = folder.parent / (folder.name + suffix)
        if p.is_file():
            return p
    return None


def case_run(folder: Path) -> tuple[Path | None, Job | None]:
    """The model and the run that wrote a result folder: from the run's manifest (``input``,
    ``jobId``) when there is one, else the model beside the folder and the last run into it."""
    model: Path | None = None
    job: Job | None = None
    jobs = services().jobs
    try:
        manifest = json.loads((folder / results_mod.MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    if isinstance(manifest, dict):
        source = manifest.get("input")
        if isinstance(source, str) and Path(source).is_file():
            model = Path(source)
        job_id = manifest.get("jobId")
        job = jobs.jobs.get(job_id) if isinstance(job_id, str) else None
    if job is None:
        job = next((j for j in reversed(list(jobs.jobs.values())) if Path(j.output) == folder), None)
    if model is None and job is not None and Path(job.input).is_file():
        model = Path(job.input)
    return model or case_model(folder), job
