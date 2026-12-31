"""*Modelo › Comparar modelos…*: what changed from one model to another (``core/model_diff.py``) and, under it, what that did
to the results of their last runs (``core/case_diff.py``).

A window of its own, so the models can be looked at beside it: a double click on a change opens the model there. A model
that is open is compared as it is in its tab, saved or not.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..app.services import FILE, services
from ..core import case_diff, case_model, dat, network, units
from ..core import model_diff as md
from ..core import results as results_mod
from ..core import schema as schema_mod
from ..core import unit_system as us
from ..core.i18n import tr
from . import tasks
from .calculated import DIFFERENCE
from .components.icon_label import IconLabel
from .components.search_field import SearchField
from .live import Retranslatable, UnitAware, say
from .table_tools import TableTools
from .widgets import ElidingComboBox, PaneSplitter, Panel, icon_button

if TYPE_CHECKING:
    from .shell.host import Window

SIDES = ("a", "b")
CHANGES = ("section", "item", "property", "a", "b")
RESULTS = ("variable", "where", "unit", "a", "b", "difference", "relative")


@dataclass
class Side:
    """A model as it is compared, and its last results."""

    path: Path
    model: dict[str, Any] | None = None
    network: bool = False
    changed: bool = False  # after the run whose results these are
    found: list[case_diff.Quantity] = field(default_factory=list)
    problem: str = ""


def read_side(path: Path, model: dict[str, Any] | None, folder: Path | None, dirty: bool) -> Side:
    """For a worker. ``model``: of the tab with it open; else the file's."""
    side = Side(path, model)
    if model is None:
        try:
            side.model = case_model.parse_model(path.read_bytes())
        except OSError as e:
            side.problem = str(e)
            return side
        if side.model is None:
            side.problem = tr("compare.bad", path=path)
            return side
    side.network = network.is_network(side.model)
    case = case_diff.case_of(folder) if folder is not None and not side.network else None
    if case is not None and folder is not None:
        try:
            side.found = case_diff.quantities(case)
            side.changed = dirty or case_model.load(folder, path).changed
        except OSError as e:
            side.problem = str(e)
    return side


class CompareModels(Retranslatable, UnitAware, QDialog):
    def __init__(self, window: Window, first: Path | None = None, second: Path | None = None):
        super().__init__(window)
        self.window_ = window
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1000, 700)
        self.sides: dict[str, Side] = {}
        self.changes: list[md.Change] = []
        self.rows: list[case_diff.Row] = []
        self._request = 0
        self.combos = {side: ElidingComboBox(self, chars=20) for side in SIDES}
        self.labels = {side: QLabel() for side in SIDES}
        self.swap_btn = icon_button("swap", key="compare.swap")
        self.swap_btn.clicked.connect(self.swap)
        self.said = IconLabel(wrap=True)
        self.count = QLabel(objectName="muted")
        self.filter = SearchField()
        self.filter.textChanged.connect(lambda _t: self._filter())
        self.csv_btn = say(QPushButton(), setText="results.csv")
        self.csv_btn.clicked.connect(self.save_csv)
        self.changes_table = self._table(CHANGES, "compare.changes")
        self.changes_table.itemDoubleClicked.connect(lambda item: self.open_change(item.row()))
        self.results_table = self._table(RESULTS, "compare.results")
        self.results_note = QLabel(objectName="muted", wordWrap=True)
        self._lay_out()
        self._fill_combos(first, second)
        for combo in self.combos.values():
            combo.activated.connect(lambda _i: self.read())
        self.retranslate()
        self.read()

    def _table(self, columns: Sequence[str], key: str) -> QTableWidget:
        table = QTableWidget(0, len(columns))
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        TableTools(table, key, dynamic=True, fit=True)
        return table

    def _lay_out(self) -> None:
        top = QGridLayout()
        top.setColumnStretch(1, 1)
        for r, side in enumerate(SIDES):
            browse = icon_button("open-folder", key="compare.browse")
            browse.clicked.connect(lambda _on=False, side=side: self._browse(side))
            self.labels[side].setBuddy(self.combos[side])
            top.addWidget(self.labels[side], r, 0)
            top.addWidget(self.combos[side], r, 1)
            top.addWidget(browse, r, 2)
        top.addWidget(self.swap_btn, 0, 3, 2, 1)
        bar = QHBoxLayout()
        bar.addWidget(self.count, 1)
        bar.addWidget(self.filter)
        bar.addWidget(self.csv_btn)
        self.changes_panel, self.results_panel = Panel(""), Panel("")
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addLayout(bar)
        lay.addWidget(self.changes_table, 1)
        self.changes_panel.body_layout.addWidget(body)
        under = QWidget()
        lay = QVBoxLayout(under)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.results_note)
        lay.addWidget(self.results_table, 1)
        self.results_panel.body_layout.addWidget(under)
        self.split = PaneSplitter(Qt.Orientation.Vertical)
        self.split.add_pane("changes", self.changes_panel, 1, scroll=False)
        self.split.add_pane("results", self.results_panel, 1, scroll=False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        lay.addLayout(top)
        lay.addWidget(self.said)
        lay.addWidget(self.split, 1)

    # ---- the models

    def _tab(self, path: Path) -> Any:
        found = self.window_.workspace.find_tab(path)
        return found[1] if found is not None else None

    def _fill_combos(self, first: Path | None, second: Path | None) -> None:
        paths = [t.path for t in self.window_.documents.all_tabs() if t.path is not None]
        paths = list(dict.fromkeys(p for p in (first, second, *paths) if p is not None))
        for combo in self.combos.values():
            for path in paths:
                self._add(combo, path)
        first = first or (paths[0] if paths else None)
        second = second or next((p for p in paths if p != first), None)
        for side, path in zip(SIDES, (first, second)):
            self.combos[side].setCurrentIndex(self.combos[side].findData(str(path)) if path is not None else -1)

    def _add(self, combo: ElidingComboBox, path: Path) -> int:
        i = combo.findData(str(path))
        if i < 0:
            combo.addItem(f"{path.name} · {path.parent}", str(path))
            i = combo.count() - 1
        return i

    def _browse(self, side: str) -> None:
        start = self.combos[side].currentData() or self.combos["a"].currentData() or ""
        file, _ = QFileDialog.getOpenFileName(self, tr("compare.browse"), str(Path(start).parent) if start else "",
                                              f"{tr('compare.files')} (*.mr3 *.json);;* (*)")
        if file:
            for combo in self.combos.values():
                self._add(combo, Path(file))
            self.combos[side].setCurrentIndex(self.combos[side].findData(str(Path(file))))
            self.read()

    def swap(self) -> None:
        a, b = (self.combos[side].currentIndex() for side in SIDES)
        self.combos["a"].setCurrentIndex(b)
        self.combos["b"].setCurrentIndex(a)
        self.read()

    def _reader(self, path: Path) -> Callable[[], Side]:
        """What a worker reads of the model at ``path``: taken from its tab here, when it has one."""
        tab, svc = self._tab(path), services()
        model, dirty, folder = None, False, None
        if tab is not None:
            tab.docs.flush()
            model, dirty, folder = copy.deepcopy(tab.docs.model), tab.is_dirty_now(), tab.runs.result_folder()
        if folder is None:
            job = svc.jobs.latest_for(path, None)
            folder = Path(job.output) if job is not None else results_mod.output_base(path, svc.settings.outputDirectory)
        return lambda: read_side(path, model if isinstance(model, dict) else None, folder, dirty)

    def read(self) -> None:
        self._request += 1
        request = self._request
        paths = [self.combos[side].currentData() for side in SIDES]
        self.sides, self.changes, self.rows = {}, [], []
        if not all(paths):
            self._show()
            return
        readers = [self._reader(Path(p)) for p in paths]

        def work() -> tuple[Side, Side, list[md.Change], list[case_diff.Row]]:
            a, b = (read() for read in readers)
            schema = schema_mod.for_language("pt") if not a.network and not b.network else None
            whole = a.model is not None and b.model is not None
            return a, b, md.compare(a.model, b.model, schema) if whole else [], \
                case_diff.compare(a.found, b.found) if a.found and b.found else []

        def done(found: tuple[Side, Side, list[md.Change], list[case_diff.Row]]) -> None:
            if request == self._request:
                self.sides = {"a": found[0], "b": found[1]}
                self.changes, self.rows = found[2], found[3]
                self._show()

        tasks.run(work, done, lambda e: self.said.set_message("error", str(e)), owner=self)

    # ---- the tables

    def _show(self) -> None:
        a, b = self.sides.get("a"), self.sides.get("b")
        problems = [s.problem for s in self.sides.values() if s.problem]
        if problems:
            self.said.set_message("error", " ".join(problems))
        elif a is None or b is None:
            self.said.set_message("info", tr("compare.choose"))
        else:
            self.said.clear()
        same = a is not None and b is not None and not problems and not self.changes
        self.count.setText(tr("compare.same") if same else tr("compare.count", count=len(self.changes))
                           if self.changes else "")
        names = [s.path.stem if s is not None else tr("compare.side." + side) for side, s in zip(SIDES, (a, b))]
        self._fill(self.changes_table, [tr("compare.col." + c) for c in CHANGES[:3]] + names,
                   [self._change(c) for c in self.changes])
        self._fill(self.results_table, [tr("compare.col." + c) for c in RESULTS[:3]] + names
                   + [tr("compare.col." + c) for c in RESULTS[5:]], [self._result(r) for r in self.rows])
        self.results_note.setText(self._note(a, b))
        self.results_note.setVisible(bool(self.results_note.text()))
        self.csv_btn.setEnabled(bool(self.changes or self.rows))
        self._filter()

    def _note(self, a: Side | None, b: Side | None) -> str:
        if a is None or b is None:
            return ""
        if a.network or b.network:
            return tr("compare.noNetwork")
        without = [s.path.name for s in (a, b) if not s.found]
        if without:
            return tr("compare.noResults", names=", ".join(without))
        old = [s.path.name for s in (a, b) if s.changed]
        notes = [tr("compare.changedAfter", names=", ".join(old))] if old else []
        ends = [{q.time for q in s.found if q.time is not None} for s in (a, b)]
        if any(ends):
            last = [us.measure(max(e), "s", "tempo", 1) if e else "—" for e in ends]
            notes.append(tr("compare.last", a=last[0], b=last[1]))
        return " ".join(notes)

    @staticmethod
    def _fill(table: QTableWidget, titles: list[str], rows: list[list[tuple[str, str]]]) -> None:
        table.setHorizontalHeaderLabels(titles)
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, (text, tip) in enumerate(row):
                item = QTableWidgetItem(text)
                item.setToolTip(tip or text)
                if c >= 3 and text[:1] in "+-0123456789." and len(text) < 20:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                table.setItem(r, c, item)

    def _change(self, change: md.Change) -> list[tuple[str, str]]:
        schema = schema_mod.for_language("pt")
        help_ = schema.help(change.pointer_b) if schema is not None else None
        unit = help_.unit or "" if help_ is not None else ""
        key = change.key.rsplit(".", 1)[-1]
        name = change.key if change.where else change.key or change.section
        if change.kind == md.ORDER:
            name = tr("compare.order")
        elif not change.key and change.where:
            name = tr("compare.wholeItem")
        description = help_.description or "" if help_ is not None else ""
        out = [(change.section, ""), (" › ".join(change.where), ""),
               (us.titled(name, unit, key) if unit else name, description)]
        return [*out, *(self._value(value, unit, key, change.default == side) for side, value in
                        zip(SIDES, (change.a, change.b)))]

    @staticmethod
    def _value(value: Any, unit: str, key: str, default: bool) -> tuple[str, str]:
        if value is None:
            return "—", tr("compare.none")
        text = us.display_text(value, unit, key)
        if isinstance(value, dict):
            return tr("compare.whole", count=len(value)), text[:2000]
        return tr("compare.default", value=text) if default else text, text[:2000]

    @staticmethod
    def _result(row: case_diff.Row) -> list[tuple[str, str]]:
        q = row.of
        name = q.name if not q.line else f"{q.name} · {tr('xy.' + q.line)}"
        shown = us.current().shown(q.unit, q.name) if q.unit and q.unit != "-" else ""

        def text(value: float | None, difference: bool = False) -> tuple[str, str]:
            if value is None:
                return "—", ""
            if difference:
                to = us.current().display_unit(q.unit, DIFFERENCE) or q.unit
                return f"{value * units.transform(q.unit, to, difference=True)[0]:+.5g}", ""
            return f"{float(us.display_value(value, q.unit, q.name)):.6g}", ""

        return [(name, ""), (q.where or tr("compare.steady"), ""), (shown, ""), text(row.a.value if row.a else None),
                text(row.b.value if row.b else None), text(row.difference, True),
                (f"{row.relative:+.2%}" if row.relative is not None else "—", "")]

    def _filter(self) -> None:
        words = self.filter.text().casefold().split()
        table = self.changes_table
        for r in range(table.rowCount()):
            cells = [table.item(r, c) for c in range(table.columnCount())]
            text = " ".join(i.text() for i in cells if i is not None).casefold()
            table.setRowHidden(r, not all(w in text for w in words))

    # ---- what is done with them

    def open_change(self, row: int) -> None:
        """The place of a change, in the model that has it: the second one, unless it was taken out there."""
        if not 0 <= row < len(self.changes):
            return
        change = self.changes[row]
        side, pointer = ("a", change.pointer_a) if change.kind == md.REMOVED else ("b", change.pointer_b)
        tab = self.window_.open_path(self.sides[side].path)
        doc = tab.docs.doc if tab is not None else None
        if tab is not None and doc is not None:
            self.window_.show_page("models")
            while pointer and doc.node(tab.docs.doc_pointer(pointer)) is None:  # only the default there
                pointer = pointer.rpartition("/")[0]
            tab.docs.select(pointer)

    def save_csv(self) -> None:
        a = self.combos["a"].currentData()
        path, _ = QFileDialog.getSaveFileName(self, tr("results.csv"), str(Path(a).with_suffix("")) + "-comparison.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        rows: list[list[str]] = []
        for table in (self.changes_table, self.results_table):
            if rows:
                rows.append([])
            header = [table.horizontalHeaderItem(c) for c in range(table.columnCount())]
            rows.append([i.text() if i is not None else "" for i in header])
            for r in range(table.rowCount()):
                cells = [table.item(r, c) for c in range(table.columnCount())]
                rows.append([i.text() if i is not None else "" for i in cells])
        try:
            dat.write_csv(path, rows)
        except OSError as e:
            services().problem.emit(FILE, str(e))

    # ---- live

    def apply_units(self) -> None:
        self._show()

    def retranslate(self) -> None:
        self.setWindowTitle(tr("compare.title"))
        for side in SIDES:
            self.labels[side].setText(tr("compare.side." + side))
            self.combos[side].setAccessibleName(tr("compare.side." + side))
        self.changes_panel.set_title(tr("compare.changes"))
        self.results_panel.set_title(tr("compare.results"))
        self.changes_table.setAccessibleName(tr("compare.changes"))
        self.results_table.setAccessibleName(tr("compare.results"))
        self.filter.set_placeholder(tr("compare.filter"))
        self.split.refresh_labels()
        self._show()
