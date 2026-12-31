"""Modelos › Saída: what a run writes (rules in ``core/output.py``), in two panes.

* **Perfis**: the instants of the profiles (``perfilProducao.tempo`` and ``perfilServico.tempo``) from a
  sampling plan, rows of *from* and *every*, so the rate can change over time (600 s proposed for a
  transient model without one), previewed and written to one or both; below, the variables of each
  line as check lists with a filter and *Todas* / *Nenhuma*.
* **Tendências**: the trend points of ``tendP`` or ``tendS`` in a table (active, label, measured length,
  dt, edited in place), *Adicionar ponto*, *Distribuir pontos…* (N points evenly along the line, copying
  the selected point's variables) and *Remover*; the check list beside it sets the variables of every
  selected point at once.

Times and lengths are shown and typed in the units of Preferências (``core.unit_system``); the model keeps the
engine's. Every change is one ``set_values`` (one undo step).
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, UnitAware
from ...core import jsonpointer as jp
from ...core import numbers
from ...core import output as out
from ...core import schema as schema_mod
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.model import finite
from ...core.restart import saved_instants
from ...core.steady import set_changes
from ..cell_paste import CellPaste
from ..components.search_field import SearchField
from ..components.segmented import SegmentedControl
from ..widgets import LazyRefresh, Panel, PaneSplitter, plain_tip
from .steady_view import model_of, typed_number, write

KEY_ROLE = Qt.ItemDataRole.UserRole
TIME = ("s", "tempo")  # the engine's unit of the instants and intervals, and their name
LENGTH = ("m", "comprimentoMedido")


def schema_variables(pointer: str) -> list[str]:
    """The boolean keys the Portuguese schema gives the output object at ``pointer``."""
    index = schema_mod.for_language("pt")
    if index is None:
        return []
    names = index.property_names(pointer)
    types = {n: (index.subschema(jp.child(pointer, n)) or {}).get("type") for n in names}
    return out.variable_keys(names, types)


def short(text: str | None) -> str:
    if not text:
        return ""
    first = text.split(". ")[0].strip()
    return first if len(first) <= 90 else first[:89] + "…"


class VariableList(Retranslatable, QWidget):
    """Check list of output variables: filter, Todas / Nenhuma, the count; ``toggled(keys, on)``."""

    toggled = Signal(list, bool)

    def __init__(self, docs, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.title_key = docs, title
        self.base = ""  # a pointer whose schema describes the variables (tooltips)
        self.title = QLabel(objectName="sectionTitle")
        self.filter = SearchField()
        self.filter.textChanged.connect(self._filter)
        self.list = QListWidget()
        self.list.itemChanged.connect(self._changed)
        self.all_btn, self.none_btn = QPushButton(), QPushButton()
        self.all_btn.clicked.connect(lambda: self._all(True))
        self.none_btn.clicked.connect(lambda: self._all(False))
        self.count = QLabel(objectName="muted")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.title)
        lay.addWidget(self.filter)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.count, 1)
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        lay.addLayout(row)
        self.retranslate()

    def set_variables(self, keys: list[str], checked: set[str], base: str) -> None:
        self.base = base
        self.list.blockSignals(True)
        if [self.list.item(i).data(KEY_ROLE) for i in range(self.list.count())] != keys:
            self.list.clear()
            for k in keys:
                item = QListWidgetItem()
                item.setData(KEY_ROLE, k)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.list.addItem(item)
            self._label_items()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setCheckState(Qt.CheckState.Checked if item.data(KEY_ROLE) in checked else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._filter(self.filter.text())
        self._count()

    def _label_items(self) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            key = item.data(KEY_ROLE)
            help_ = self.docs.help_for(jp.child(self.base, key)) if self.base else None
            desc = short(help_.description if help_ is not None else None)
            item.setText(f"{key} — {desc}" if desc else key)
            item.setToolTip(help_.description if help_ is not None and help_.description else key)

    def checked(self) -> set[str]:
        return {self.list.item(i).data(KEY_ROLE) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked}

    def _changed(self, item: QListWidgetItem) -> None:
        self._count()
        self.toggled.emit([item.data(KEY_ROLE)], item.checkState() == Qt.CheckState.Checked)

    def _all(self, on: bool) -> None:
        keys = [self.list.item(i).data(KEY_ROLE) for i in range(self.list.count()) if not self.list.item(i).isHidden()]
        if keys:
            self.toggled.emit(keys, on)

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(text) and text not in item.text().lower())

    def _count(self) -> None:
        self.count.setText(tr("out.vars.count", checked=len(self.checked()), total=self.list.count()))

    def retranslate(self) -> None:
        self.title.setText(tr(self.title_key))
        self.filter.set_placeholder(tr("out.vars.filter"))
        self.all_btn.setText(tr("out.vars.all"))
        self.none_btn.setText(tr("out.vars.none"))
        self.all_btn.setToolTip(tr("out.vars.all.tip"))
        self._label_items()
        self._count()


class PlanTable(UnitAware, QTableWidget):
    """From × every, in the unit of time shown; one empty row at the end for the next one."""

    refused = Signal(str)  # why a text typed is no time

    def __init__(self, parent: QWidget | None = None):
        super().__init__(0, 2, parent)
        self.units = us.current()  # the units the cells are written in
        self.verticalHeader().setDefaultSectionSize(26)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setMaximumHeight(170)
        self.itemChanged.connect(self._grow)
        CellPaste(self)

    def set_plan(self, plan: list[tuple[float, float]]) -> None:
        self.units = us.current()
        self.blockSignals(True)
        self.setRowCount(0)
        for row in plan:
            self._append(*row)
        self._append()
        self.blockSignals(False)

    def _append(self, *seconds: float) -> None:
        r = self.rowCount()
        self.insertRow(r)
        for c in range(2):
            item = QTableWidgetItem()
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if seconds:
                self._write(item, seconds[c])
            self.setItem(r, c, item)

    def _write(self, item: QTableWidgetItem, seconds: float) -> None:
        item.setData(KEY_ROLE, seconds)  # while its text stays, this is the cell's value (no rounding back)
        item.setText(us.display_text(seconds, *TIME))

    def seconds(self, item: QTableWidgetItem | None) -> float | None:
        """The engine's value of a cell, typed in the unit shown or with its own (``2 h``); None for no number."""
        text = item.text().strip() if item is not None else ""
        kept = item.data(KEY_ROLE) if item is not None else None
        if kept is not None and text == us.display_text(kept, *TIME, system=self.units):
            return float(kept)
        value = us.engine_number(text, *TIME, system=self.units)
        return None if value is None else float(value)

    def apply_units(self) -> None:
        """The same instants in the unit shown now; what is not a number stays as typed."""
        cells = [i for r in range(self.rowCount()) for c in (0, 1) if (i := self.item(r, c)) is not None]
        values = []
        for item in cells:
            try:
                values.append(self.seconds(item))
            except us.UnitError:
                values.append(None)
        self.units = us.current()
        self.blockSignals(True)
        for item, value in zip(cells, values):
            if value is not None:
                self._write(item, value)
        self.blockSignals(False)

    def _grow(self, item: QTableWidgetItem) -> None:
        try:
            if self.seconds(item) is None and item.text().strip():
                self.refused.emit(numbers.refusal(item.text()))
        except us.UnitError as e:
            self.refused.emit(tr("units.err.typed", unit=str(e), expected=us.current().shown(*TIME)))
        last = self.rowCount() - 1
        cells = [self.item(last, c) for c in (0, 1)] if last >= 0 else []
        if last < 0 or any(i is not None and i.text().strip() for i in cells):
            self.blockSignals(True)
            self._append()
            self.blockSignals(False)

    def plan(self) -> list[tuple[float, float]]:
        """The rows with an interval, in the engine's seconds."""
        rows = []
        for r in range(self.rowCount()):
            try:
                start, every = self.seconds(self.item(r, 0)), self.seconds(self.item(r, 1))
            except us.UnitError:  # told when it was typed
                continue
            if every is not None and every > 0:
                rows.append((start or 0.0, every))
        return rows


class SavedStates(Retranslatable, UnitAware, QWidget):
    """The instants at which the run saves its state (``tempo.gravaMomento``), to go on from later."""

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.label = QLabel(objectName="muted")
        self.line = QLineEdit()
        self.line.editingFinished.connect(self._typed)
        self.label.setBuddy(self.line)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.label)
        lay.addWidget(self.line, 1)
        self.retranslate()

    def _instants(self) -> list[float]:
        return saved_instants(model_of(self.docs))

    def apply_units(self) -> None:
        self.line.setText(us.display_text(self._instants(), *TIME).strip("[]"))
        self.label.setText(us.titled(tr("out.states"), *TIME))

    def _typed(self) -> None:
        text = self.line.text().strip()
        try:
            found = json.loads(f"[{us.engine_text(text, *TIME, previous=self._instants()).strip('[]')}]")
        except (ValueError, us.UnitError):
            found = [None]
        if not all(finite(t) and t > 0 for t in found):
            self.docs.error.emit(numbers.refusal(text))
        elif sorted(found) != self._instants():
            write(self.docs, set_changes(model_of(self.docs), "/tempo/gravaMomento", sorted(set(found))))
        self.apply_units()

    def retranslate(self) -> None:
        self.line.setAccessibleName(tr("out.states"))
        self.line.setToolTip(tr("out.states.tip"))
        self.line.setPlaceholderText(tr("out.states.hint"))
        self.apply_units()


class ProfilesPane(Retranslatable, UnitAware, Panel):
    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(tr("out.profiles"), parent)
        self.docs = docs
        self.plan = PlanTable()
        self.plan.itemChanged.connect(lambda _i: self.preview_times())
        self.plan.refused.connect(docs.error.emit)
        self.plan_label, self.final_label = QLabel(objectName="sectionTitle"), QLabel(objectName="muted")
        self.preview = QLabel(objectName="muted", wordWrap=True)
        self.to_prod, self.to_serv = QCheckBox(), QCheckBox()
        self.to_prod.setChecked(True)
        self.to_serv.setChecked(True)
        self.generate_btn = QPushButton()
        self.generate_btn.clicked.connect(self.generate)
        self.note = QLabel(objectName="muted", wordWrap=True)
        self.prod_vars = VariableList(docs, "out.profiles.production")
        self.serv_vars = VariableList(docs, "out.profiles.service")
        self.prod_vars.toggled.connect(lambda keys, on: self._flags("production", keys, on))
        self.serv_vars.toggled.connect(lambda keys, on: self._flags("service", keys, on))
        self._planned_for: object = None  # the document the plan was read from
        lay = QVBoxLayout()
        lay.setContentsMargins(12, 4, 12, 12)
        lay.setSpacing(6)
        lay.addWidget(self.plan_label)
        lay.addWidget(self.note)
        lay.addWidget(self.plan)
        lay.addWidget(self.final_label)
        lay.addWidget(self.preview)
        row = QHBoxLayout()
        row.addWidget(self.to_prod)
        row.addWidget(self.to_serv)
        row.addStretch(1)
        row.addWidget(self.generate_btn)
        lay.addLayout(row)
        self.states = SavedStates(docs)
        lay.addWidget(self.states)
        lists = QHBoxLayout()
        lists.addWidget(self.prod_vars, 1)
        lists.addWidget(self.serv_vars, 1)
        lay.addLayout(lists, 1)
        self.body_layout.addLayout(lay)
        self.retranslate()

    def refresh(self, model: dict[str, Any]) -> None:
        doc = self.docs.doc
        if doc is not self._planned_for:  # a new document: its plan (the 600 s proposal when it has none)
            self._planned_for = doc
            self.plan.set_plan(out.default_plan(model))
        transient = out.is_transient(model)
        self.states.setVisible(transient)
        self.states.apply_units()
        self.note.setText(tr("out.profiles.note" if transient else "out.profiles.steady"))
        final = out.final_time(model)
        self.final_label.setText(tr("out.profiles.final",
                                    final=us.measure(final, *TIME) if final is not None else "—"))
        service = model.get("configuracaoInicial", {}).get("linhaGas") is True if isinstance(
            model.get("configuracaoInicial"), dict) else False
        self.to_serv.setEnabled(service)
        self.serv_vars.setEnabled(service)
        for line, vl in (("production", self.prod_vars), ("service", self.serv_vars)):
            base = jp.join([out.PROFILES[line]])
            vl.set_variables(schema_variables(base), {k for k, v in out.flags(model, base).items() if v}, base)
        self.preview_times()

    def times(self) -> list[float]:
        model = model_of(self.docs)
        final = out.final_time(model) if model is not None else None
        return out.profile_times(self.plan.plan(), final) if final is not None else []

    def preview_times(self) -> None:
        try:
            times = self.times()
        except out.TooManyInstants as e:
            self.preview.setText(tr("out.profiles.tooMany", count=f"{e.count:,}".replace(",", " "),
                                    limit=f"{out.MAX_INSTANTS:,}".replace(",", " ")))
            self.generate_btn.setEnabled(False)
            return
        if not times:
            self.preview.setText(tr("out.profiles.noFinal"))
        else:
            shown = ", ".join(us.display_text(t, *TIME) for t in times[:8])
            if len(times) > 8:
                shown += " … " + us.display_text(times[-1], *TIME)
            self.preview.setText(tr("out.profiles.preview", count=len(times),
                                    times=f"{shown} {us.current().shown(*TIME)}"))
        self.generate_btn.setEnabled(bool(times))

    def generate(self) -> bool:
        model = model_of(self.docs)
        try:
            times = self.times()
        except out.TooManyInstants:  # ``preview_times`` says so
            return False
        which = [w for w, box in (("production", self.to_prod), ("service", self.to_serv))
                 if box.isChecked() and box.isEnabled()]
        if model is None or not times or not which:
            return False
        changes = out.times_changes(model, which, times)
        if not changes:
            QMessageBox.information(self, tr("out.profiles.generate"), tr("out.nothing"))
            return False
        names = ", ".join(out.PROFILES[w] for w in which)
        if QMessageBox.question(self, tr("out.profiles.generate"),
                                tr("out.profiles.confirm", count=len(times), targets=names)) \
                != QMessageBox.StandardButton.Yes:
            return False
        return write(self.docs, changes)

    def _flags(self, line: str, keys: list[str], on: bool) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, out.flags_changes(model, jp.join([out.PROFILES[line]]), keys, on))

    def apply_units(self) -> None:
        self.retranslate()  # the header; the view refreshes the rest

    def retranslate(self) -> None:
        self.title.setText(tr("out.profiles"))
        self.plan_label.setText(tr("out.profiles.plan"))
        self.plan.setHorizontalHeaderLabels([us.titled(tr(k), *TIME) for k in ("out.plan.from", "out.plan.every")])
        self.to_prod.setText("perfilProducao")
        self.to_serv.setText("perfilServico")
        self.generate_btn.setText(tr("out.profiles.generate"))


class TrendsPane(Retranslatable, UnitAware, Panel):
    COLUMNS = ("active", "label", "length", "dt", "vars")
    UNITS = {"length": LENGTH, "dt": ("s", "dt")}  # column -> its engine unit, and its key

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(tr("out.trends"), parent)
        self.docs = docs
        self.line = SegmentedControl([("production", "tendP"), ("service", "tendS")], "production",
                                     accessible=tr("out.trends"))
        self.line.changed.connect(lambda _k: self.refresh_now())
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(lambda item: self._put([(item, item.text())]))
        CellPaste(self.table, self._put)
        self.table.itemSelectionChanged.connect(self._selected)
        self.vars = VariableList(docs, "out.trends.vars")
        self.vars.toggled.connect(self._flags)
        self.add_btn, self.spread_btn, self.remove_btn = QPushButton(), QPushButton(), QPushButton()
        self.add_btn.clicked.connect(self.add_point)
        self.spread_btn.clicked.connect(self.spread)
        self.remove_btn.clicked.connect(self.remove)
        self.length_label = QLabel(objectName="muted")
        self.points: list[out.TrendPoint] = []
        left = QVBoxLayout()
        left.addWidget(self.line, 0, Qt.AlignmentFlag.AlignLeft)
        left.addWidget(self.table, 1)
        left.addWidget(self.length_label)
        buttons = QHBoxLayout()
        for b in (self.add_btn, self.spread_btn, self.remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        left.addLayout(buttons)
        body = QHBoxLayout()
        body.setContentsMargins(12, 4, 12, 12)
        body.addLayout(left, 3)
        body.addWidget(self.vars, 2)
        self.body_layout.addLayout(body)
        self.retranslate()

    def which(self) -> str:
        return self.line.value() or "production"

    def refresh_now(self) -> None:
        model = model_of(self.docs)
        if model is not None:
            self.refresh(model)

    def refresh(self, model: dict[str, Any]) -> None:
        line = self.which()
        selected = self.selected_indexes()
        self.points = out.trend_points(model, line)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.points))
        for r, p in enumerate(self.points):
            active = QTableWidgetItem()
            active.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            active.setCheckState(Qt.CheckState.Checked if p.active else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, active)
            texts = (p.label, us.display_text(out.tidy(p.length), *LENGTH) if p.length is not None else "",
                     us.display_text(out.tidy(p.dt), *self.UNITS["dt"]) if p.dt is not None else "",
                     str(len(p.variables)))
            for c, text in enumerate(texts, 1):
                item = QTableWidgetItem(text)
                if c == 4:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(plain_tip(", ".join(p.variables)))
                if c in (2, 3, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)
        sel = self.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for r in selected:  # the selection survives the refresh after an edit
            if r < self.table.rowCount():
                sel.select(self.table.model().index(r, 0), flags)
        length = out.line_length(model, line)
        self.length_label.setText(tr("out.trends.length", length=us.measure(length, *LENGTH)))
        self._selected()

    def selected_indexes(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    def _selected(self) -> None:
        rows = [self.points[r] for r in self.selected_indexes() if r < len(self.points)]
        base = jp.join([out.TRENDS[self.which()], 0])
        keys = schema_variables(base)
        common = set.intersection(*(set(p.variables) for p in rows)) if rows else set()
        self.vars.set_variables(keys, common, base)
        self.vars.setEnabled(bool(rows))
        self.remove_btn.setEnabled(bool(rows))

    def _put(self, cells: list[tuple[QTableWidgetItem, str]]) -> None:
        """The points with ``cells`` as typed or pasted, as one undo step; a refused one leaves all as they were."""
        model = model_of(self.docs)
        if model is None or any(item.row() >= len(self.points) for item, _text in cells):
            return
        changes: list[tuple[str, Any]] = []
        for item, text in cells:
            ptr, c = self.points[item.row()].pointer, item.column()
            if c == 0:
                value: Any = item.checkState() == Qt.CheckState.Checked
                key = "ativo"
            elif c == 1:
                value, key = text.strip(), "rotulo"
            else:
                key = "comprimentoMedido" if c == 2 else "dt"
                value = typed_number(self.docs, jp.child(ptr, key), text)
                if value is None:
                    self.docs.changed.emit()
                    return
            changes += set_changes(model, jp.child(ptr, key), value)
        write(self.docs, changes)

    def _flags(self, keys: list[str], on: bool) -> None:
        model = model_of(self.docs)
        rows = [self.points[r] for r in self.selected_indexes() if r < len(self.points)]
        if model is None or not rows:
            return
        changes: list[tuple[str, Any]] = []
        for p in rows:
            changes += out.flags_changes(model, p.pointer, keys, on)
        write(self.docs, changes)

    def _template(self, model: dict[str, Any]) -> dict[str, Any] | None:
        rows = self.selected_indexes()
        items = model.get(out.TRENDS[self.which()])
        if isinstance(items, list) and items:
            i = rows[0] if rows and rows[0] < len(items) else len(items) - 1
            return items[i] if isinstance(items[i], dict) else None
        return None

    def add_point(self) -> bool:
        model = model_of(self.docs)
        if model is None:
            return False
        length = out.line_length(model, self.which())
        template = self._template(model)
        cm = template.get("comprimentoMedido") if template else None
        at = min(length, float(cm)) if isinstance(cm, (int, float)) else length
        return self._append(model, [out.tidy(at)], template)

    def spread(self) -> bool:
        model = model_of(self.docs)
        if model is None:
            return False
        length = out.line_length(model, self.which())
        count, ok = QInputDialog.getInt(self, tr("out.trends.spread"), tr("out.trends.spread.ask",
                                        length=us.measure(length, *LENGTH)), 5, 1, 500)
        if not ok:
            return False
        return self._append(model, out.distribute(length, count), self._template(model))

    def remove(self) -> bool:
        model = model_of(self.docs)
        rows = self.selected_indexes()
        if model is None or not rows:
            return False
        if QMessageBox.question(self, tr("out.trends.remove"), tr("out.trends.remove.confirm", count=len(rows))) \
                != QMessageBox.StandardButton.Yes:
            return False
        key = out.TRENDS[self.which()]
        return self.docs.remove_items(jp.join([key]), [self.points[r].index for r in rows])  # others untouched

    def _append(self, model, lengths: list[float], template) -> bool:
        """New points after the others, whose text stays as it is (``1E3`` is not rewritten ``1000.0``)."""
        key = out.TRENDS[self.which()]
        if isinstance(model.get(key), list) and model[key]:
            return self.docs.append_items(jp.join([key]), out.new_items(model, self.which(), lengths, template))
        return write(self.docs, out.new_points(model, self.which(), lengths, template))

    def apply_units(self) -> None:
        self.retranslate()  # the headers; the view refreshes the rest

    def retranslate(self) -> None:
        self.title.setText(tr("out.trends"))
        self.table.setHorizontalHeaderLabels(
            [us.titled(tr("out.trends.col." + c), *self.UNITS.get(c, (None,))) for c in self.COLUMNS])
        self.add_btn.setText(tr("out.trends.add"))
        self.spread_btn.setText(tr("out.trends.spread"))
        self.spread_btn.setToolTip(tr("out.trends.spread.tip"))
        self.remove_btn.setText(tr("out.trends.remove"))


class OutputView(Retranslatable, UnitAware, LazyRefresh, QWidget):
    """Saída: Perfis │ Tendências."""

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.profiles = ProfilesPane(docs)
        self.trends = TrendsPane(docs)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("profiles", self.profiles, 1)
        self.split.add_pane("trends", self.trends, 1)
        for pane in (self.profiles, self.trends):  # a small window scrolls the panes instead of growing
            pane.make_scrollable()
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.split, 1)
        lay.addWidget(self.empty, 1)
        docs.changed.connect(self.request_refresh)
        self.retranslate()

    def refresh(self) -> None:
        model = model_of(self.docs)
        self.split.setVisible(model is not None)
        self.empty.setVisible(model is None)
        if model is not None:
            self.profiles.refresh(model)
            self.trends.refresh(model)

    def apply_units(self) -> None:
        self.request_refresh()

    def retranslate(self) -> None:
        self.empty.setText(tr("steady.empty"))
        self.split.refresh_labels()
        if model_of(self.docs) is not None:
            self.request_refresh()
