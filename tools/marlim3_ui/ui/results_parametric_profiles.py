"""Resultados › Perfis paramétricos: the profiles of the cases of a standard parametric analysis (``tipoAP`` 0
written with ``imprimePerfil``), ``core.parametric``.

The chart draws a profile variable against the length, one curve per case checked, at the chosen line and
instant. On the right, **Options** (variable, line, instant, markers) over **Cases**: a table of every case and
its conditions (the value of each swept parameter, and whether it ran), where the cases drawn are checked and
carry their curve's colour. The table sorts by any column, *All* and *None* check every case shown, and *Only
the cases drawn* leaves the others out. At first the cases of the first swept parameter are drawn, the other
parameters held at their first value.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..app import preferences as pref
from ..app.services import services
from ..core import dat
from ..core import flow_patterns as fp
from ..core import parametric as pm
from ..core.case_model import shown_patterns
from ..core.i18n import tr
from ..core.results_service import CaseFolder, Unread
from . import tasks
from .live import UnitAware
from .results_page import _ChartTab, _form
from .results_parametric import MAX_CURVES, _unit, _value, pick_file, profile_xy
from .results_parts import swatch, unread_notes
from .table_tools import TableTools
from .time_unit import time_text
from .widgets import ElidingComboBox, PaneSplitter, Panel, alive, plain_tip

CASE = Qt.ItemDataRole.UserRole  # the case number, on the first column's item


def first_family(table: pm.ParametricTable) -> list[int]:
    """The cases drawn at first: every value of the first swept parameter, the others at their first value
    (failed cases left out)."""
    swept = [k for k, p in enumerate(table.parameters) if len(p.values) > 1]
    chosen = {k: table.parameters[k].values[:1] for k in swept[1:]}
    return [i for i in pm.matching_cases(table, chosen) if not table.failed[i]][:MAX_CURVES]


class _NumberItem(QTableWidgetItem):
    """Sorts by value, not by text."""

    def __lt__(self, other) -> bool:
        a, b = self.data(Qt.ItemDataRole.EditRole), other.data(Qt.ItemDataRole.EditRole)
        return a < b if isinstance(a, float) and isinstance(b, float) else super().__lt__(other)


class ParametricProfilesView(UnitAware, _ChartTab):
    def __init__(self, page):
        super().__init__(page, legend_top=True)
        self.display.hide()  # one chart: Exibição (same chart or stacked) does not apply
        self.table: pm.ParametricTable | None = None
        self._details_request = 0
        self.drawn: list[int] = []  # the cases checked, in the order drawn (their colours)
        self.file = ElidingComboBox(self)
        self.file.currentIndexChanged.connect(self._read)
        self.combos = {key: ElidingComboBox(self) for key in ("variable", "line", "instant")}
        self.combos["line"].currentIndexChanged.connect(self._line_changed)
        for key in ("variable", "instant"):
            self.combos[key].currentIndexChanged.connect(self.draw)
        self.labels = {key: QLabel(objectName="muted") for key in ("file", "variable", "line", "instant")}
        self._build_panes()
        self.retranslate()

    # ---- panes: Options over Cases, beside the chart

    def _build_panes(self) -> None:
        options = QWidget()
        lay = QVBoxLayout(options)
        lay.setContentsMargins(12, 8, 12, 12)
        form = _form()
        for key, combo in (("file", self.file), *self.combos.items()):
            self.labels[key].setBuddy(combo)
            form.addRow(self.labels[key], combo)
        lay.addLayout(form)
        lay.addWidget(self.markers)
        lay.addWidget(self.image_btn)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(options)
        self.options_panel = Panel(tr("results.options"))
        self.options_panel.body_layout.addWidget(scroll)

        self.cases = QTableWidget(0, 0)
        self.cases.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.cases.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cases.verticalHeader().hide()
        self.cases.itemChanged.connect(self._case_toggled)
        self.cases.currentCellChanged.connect(lambda *_a: self._show_details())
        self.case_tools = TableTools(self.cases, "results.parametricCases", dynamic=True)
        self.all_btn = QPushButton()
        self.all_btn.clicked.connect(lambda: self._check_shown(True))
        self.none_btn = QPushButton()
        self.none_btn.clicked.connect(lambda: self._check_shown(False))
        self.only_drawn = QCheckBox()
        self.only_drawn.toggled.connect(lambda _on: self._filter_rows())
        self.count = QLabel(objectName="muted")
        self.count.setWordWrap(True)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout()
        for w in (self.all_btn, self.none_btn, self.only_drawn):
            row.addWidget(w)
        row.addStretch(1)
        bl.addLayout(row)
        bl.addWidget(self.cases, 1)
        bl.addWidget(self.count)
        self.cases_panel = Panel(tr("parametric.casesPane"))
        self.cases_panel.body_layout.addWidget(body)

        self.panes = PaneSplitter(Qt.Orientation.Vertical)
        self.panes.setMinimumWidth(300)
        self.panes.add_pane("options", self.options_panel, 0)
        self.panes.add_pane("cases", self.cases_panel, 1, scroll=False)
        self.split.replaceWidget(1, self.panes)
        self.split.panes.pop("controls", None)  # replaced by Options and Cases
        self.controls_panel.rail.hide()
        self.controls_panel.hide()
        self.controls_panel.setParent(self)
        self.split.setSizes([800, 420])
        prefs = services().prefs
        if not self.panes.restore(prefs.get(pref.PANE_SIZES.of(self._key())),
                                  prefs.get(pref.PANE_COLLAPSED.of(self._key()))):
            self.panes.setSizes([170, 530])  # the cases table takes the height
        self.panes.splitterMoved.connect(lambda *_a: self._save_panes())
        self.panes.collapsedChanged.connect(lambda *_a: self._save_panes())

    # ---- loading

    def reload(self) -> None:
        current = self.file.currentData()
        self.file.blockSignals(True)
        self.file.clear()
        for case in self.page.results.selected():
            f = pick_file(case.of("parametric"))
            if f is not None and f.name.casefold() == pm.RELATION_FILE.casefold():  # standard runs only
                self.file.addItem(f"{self.page.case_name(case)} · {f.name}", str(f))
        i = self.file.findData(current)
        self.file.setCurrentIndex(i if i >= 0 else 0)
        self.file.blockSignals(False)
        for w in (self.file, self.labels["file"]):
            w.setVisible(self.file.count() > 1)
        self._read()

    def _read(self) -> None:
        path = self.file.currentData()
        req = self.next_load()
        if not path:
            self._set_table(None)
            return

        case = self.case()

        def work() -> pm.ParametricTable:
            if case is not None:
                self.page.models.get(case)
            return pm.read(path)

        def done(table: pm.ParametricTable) -> None:
            if req == self._load and alive(self):  # ``_load``: the counter of ``next_load``
                self._set_table(table)

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def case(self) -> CaseFolder | None:
        """The case whose study is shown."""
        path = Path(self.file.currentData() or "")
        return next((c for c in self.page.results.selected() if path in c.files), None)

    def _set_table(self, table: pm.ParametricTable | None) -> None:
        same = (table is not None and self.table is not None
                and [p.raw for p in table.parameters] == [p.raw for p in self.table.parameters])
        self.table = table
        if table is None:
            self.drawn = []
        elif same:
            self.drawn = [i for i in self.drawn if i < table.cases]
        else:
            self.drawn = first_family(table)
        line = self.combos["line"]
        line.blockSignals(True)
        current = line.currentData()
        line.clear()
        for ln in table.lines() if table is not None else []:
            line.addItem(tr("xy." + ln), ln)
        line.setCurrentIndex(max(0, line.findData(current)))
        line.blockSignals(False)
        for w in (line, self.labels["line"]):
            w.setVisible(line.count() > 1)
        self._fill_choices()
        self._fill_cases()
        self.draw()

    def _line_changed(self) -> None:
        self._fill_choices()
        self.draw()

    def _fill_choices(self) -> None:
        """The variables and instants of the line chosen (kept when the new line has them)."""
        table, line = self.table, self.combos["line"].currentData()
        variable, instant = self.combos["variable"], self.combos["instant"]
        for combo in (variable, instant):
            combo.blockSignals(True)
        kept = variable.currentData(), instant.currentData()
        variable.clear()
        instant.clear()
        if table is not None and line:
            for c in table.profile_columns.get(line, []):
                variable.addItem(f"{dat.variable_name(dat.Column(c.name, c.unit, c.location))} ({c.unit})", c.name)
            for t in table.instants(line):
                instant.addItem(time_text(t, whole=True), t)
        for combo, value in zip((variable, instant), kept):
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        for w in (instant, self.labels["instant"]):
            w.setVisible(instant.count() > 1)

    # ---- the cases table

    def _fill_cases(self) -> None:
        """Every case: its number (checked when drawn), the swept parameters and whether it ran."""
        t = self.cases
        t.blockSignals(True)
        t.setSortingEnabled(False)
        table = self.table or pm.ParametricTable("")
        swept = [k for k, p in enumerate(table.parameters) if len(p.values) > 1]
        units = [_unit(p.unit, p.name) for p in table.parameters]
        headers = [tr("parametric.case"), *(table.parameters[k].name.rpartition(" · ")[2] + units[k] for k in swept),
                   tr("parametric.outcome")] if self.table is not None else []
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        for col, k in enumerate(swept, 1):  # the full name (the source or fluid it belongs to) on hover
            header = t.horizontalHeaderItem(col)
            if header is not None:
                header.setToolTip(plain_tip(table.parameters[k].name + units[k]))
        t.setRowCount(table.cases)
        for i in range(table.cases):
            first = _NumberItem(str(i))
            first.setData(Qt.ItemDataRole.EditRole, float(i))
            first.setData(CASE, i)
            first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Checked if i in self.drawn else Qt.CheckState.Unchecked)
            t.setItem(i, 0, first)
            for col, k in enumerate(swept, 1):
                p = table.parameters[k]
                item = _NumberItem(_value(table.rows[i][k], p.unit, p.name))
                item.setData(Qt.ItemDataRole.EditRole, float(item.text()))  # sorts by value
                t.setItem(i, col, item)
            t.setItem(i, len(headers) - 1, QTableWidgetItem(
                tr("parametric.failedCase") if table.failed[i] else tr("parametric.ranCase")))
            if not table.profiles.get(i):
                first.setFlags(first.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)  # no profile written
        t.setSortingEnabled(True)
        t.resizeColumnsToContents()
        t.blockSignals(False)
        self._mark_drawn()
        self._filter_rows()

    def apply_units(self) -> None:
        self._fill_cases()
        instant = self.combos["instant"]
        for i in range(instant.count()):
            instant.setItemText(i, time_text(instant.itemData(i), whole=True))

    def _first(self, row: int) -> QTableWidgetItem:
        """The row's first item: the case number, its check box and colour."""
        item = self.cases.item(row, 0)
        assert item is not None
        return item

    def _mark_drawn(self) -> None:
        """The swatch of each drawn case: the colour of its curve."""
        t = self.cases
        t.blockSignals(True)
        for r in range(t.rowCount()):
            item = self._first(r)
            case = item.data(CASE)
            item.setIcon(swatch(self.drawn.index(case)) if case in self.drawn else QIcon())
        t.blockSignals(False)
        self.count.setText(tr("parametric.drawnCount", count=len(self.drawn), total=t.rowCount()))

    def _case_toggled(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        case = item.data(CASE)
        if item.checkState() == Qt.CheckState.Checked and case not in self.drawn:
            self.drawn.append(case)
        elif item.checkState() != Qt.CheckState.Checked and case in self.drawn:
            self.drawn.remove(case)
        self._mark_drawn()
        self._filter_rows()
        self.draw()

    def _check_shown(self, on: bool) -> None:
        """All / None: every case the table shows (sorted as shown), at most ``MAX_CURVES`` drawn."""
        t = self.cases
        shown = [self._first(r).data(CASE) for r in range(t.rowCount()) if not t.isRowHidden(r)
                 and self._first(r).flags() & Qt.ItemFlag.ItemIsUserCheckable]
        if on:
            self.drawn += [c for c in shown if c not in self.drawn and self.table is not None
                           and not self.table.failed[c]]
            self.drawn = self.drawn[:MAX_CURVES]
        else:
            self.drawn = [c for c in self.drawn if c not in shown]
        t.blockSignals(True)
        for r in range(t.rowCount()):
            item = self._first(r)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Checked if item.data(CASE) in self.drawn else Qt.CheckState.Unchecked)
        t.blockSignals(False)
        self._mark_drawn()
        self._filter_rows()
        self.draw()

    def _filter_rows(self) -> None:
        only = self.only_drawn.isChecked()
        for r in range(self.cases.rowCount()):
            self.cases.setRowHidden(r, only and self._first(r).data(CASE) not in self.drawn)

    def _show_details(self) -> None:
        """Data: the profile of the case highlighted in the table (else the first drawn), at the instant chosen."""
        table, line, instant = self.table, self.combos["line"].currentData(), self.combos["instant"].currentData()
        row = self.cases.currentRow()
        case = self._first(row).data(CASE) if 0 <= row < self.cases.rowCount() else None
        if case is None and self.drawn:
            case = self.drawn[0]
        path = table.profiles.get(case, {}).get(line, {}).get(instant) if table is not None and case is not None else None
        self._details_request += 1
        req = self._details_request
        if not path:
            self.details.set_dataset(None)
            return

        def done(ds: dat.Dataset) -> None:
            if req == self._details_request and alive(self):  # the last case highlighted, not the last one read
                self.details.set_dataset(ds)

        tasks.run(lambda: dat.read(path), done, lambda e: self.status.setText(str(e)), owner=self)

    # ---- drawing

    def draw(self) -> None:
        req = self.next_request()
        table = self.table
        if table is None or not table.profiles:
            self.reset_plots()
            self.finish_plots()
            self.status.setText(tr("parametric.noProfiles"))
            return
        line, instant = self.combos["line"].currentData(), self.combos["instant"].currentData()
        column = self.combos["variable"].currentData()
        files = [(i, table.profiles.get(i, {}).get(line, {}).get(instant)) for i in self.drawn[:MAX_CURVES]]
        values = [{table.rows[i][k] for i in self.drawn} for k in range(len(table.parameters))]
        varying = {k for k, v in enumerate(values) if len(v) > 1}  # the legend names only what differs
        owner = self.case()
        failed = sum(table.failed)
        about = " · ".join([tr("parametric.cases", count=table.cases, format=tr("parametric.standard"))]
                           + ([tr("parametric.failed", count=failed)] if failed else []))
        self.status.setText(about)

        def work():
            return [(n, i, dat.read(f)) for n, (i, f) in enumerate(files) if f]

        def done(loaded) -> None:
            if req != self._request or not alive(self):
                return  # an older answer never replaces the current choice
            self.status.setText(" · ".join([about, *unread_notes(Unread.of(ds) for _n, _i, ds in loaded)]))
            self.reset_plots(tr("results.lengthAxis"), "m")
            unit = ""
            patterns: list[fp.Shown] = []
            for n, i, ds in loaded:
                xy = profile_xy(ds, column)
                if xy is None:
                    continue
                if owner is not None and fp.is_pattern_column(column):  # one model: the same criteria for every case
                    yi = ds.column_index(lambda name: name == column)
                    patterns.append(shown_patterns("", self.page.models.peek(owner), ds, yi))
                unit = ds.columns[ds.column_index(lambda name: name == column)].unit
                style = self.curve_style(n, None, 0, False)
                label = " · ".join(x for x in (f"#{i}", pm.case_label(table, i, only=varying)) if x)
                self.plot.add_curve(xy[0], xy[1], unit, label, style.color, dashed=style.dash,
                                    symbol=self.symbol() or style.symbol)
            if column:
                self.plot.getPlotItem().setLabel("left", dat.variable_name(dat.Column(column, unit, "")),
                                                 units=unit or None)
            self.plot.set_patterns(fp.legend(patterns))
            self.finish_plots()
            self._show_details()

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def retranslate(self) -> None:
        super().retranslate()
        for key, text in (("file", "results.file"), ("variable", "parametric.variable"),
                          ("line", "parametric.line"), ("instant", "parametric.instant")):
            self.labels[key].setText(tr(text))
        for panel, key in ((self.options_panel, "results.options"), (self.cases_panel, "parametric.casesPane")):
            if panel is not None:
                panel.set_title(tr(key))
        self.all_btn.setText(tr("parametric.all"))
        self.none_btn.setText(tr("parametric.noneCases"))
        self.only_drawn.setText(tr("parametric.onlyDrawn"))
        if self.panes is not None:
            self.panes.refresh_labels()
        if self.table is not None:
            self._set_table(self.table)


__all__ = ["ParametricProfilesView", "first_family"]
