"""The window where measured data comes in: a table pasted, typed or opened from a file, and what each column is.

One table can bring many series, one per column; a series is changed in the same window, as a table of its own. The
rules for reading a table are in ``core/measured.py``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QTableWidget, QVBoxLayout, QWidget,
)

from ..core import dat, numbers, units
from ..core import measured as ms
from ..core import unit_system as us
from ..core.i18n import tr
from .components.icon_label import IconLabel
from .widgets import ElidingComboBox, plain

DATE = "%Y-%m-%d %H:%M:%S"
FIRST_UNITS = {ms.TREND: ("s", "min", "h", "d"), ms.PROFILE: ("m", "km", "ft")}
FIRST_HINT = {ms.TREND: ("s", "tempo"), ms.PROFILE: ("m", "comprimentoMedido")}


def unit_in(name: str) -> str:
    """The unit in the name of a column of the results (``Pressao (kgf/cm2) C``)."""
    found = dat.UNIT_RE.findall(name)
    return units.canonical(found[-1]) or "" if found else ""


@dataclass(frozen=True)
class Known:
    """What the results shown have, for the columns to be matched with."""

    kind: str
    variables: dict[str, list[str]]  # by line: the columns of the results
    places: dict[str, list[ms.Place]] = field(default_factory=dict)  # by line, of trends
    files: Sequence[tuple[str, Path]] = ()  # the cases the data can be of
    line: str = "production"
    variable: str = ""  # shown now
    place: ms.Place | None = None


@dataclass
class _Row:
    """The widgets of a column of the table."""

    use: QCheckBox
    name: QLineEdit
    variable: ElidingComboBox
    unit: ElidingComboBox
    where: QWidget  # the trend point, or the instant of a profile


class MeasuredDialog(QDialog):
    """``series`` once accepted; ``file``: of the case chosen. ``old``: the series to change."""

    def __init__(self, known: Known, old: ms.Series | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.known, self.old = known, old
        self.series: list[ms.Series] = []
        self.file: Path | None = known.files[0][1] if known.files else None
        self.table: ms.Table | None = None
        self.rows: list[_Row] = []
        self.setWindowTitle(tr("measured.edit" if old else "measured.add"))
        self.resize(820, 640)
        self.about = QLabel(tr("measured.about." + known.kind), wordWrap=True)
        self.open_btn = QPushButton(tr("measured.open"))
        self.open_btn.clicked.connect(self._open)
        self.text = QPlainTextEdit()
        self.text.setAccessibleName(tr("measured.table"))
        self.text.setPlaceholderText(tr("measured.placeholder." + known.kind))
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setMinimumHeight(130)
        self.first_unit = ElidingComboBox(self, chars=5)
        for unit in FIRST_UNITS[known.kind]:
            self.first_unit.addItem(units.label(unit), unit)
        self.zero = QLineEdit()
        self.zero.setToolTip(tr("measured.zero.tip"))
        self.line = ElidingComboBox(self)
        for line in ms.LINES:
            if known.variables.get(line):
                self.line.addItem(tr("xy." + line), line)
        self.case = ElidingComboBox(self, chars=20)
        for name, path in known.files:
            self.case.addItem(name, path)
        self.what = plain(QLabel(objectName="muted", wordWrap=True))
        self.columns = QTableWidget(0, 4)
        self.columns.verticalHeader().hide()
        self.columns.setHorizontalHeaderLabels([tr(k) for k in (
            "measured.col.name", "measured.col.variable", "measured.col.unit",
            "measured.col.place" if known.kind == ms.TREND else "measured.col.time")])
        self.columns.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.columns.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.said = IconLabel(wrap=True)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(tr("measured.save" if old else "measured.addThem"))
        self.ok.setProperty("role", "primary")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        self._lay_out()
        self._later = QTimer(self, singleShot=True, interval=250)
        self._later.timeout.connect(self.read)
        self.text.textChanged.connect(self._later.start)
        self.line.currentIndexChanged.connect(lambda _i: self._list_columns())
        self.first_unit.currentIndexChanged.connect(lambda _i: self._tell())
        self.zero.textChanged.connect(lambda _t: self._tell())
        self._start()

    def _lay_out(self) -> None:
        top = QHBoxLayout()
        top.addWidget(self.about, 1)
        top.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignTop)
        form = QFormLayout()
        first = QHBoxLayout()
        first.addWidget(self.first_unit)
        if self.known.kind == ms.TREND:
            label = QLabel(tr("measured.zero"))
            label.setBuddy(self.zero)
            first.addWidget(label)
            first.addWidget(self.zero, 1)
        else:
            self.zero.hide()
            first.addStretch(1)
        form.addRow(tr("measured.first." + self.known.kind), first)
        form.addRow(tr("measured.line"), self.line)
        if self.case.count() > 1:
            form.addRow(tr("measured.case"), self.case)
        else:
            self.case.setParent(self)
            self.case.hide()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)
        lay.addLayout(top)
        lay.addWidget(self.text, 1)
        lay.addLayout(form)
        lay.addWidget(self.what)
        lay.addWidget(self.columns, 1)
        lay.addWidget(self.said)
        lay.addWidget(self.box)

    def _start(self) -> None:
        shown = us.current().display_unit(*FIRST_HINT[self.known.kind]) or FIRST_HINT[self.known.kind][0]
        self.first_unit.setCurrentIndex(max(0, self.first_unit.findData(shown)))
        self.line.setCurrentIndex(max(0, self.line.findData(self.old.line if self.old else self.known.line)))
        if self.old is not None:
            self.text.setPlainText(ms.text_of(self.old))
            self._later.stop()
        self.read()

    # ---- the table

    def _open(self) -> None:
        file, _ = QFileDialog.getOpenFileName(self, tr("measured.open"), "",
                                              f"{tr('measured.files')} (*.csv *.txt *.tsv *.dat);;* (*)")
        if file:
            try:
                self.text.setPlainText(ms.decode(Path(file).read_bytes()))
            except OSError as e:
                self.said.set_message("error", str(e))
                return
            self._later.stop()
            self.read()

    def read(self) -> None:
        """The table in the text, and a row for each of its columns."""
        text, before = self.text.toPlainText(), self.table
        self.table, why = None, ""
        if text.strip():
            try:
                self.table = ms.read_table(text)
            except ms.BadTable as e:
                why = tr(str(e))
            except numbers.AmbiguousNumber as e:
                why = numbers.refusal(str(e))
        if why:
            self.said.set_message("error", why)
        else:
            self.said.clear()
        table = self.table
        if table is not None:
            unit = table.columns[0].unit
            if self.first_unit.findData(unit) >= 0:
                self.first_unit.setCurrentIndex(self.first_unit.findData(unit))
            self.first_unit.setEnabled(table.start is None)
            if table.start is not None and (before is None or before.start != table.start):
                self.zero.setText(table.start.strftime(DATE))
            elif table.start is None and (before is None or before.start is not None):
                self.zero.setText("0")
        if table is None or before is None or table.columns != before.columns:
            self._list_columns()
        self._tell()

    def _list_columns(self) -> None:
        line = self.line.currentData() or "production"
        variables = self.known.variables.get(line, [])
        titles = self.table.columns[1:] if self.table is not None else ()
        self.columns.setRowCount(len(titles))
        self.rows = []
        for r, column in enumerate(titles):
            old = self.old if r == 0 else None
            guessed = old.variable if old else ms.guess(column.title, column.unit, [(v, unit_in(v)) for v in variables])
            row = _Row(QCheckBox(), QLineEdit(old.name if old else column.title), ElidingComboBox(self.columns),
                       ElidingComboBox(self.columns, chars=5), self._where(line, column.title, old))
            row.use.setChecked(True)
            row.use.setToolTip(tr("measured.use"))
            row.variable.addItem(tr("measured.choose"), "")
            for v in variables:
                row.variable.addItem(v, v)
            alone = self.known.variable if len(titles) == 1 and self.known.variable in variables else ""
            row.variable.setCurrentIndex(max(0, row.variable.findData(guessed or alone)))
            wanted = old.unit if old else column.unit
            self._list_units(row, wanted)
            row.variable.currentIndexChanged.connect(lambda _i, row=row: self._list_units(row, row.unit.currentData()))
            row.use.toggled.connect(lambda _on: self._tell())
            name = QWidget()
            lay = QHBoxLayout(name)
            lay.setContentsMargins(6, 0, 0, 0)
            lay.addWidget(row.use)
            lay.addWidget(row.name, 1)
            for c, w in enumerate((name, row.variable, row.unit, row.where)):
                self.columns.setCellWidget(r, c, w)
            for key, w in (("name", row.name), ("variable", row.variable), ("unit", row.unit),
                           ("place" if self.known.kind == ms.TREND else "time", row.where)):
                w.setAccessibleName(f"{tr('measured.col.' + key)} · {column.title}")
            self.columns.setRowHeight(r, 38)
            self.rows.append(row)

    def _where(self, line: str, title: str, old: ms.Series | None) -> QWidget:
        if self.known.kind == ms.PROFILE:
            field_ = QLineEdit(us.display_text(old.time, "s", "tempo") if old and old.time is not None else "")
            field_.setPlaceholderText(tr("measured.anyTime"))
            return field_
        combo = ElidingComboBox(self.columns)
        places = self.known.places.get(line, [])
        for place in places:
            length = us.measure(place.length, "m", "comprimentoMedido", 1) if place.length is not None else "—"
            combo.addItem(f"{place.label} · {length}", place)
        wanted = old.place if old else None
        text = dat.fold(title)
        named = max((p for p in places if p.label and dat.fold(p.label) in text), key=lambda p: len(p.label), default=None)
        wanted = wanted or named or self.known.place
        combo.setCurrentIndex(places.index(wanted) if wanted in places else 0)
        return combo

    def _list_units(self, row: _Row, wanted: str | None) -> None:
        name = row.variable.currentData()
        own = unit_in(name) if name else ""
        row.unit.clear()
        for unit in units.choices(own):
            row.unit.addItem(units.label(unit), unit)
        row.unit.setEnabled(row.unit.count() > 1)
        first = wanted if wanted and row.unit.findData(wanted) >= 0 else us.current().display_unit(own, name or "") or own
        row.unit.setCurrentIndex(row.unit.findData(first))
        self._tell()

    # ---- what it says

    def _zero(self) -> float | None:
        """The instant 0 of the simulation in the unit of the first column; None when what is typed is none."""
        if self.known.kind == ms.PROFILE:
            return 0.0
        text = self.zero.text().strip()
        if self.table is not None and self.table.start is not None:
            date = ms.parse_date(text)
            return None if date is None else (date - self.table.start).total_seconds()
        value = us.parse(text)[0] if text else "0"
        try:
            found = float(value)
        except ValueError:
            return None
        return found if math.isfinite(found) else None

    def _unit(self) -> str:
        return "s" if self.table is not None and self.table.start is not None else str(self.first_unit.currentData())

    def _tell(self) -> None:
        table, zero = self.table, self._zero()
        self.ok.setEnabled(table is not None)
        if table is None:
            self.what.setText("")
            return
        if zero is None:
            self.what.setText(tr("measured.bad.zero"))
            return
        ends = [units.convert(row[0] - zero, self._unit(), FIRST_HINT[self.known.kind][0])
                for row in (table.rows[0], table.rows[-1])]
        text = tr("measured.read", rows=len(table.rows), start=us.measure(ends[0], *FIRST_HINT[self.known.kind]),
                  end=us.measure(ends[1], *FIRST_HINT[self.known.kind]))
        if table.start is not None and table.end is not None:
            text += " " + tr("measured.dates", start=table.start.strftime(DATE), end=table.end.strftime(DATE))
        if table.unread:
            text += " " + tr("measured.unread", count=table.unread)
        self.what.setText(text)

    def _made(self) -> list[ms.Series] | str:
        """The series asked for, or why there are none."""
        zero = self._zero()
        if self.table is None or zero is None:
            return tr("measured.bad.zero")
        out = []
        for c, row in enumerate(self.rows, start=1):
            if not row.use.isChecked():
                continue
            name = row.name.text().strip() or self.table.columns[c].title
            if not row.variable.currentData():
                return tr("measured.bad.variable", name=name)
            points = ms.points_of(self.table, c, self._unit(), zero)
            if not points:
                return tr("measured.bad.points", name=name)
            series = ms.Series(name, self.known.kind, self.line.currentData(), row.variable.currentData(),
                               row.unit.currentData() or "", points, shown=self.old.shown if self.old else True)
            if isinstance(row.where, ElidingComboBox):
                series = replace(series, place=row.where.currentData())
            elif isinstance(row.where, QLineEdit) and (typed := row.where.text().strip()):
                try:
                    at = us.engine_number(typed, "s", "tempo")
                except us.UnitError:
                    at = None
                if at is None:
                    return tr("measured.bad.time", name=name)
                series = replace(series, time=float(at))
            out.append(series)
        return out or tr("measured.bad.none")

    def accept(self) -> None:
        if self._later.isActive():  # typed just now
            self._later.stop()
            self.read()
        made = self._made()
        if isinstance(made, str):
            self.said.set_message("error", made)
            return
        self.series, self.file = made, self.case.currentData() or self.file
        super().accept()
