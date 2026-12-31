"""Modelos › Transientes: every input that changes over simulated time, plotted against time
(rules in ``core/transients.py``).

* **Variáveis no tempo** (left): a tree of only what changes, object › variable (with its unit); the
  check boxes choose what is drawn, a double click opens the object in Tabela.
* **Gráficos** (right): one chart per unit, the series with that unit together, stacked with their time
  axes linked, as many as needed; each series is carried at its last value to ``tempoFinal``.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..live import Retranslatable, Themed, UnitAware
from ...core import output as out
from ...core import transients as trn
from ...core import unit_system as us
from ...core.i18n import tr
from ..charts import MultiAxisPlot, series_color
from ..widgets import LazyRefresh, Panel, PaneSplitter
from .steady_view import model_of

POINTER_ROLE = Qt.ItemDataRole.UserRole
CHART_HEIGHT = 260


class TransientsView(Retranslatable, Themed, UnitAware, LazyRefresh, QWidget):
    def __init__(self, docs, open_table, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.open_table = docs, open_table
        self.series: list[trn.Series] = []
        self.hidden: set[str] = set()  # pointers unchecked in the tree
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemChanged.connect(self._checked)
        self.tree.itemDoubleClicked.connect(self._open)
        self.nav = Panel(tr("trn.nav"))
        self.nav.body_layout.addWidget(self.tree)
        self.charts_box = QWidget()
        self.charts_layout = QVBoxLayout(self.charts_box)
        self.charts_layout.setContentsMargins(8, 4, 8, 8)
        self.charts_layout.setSpacing(8)
        self.chart_scroll = QScrollArea(objectName="panelScroll")
        self.chart_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chart_scroll.setWidgetResizable(True)
        self.chart_scroll.setWidget(self.charts_box)
        self.charts = Panel(tr("trn.charts"))
        self.charts.body_layout.addWidget(self.chart_scroll)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("nav", self.nav, 0)
        self.split.add_pane("charts", self.charts, 1)
        self.split.setSizes([300, 900])
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.plots: list[MultiAxisPlot] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.split, 1)
        lay.addWidget(self.empty, 1)
        docs.changed.connect(self.request_refresh)
        self.retranslate()

    def refresh(self) -> None:
        model = model_of(self.docs)
        found = trn.series(model) if model is not None else []
        system = us.current()  # the values and units shown (Preferências › Unidades)
        self.series = [replace(s, values=tuple(system.to_display(v, s.unit, s.key) for v in s.values),
                               unit=system.shown(s.unit, s.key) if s.unit else "")
                       for s in trn.with_units(found, self._unit)]
        self.split.setVisible(bool(self.series))
        self.empty.setVisible(not self.series)
        self.empty.setText(tr("trn.empty") if model is not None else tr("steady.empty"))
        self._fill_tree()
        self._draw(out.final_time(model) if model is not None else None)

    def _unit(self, pointer: str) -> str:
        help_ = self.docs.help_for(pointer)
        return help_.unit if help_ is not None and help_.unit else ""

    def _fill_tree(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        owners: dict[str, QTreeWidgetItem] = {}
        for s in self.series:
            parent = owners.get(s.owner)
            if parent is None:
                parent = QTreeWidgetItem([s.label])
                parent.setData(0, POINTER_ROLE, s.owner)
                parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                self.tree.addTopLevelItem(parent)
                owners[s.owner] = parent
            child = QTreeWidgetItem([f"{s.key} ({s.unit})" if s.unit else s.key])
            child.setData(0, POINTER_ROLE, s.pointer)
            child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            child.setCheckState(0, Qt.CheckState.Unchecked if s.pointer in self.hidden else Qt.CheckState.Checked)
            child.setToolTip(0, f"{s.pointer} · {len(s.times)}")
            parent.addChild(child)
        self.tree.expandAll()
        self.tree.blockSignals(False)

    def _checked(self, item: QTreeWidgetItem, _column: int) -> None:
        changed = False
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            if parent is None:
                continue
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child is None:
                    continue
                ptr = child.data(0, POINTER_ROLE)
                hide = child.checkState(0) == Qt.CheckState.Unchecked
                if hide != (ptr in self.hidden):
                    changed = True
                    (self.hidden.add if hide else self.hidden.discard)(ptr)
        if changed:
            model = model_of(self.docs)
            self._draw(out.final_time(model) if model is not None else None)

    def _open(self, item: QTreeWidgetItem, _column: int) -> None:
        ptr = item.data(0, POINTER_ROLE)
        if ptr and self.open_table is not None:
            up = item.parent()
            owner = ptr if up is None else up.data(0, POINTER_ROLE)
            self.open_table(owner)

    def _draw(self, final: float | None) -> None:
        for plot in self.plots:
            self.charts_layout.removeWidget(plot)
            plot.deleteLater()
        self.plots = []
        while self.charts_layout.count():
            self.charts_layout.takeAt(0)
        shown = [s for s in self.series if s.pointer not in self.hidden]
        first: MultiAxisPlot | None = None
        n = 0
        for unit, group in trn.by_unit(shown):
            plot = MultiAxisPlot(export_name=f"transientes-{unit or 'adimensional'}", units_key="transients")
            plot.reset(tr("trn.time"), "s")
            for s in group:
                xs, ys = trn.extended(s, final)
                plot.add_curve(xs, ys, unit, s.name, series_color(n), symbol="o")
                n += 1
            plot.finish()
            plot.getPlotItem().setLabel("left", unit or tr("trn.noUnit"))
            plot.setMinimumHeight(CHART_HEIGHT)
            if first is None:
                first = plot
            else:
                plot.setXLink(first)
            self.plots.append(plot)
            self.charts_layout.addWidget(plot)
        self.charts_layout.addStretch(1)
        ends = [s.times[-1] for s in shown if s.times] + ([final] if final is not None else [])
        if first is not None and ends:  # the whole simulation, from 0 (the linked charts follow)
            first.setXRange(min(0.0, min(s.times[0] for s in shown)), max(ends), padding=0.02)

    def apply_units(self) -> None:
        self.request_refresh()

    def apply_theme(self) -> None:
        self.request_refresh()  # the curves in the new colours

    def retranslate(self) -> None:
        self.nav.title.setText(tr("trn.nav"))
        self.charts.title.setText(tr("trn.charts"))
        self.split.refresh_labels()
        if model_of(self.docs) is not None:
            self.request_refresh()
