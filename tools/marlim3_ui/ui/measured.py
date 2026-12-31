"""Measured data in Tendências and Perfis (``core/measured.py``): the points on the chart, and under it a table that
says how far each case is from them."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ..app.services import RESULTS, services
from ..core import calculated as calc
from ..core import dat, units
from ..core import measured as ms
from ..core import results_service as rs
from ..core import unit_system as us
from ..core.i18n import tr
from . import icons
from .calculated import DIFFERENCE
from .live import Retranslatable, UnitAware, say
from .measured_dialog import Known, MeasuredDialog
from .theme import tokens

if TYPE_CHECKING:
    from .results_page import ResultsWorkspace, _ChartTab

SYMBOLS = ("o", "s", "t", "d", "star", "p")  # by the place of a series in the table
KEY = Qt.ItemDataRole.UserRole
MOST_ROWS = 6  # seen without scrolling
COLUMNS = ("name", "variable", "where", "case", "points", "unit", "mean", "absolute", "rms", "worst", "relative")
#: chart, xs, ys, unit, name, colour, dash, marker, what it measures
Curve = tuple[Any, list[float], list[float], str, str, str, str, str, str]


@dataclass
class Run:
    """What a view read of a case, to be compared with what was measured."""

    line: str
    case: rs.CaseFolder
    ds: dat.Dataset
    plot: Any
    origin: float = 0.0  # s, on the clock of the whole simulation
    place: rs.TrendPosition | None = None  # of a trend, and all those of the case
    places: Sequence[rs.TrendPosition] = ()
    instants: Sequence[float] = ()  # of a profile: those of its file, and the one shown
    time: float = 0.0
    colors: dict[str, str] = field(default_factory=dict)  # of the variables drawn


@dataclass(frozen=True)
class _Line:
    """A row of the table."""

    key: tuple[Path, int]  # the file of the series, and its place there
    series: ms.Series
    case: str = ""
    errors: ms.Errors | None = None
    unit: str = ""
    note: str = ""


def _axis(ds: dat.Dataset, column: int, kind: str) -> int:
    """The column with the times, or with the lengths at which ``column`` is (faces or centres of the cells)."""
    if kind == ms.TREND:
        return ds.column_index(dat.is_time_column)
    at = [i for i, c in enumerate(ds.columns) if dat.is_length_column(c.name)]
    return next((i for i in at if ds.columns[i].location == ds.columns[column].location), at[0] if at else -1)


class MeasuredData(Retranslatable, UnitAware, QWidget):
    """Under the chart of ``view`` while there is data of its ``kind``; ``button``, beside Opções, brings more."""

    def __init__(self, view: _ChartTab, kind: str, where: Callable[[str, ms.Series], None],
                 reload: Callable[[], None]):
        super().__init__()
        self.view, self.kind, self.go_to, self.reload = view, kind, where, reload
        self.page: ResultsWorkspace = view.page
        self.files: dict[Path, list[ms.Series]] = {}
        self.cases: dict[Path, str] = {}  # the first case of each file
        self.lines: list[_Line] = []
        self.button = say(QPushButton(icons.icon("measured"), ""), setText="measured.button", setToolTip="measured.button.tip")
        self.button.clicked.connect(lambda: self.add())
        self.title = say(QLabel(objectName="sectionTitle"), setText="measured.title")
        self.edit_btn = say(QPushButton(), setText="measured.change")
        self.remove_btn = say(QPushButton(), setText="measured.remove")
        self.edit_btn.clicked.connect(lambda: self.edit())
        self.remove_btn.clicked.connect(self.remove)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._ticked)
        self.table.itemDoubleClicked.connect(lambda item: self._go(item.row()))
        self.table.itemSelectionChanged.connect(self._selected)
        bar = QHBoxLayout()
        bar.addWidget(self.title, 1)
        for b in (self.edit_btn, self.remove_btn):
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 8)
        lay.setSpacing(4)
        lay.addLayout(bar)
        lay.addWidget(self.table)
        self.hide()
        view.status_row.insertWidget(1, self.button, 0, Qt.AlignmentFlag.AlignTop)
        chart = view.chart.layout()
        if chart is not None:
            chart.addWidget(self)
        self.retranslate()
        self._selected()

    # ---- the files

    def read(self, cases: Sequence[rs.CaseFolder]) -> tuple[dict[Path, list[ms.Series]], dict[Path, str], list[str]]:
        """The data of ``cases``, whose models were read; for a worker."""
        files: dict[Path, list[ms.Series]] = {}
        names: dict[Path, str] = {}
        problems = []
        for case in cases:
            model = self.page.models.peek(case)
            path = ms.file_of(model.path, case.path, model.origin)
            if path in names:
                continue
            names[path] = self.page.case_name(case)
            try:
                files[path] = ms.load(path)
            except ms.BadFile:
                problems.append(tr("measured.bad.file", path=path))
            except OSError as e:
                problems.append(str(e))
        return files, names, problems

    def take(self, found: tuple[dict[Path, list[ms.Series]], dict[Path, str], list[str]]) -> None:
        self.files, self.cases, problems = found
        for text in problems:
            services().problem.emit(RESULTS, text)
        self.button.setEnabled(bool(self.files))
        self.setVisible(any(True for _ in self._series()))

    def _series(self, line: str | None = None) -> Iterable[tuple[tuple[Path, int], ms.Series]]:
        for path, found in self.files.items():
            for i, series in enumerate(found):
                if series.kind == self.kind and line in (None, series.line):
                    yield (path, i), series

    def of_line(self, line: str) -> bool:
        return any(True for _ in self._series(line))

    def places(self, line: str, places: Sequence[rs.TrendPosition]) -> list[rs.TrendPosition]:
        """Those of ``places``, the trend points of a case, where something was measured."""
        found = [ms.at_place(s, places) for _k, s in self._series(line)]
        return [p for p in places if p in found]

    # ---- against the results

    def compare(self, runs: Sequence[Run], comparing: bool, late: Callable[[rs.CaseFolder], float] | None = None,
                draw: bool = True) -> list[Curve]:
        """Fill the table with the errors of ``runs``, and give the points to draw. ``late``: when each case starts
        on the axis of the chart."""
        self.lines, curves = [], []
        drawn: set[tuple[Any, float]] = set()
        for place, (key, series) in enumerate(self._series()):
            found = [(run, column) for run in runs if run.line == series.line
                     and (run.place is None or ms.at_place(series, run.places) is run.place)
                     and (column := ms.column_of(series, run.ds)) >= 0]
            if not found:
                self.lines.append(_Line(key, series, note=tr("measured.absent")))
            for run, column in found:
                line = self._line(key, series, run, column)
                self.lines.append(line)
                color = run.colors.get(run.ds.columns[column].name)
                shift = (late(run.case) if late is not None else 0.0) - run.origin
                if not draw or not series.shown or color is None or line.note or (key, shift) in drawn:
                    continue
                drawn.add((key, shift))
                unit = run.ds.columns[column].unit
                curves.append((run.plot, [x + shift for x, _v in series.points] if self.kind == ms.TREND
                               else [x for x, _v in series.points], ms.values_in(series, unit), unit,
                               tr("measured.legend", name=series.name), tokens().text if comparing else color, "none",
                               SYMBOLS[place % len(SYMBOLS)], dat.variable_name(run.ds.columns[column])))
        self._fill()
        return curves

    def _line(self, key: tuple[Path, int], series: ms.Series, run: Run, column: int) -> _Line:
        name, unit = self.page.case_name(run.case), run.ds.columns[column].unit
        if self.kind == ms.PROFILE and series.time is not None:
            nearest = rs.nearest_instant(list(run.instants), series.time - run.origin)
            if nearest is None or nearest != run.time:
                at = us.measure((nearest or 0.0) + run.origin, "s", "tempo", 1)
                return _Line(key, series, name, note=tr("measured.otherTime", time=at))
        axis = _axis(run.ds, column, self.kind)
        start = run.origin if self.kind == ms.TREND else 0.0
        errors = ms.errors([row[axis] + start for row in run.ds.rows], [row[column] for row in run.ds.rows],
                           series, unit) if axis >= 0 else None
        if errors is None or not errors.compared:
            return _Line(key, series, name, note=tr("measured.outside"))
        return _Line(key, series, name, errors, unit)

    # ---- the table

    def _fill(self) -> None:
        kept = self.table.currentRow()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.lines))
        for r, line in enumerate(self.lines):
            for c, (text, tip) in enumerate(self._texts(line)):
                item = QTableWidgetItem(text)
                item.setToolTip(tip or text)
                if c >= COLUMNS.index("points"):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 0:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if line.series.shown else Qt.CheckState.Unchecked)
                self.table.setItem(r, c, item)
        self.table.setColumnHidden(COLUMNS.index("case"), len({line.case for line in self.lines if line.case}) < 2)
        if 0 <= kept < len(self.lines):
            self.table.selectRow(kept)
        self.table.blockSignals(False)
        header = self.table.horizontalHeader().sizeHint().height()
        rows = min(max(len(self.lines), 1), MOST_ROWS) * self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(header + rows + 2 * self.table.frameWidth() + 14)  # a scroll bar under them
        self._selected()

    def _texts(self, line: _Line) -> list[tuple[str, str]]:
        series, e = line.series, line.errors
        if series.place is not None:
            where = series.place.label
        else:
            where = us.measure(series.time, "s", "tempo", 1) if series.time is not None else tr("measured.anyTime")
        out = [(series.name, ""), (dat.variable_name(dat.Column(series.variable, "", "")), series.variable), (where, ""),
               (line.case, "")]
        if e is None:
            return [*out, (line.note, line.note), ("", ""), *[("—", line.note)] * 5]
        shown = us.current().display_unit(line.unit, DIFFERENCE) or line.unit

        def error(value: float) -> tuple[str, str]:
            factor = units.transform(line.unit, shown, difference=True)[0]
            return f"{value * factor:.4g}", ""

        relative = f"{e.relative:.1%}" if e.relative is not None else "—"
        return [*out, (f"{e.compared}/{e.points}", tr("measured.col.points.tip")), (units.label(shown), ""),
                *map(error, (e.mean, e.absolute, e.rms, e.worst)), (relative, "")]

    def _chosen(self) -> _Line | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() is not None else []
        return self.lines[rows[0].row()] if rows and rows[0].row() < len(self.lines) else None

    def _selected(self) -> None:
        for b in (self.edit_btn, self.remove_btn):
            b.setEnabled(self._chosen() is not None)

    def _go(self, row: int) -> None:
        if 0 <= row < len(self.lines):
            self.go_to(self.lines[row].series.line, self.lines[row].series)

    # ---- changes

    def _write(self, path: Path, series: list[ms.Series]) -> None:
        try:
            ms.save(path, series)
        except OSError as e:
            services().problem.emit(RESULTS, str(e))
            return
        services().settled.emit(RESULTS, "")
        self.reload()

    def _ticked(self, item: QTableWidgetItem) -> None:
        if item.column() != 0 or item.row() >= len(self.lines):
            return
        path, i = self.lines[item.row()].key
        on = item.checkState() == Qt.CheckState.Checked
        found = list(self.files[path])
        if found[i].shown != on:
            found[i] = replace(found[i], shown=on)
            QTimer.singleShot(0, self, lambda: self._write(path, found))  # once the table is done with the click

    def _known(self, line: str) -> Known:
        view = self.view
        listed = {name: [box.variables.item(i).text() for i in range(box.variables.count())]
                  for name, box in view.boxes.items()}
        chosen = view.selected_variables(line)
        places = {name: [ms.Place(p.label, p.length, p.file.name) for p in next((ps for ps in per_case if ps), [])]
                  for name, per_case in getattr(view, "positions", {}).items()}
        combo = view.boxes[line].position
        current = combo.currentData() if combo is not None else None
        files = [(name, path) for path, name in self.cases.items() if path in self.files]
        return Known(self.kind, listed, places, files, line, chosen[0] if chosen else "",
                     places[line][current] if isinstance(current, int) and current < len(places.get(line, [])) else None)

    def add(self) -> None:
        line = next(iter(self.view.enabled_lines()), "production")
        dialog = MeasuredDialog(self._known(line), parent=self)
        if dialog.exec() and dialog.file is not None:
            found = list(self.files.get(dialog.file, []))
            for new in dialog.series:
                found.append(ms.renamed(found, new))
            self._write(dialog.file, found)
        dialog.deleteLater()

    def edit(self) -> None:
        line = self._chosen()
        if line is None:
            return
        (path, i), known = line.key, self._known(line.series.line)
        dialog = MeasuredDialog(replace(known, files=[(self.cases.get(path, ""), path)]), line.series, self)
        if dialog.exec():
            found = list(self.files[path])
            found[i:i + 1] = [ms.renamed(found, new, keep=i) for new in dialog.series]
            self._write(path, found)
        dialog.deleteLater()

    def remove(self) -> None:
        line = self._chosen()
        if line is None:
            return
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(self, tr("measured.remove"), tr("measured.removeAsk", name=line.series.name)) == yes:
            path, i = line.key
            self._write(path, [s for j, s in enumerate(self.files[path]) if j != i])

    # ---- live

    def apply_units(self) -> None:
        self._fill()

    def retranslate(self) -> None:
        self.table.setHorizontalHeaderLabels([tr("measured.col." + c) for c in COLUMNS])
        self.table.setAccessibleName(tr("measured.title"))
        for c, name in enumerate(COLUMNS):
            if name in ("mean", "absolute", "rms", "worst", "relative", "points"):
                header = self.table.horizontalHeaderItem(c)
                if header is not None:
                    header.setToolTip(tr(f"measured.col.{name}.tip"))
        self._fill()


def same_variable(a: str, b: str) -> bool:
    """Whether two columns are of the same variable, whatever their language."""
    return a == b or calc.key_of(dat.variable_name(dat.Column(a, "", ""))) == calc.key_of(
        dat.variable_name(dat.Column(b, "", "")))
