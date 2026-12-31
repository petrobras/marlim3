"""Modelos › Permanente: Tramo's XY and Ambiente beside a short form of what a steady-state run uses
(rules in ``core/steady.py``), in place of Árvore and Edição.

* **Geometria**: the service line, XY mode and the line origins (shown with XY mode; the service
  line's while it is on).
* **Configurações selecionadas**: the annulus–tubing coupling steps and the production time.
* **Fluidos**: the fluid model (as in the command bar), the PVT file, the fluid type and the production
  fluids (API, RGO, gas density, BSW).
* **Modelo de escoamento**: the drift model with one slip correlation for every flow pattern, or
  black-box correlations given to each production duct by its inclination.
* **Condições de contorno**: every pressure, temperature and flow rate of the boundary objects in one
  table, filtered by kind, edited in place or several at once (= value, + value, × factor).

Every write is one ``set_values`` (one undo step), so Ctrl+Z undoes a whole bulk change.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, UnitAware
from ...core import geometry, numbers
from ...core import jsonpointer as jp
from ...core import run_mode as rm
from ...core import steady as st
from ...core import unit_system as us
from ...core import units as un
from ...core.i18n import tr
from ...core.model import as_list, is_obj
from ...core.presentation import CellError, format_cell, parse_number
from ..cell_paste import CellPaste
from ..components.icon_label import IconLabel
from ..components.number_field import DecimalBox
from ..components.segmented import SegmentedControl
from ..widgets import LazyRefresh, Panel, help_tooltip, icon_button

POINTER = Qt.ItemDataRole.UserRole
FLUID_KEYS = ("api", "rgo", "densidadeGas", "bsw")
FLUID_LABELS = {"blackoil": "mode.fluid.blackoil", "table": "mode.fluid.table",
                "compositional": "mode.fluid.compositional"}


def model_of(docs) -> dict[str, Any] | None:
    if not docs.has_document or not docs.doc.visual_ok:
        return None
    value = docs.model  # Portuguese keys; writes are mapped back for an English document
    return value if isinstance(value, dict) else None


def unit_of(docs, pointer: str) -> str:
    """The schema unit of ``pointer`` (a series' item, or else the series, holds it)."""
    for p in (pointer, jp.parent(pointer)):
        help_ = docs.help_for(p) if p else None
        if help_ is not None and help_.unit:
            return help_.unit
    return ""


def shown_unit(docs, pointer: str) -> str:
    """The unit ``pointer`` is shown and typed in (Preferências › Unidades), or ``""``."""
    unit = unit_of(docs, pointer)
    return us.current().shown(unit, us.key_of(pointer)) if unit else ""


def typed_number(docs, pointer: str, text: str, difference: bool = False) -> float | int | None:
    """``text`` (in the unit shown, or ``10 bar``) in the engine's unit at ``pointer``; ``None``, with the
    reason told, when it is not a number of that quantity (an emptied field says nothing)."""
    try:
        value = us.engine_number(text, unit_of(docs, pointer), us.key_of(pointer), difference=difference)
    except us.UnitError as e:
        docs.error.emit(tr("units.err.typed", unit=str(e), expected=shown_unit(docs, pointer) or "—"))
        return None
    if value is None and text.strip():
        docs.error.emit(numbers.refusal(text))
    return value


def typed_factor(docs, text: str) -> float | int | None:
    """A plain number, without a unit; ``None``, with the reason told, for any other text."""
    try:
        return parse_number(text)
    except CellError as e:
        if text.strip():
            docs.error.emit(str(e))
        return None


def write(docs, changes: list[tuple[str, Any]]) -> bool:
    """One undo step; a refused write puts the fields back as the model has them."""
    if not changes:
        return False
    if not docs.set_values(changes):
        docs.changed.emit()
        return False
    return True


def write_numbers(docs, texts: list[tuple[str, str]]) -> bool:
    """The number typed or pasted for each pointer, in the units shown, as one undo step; one that is no number leaves
    every one as it was."""
    model = model_of(docs)
    if model is None or not texts:
        return False
    changes: list[tuple[str, Any]] = []
    for pointer, text in texts:
        v = typed_number(docs, pointer, text)
        if v is None:
            docs.changed.emit()
            return False
        changes += st.set_changes(model, pointer, v)
    return write(docs, changes)


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setContentsMargins(12, 4, 12, 12)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    return form


class NumberField(QLineEdit):
    """A number written to ``pointer`` when editing finishes (an empty field writes nothing)."""

    def __init__(self, docs, pointer: str, integer: bool = False):
        super().__init__()
        self.docs, self.pointer, self.integer = docs, pointer, integer
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setMaximumWidth(180)
        self.editingFinished.connect(self.commit)

    def show_value(self, v: Any) -> None:
        if not self.hasFocus() or not self.isModified():
            unit = unit_of(self.docs, self.pointer)
            self.setText("" if v is None else us.display_text(v, unit, us.key_of(self.pointer)) if unit
                         else format_cell(v))
            self.setModified(False)

    def commit(self) -> None:
        if not self.isModified():
            return
        self.setModified(False)
        v = typed_number(self.docs, self.pointer, self.text())
        if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
            v = int(v)  # whole numbers as integers
        if self.integer and not isinstance(v, int):
            v = None
        model = model_of(self.docs)
        if v is None or model is None:
            self.docs.changed.emit()  # back to the model's value
            return
        write(self.docs, st.set_changes(model, self.pointer, v))


# ---------------------------------------------------------------- Geometria, Configurações selecionadas


class SettingsSection(Retranslatable, UnitAware, Panel):
    """A form of ``configuracaoInicial`` keys, ``(path, kind)`` as in ``st.GEOMETRY`` and ``st.SELECTED``."""

    def __init__(self, docs, title_key: str, settings: tuple[tuple[str, str], ...], parent: QWidget | None = None):
        super().__init__(tr(title_key), parent)
        self.docs, self.title_key, self.settings = docs, title_key, settings
        self.form = _form()
        self.labels: dict[str, QLabel] = {}
        self.fields: dict[str, QWidget] = {}
        for path, kind in settings:
            pointer = st.setting_pointer(path)
            if kind == "bool":
                box = QCheckBox()
                box.clicked.connect(lambda on, p=pointer: self._flag(p, on))
                field: QWidget = box
            elif kind == "choice":  # 0 or 1, each with its name
                field = QComboBox()
                field.activated.connect(lambda i, p=pointer: self._flag(p, i))
            else:
                field = NumberField(docs, pointer, integer=kind == "int")
            self.labels[path], self.fields[path] = QLabel(), field
            self.form.addRow(self.labels[path], field)
        holder = QWidget()
        holder.setLayout(self.form)
        self.body_layout.addWidget(holder)
        self.retranslate()

    def _flag(self, pointer: str, on: bool | int) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, st.set_changes(model, pointer, on))

    def _default(self, path: str) -> Any:
        help_ = self.docs.help_for(st.setting_pointer(path))
        return {"true": True, "false": False}.get((help_.default_text or "").lower()) if help_ is not None else None

    def refresh(self, model: dict[str, Any]) -> None:
        service = st.value(model, st.setting_pointer(st.SERVICE_LINE)) is True
        xy = st.value(model, st.setting_pointer(st.XY_MODE)) is True
        for path, _kind in self.settings:
            v = st.value(model, st.setting_pointer(path))
            field = self.fields[path]
            if isinstance(field, QCheckBox):
                field.setChecked(v is True or (v is None and self._default(path) is True))
            elif isinstance(field, QComboBox):
                field.setCurrentIndex(v if v in (0, 1) else -1)
            elif isinstance(field, NumberField):
                field.show_value(v)
            line = next((ln for ln, keys in st.START.items() if path in keys), None)  # a line's origin
            visible = line is None or (xy and (line == geometry.PRODUCTION or service))
            field.setVisible(visible)
            self.labels[path].setVisible(visible)

    def apply_units(self) -> None:
        self.retranslate()

    def retranslate(self) -> None:
        self.title.setText(tr(self.title_key))
        for path, _kind in self.settings:
            pointer = st.setting_pointer(path)
            unit = shown_unit(self.docs, pointer)
            text = tr("steady.s." + path.split("/")[-1])
            self.labels[path].setText(f"{text} ({unit})" if unit else text)
            help_ = self.docs.help_for(pointer)
            tip = help_tooltip(help_, pointer)
            self.labels[path].setToolTip(tip)
            self.fields[path].setToolTip(tip)
            field = self.fields[path]
            if isinstance(field, QComboBox):
                now = field.currentIndex()
                field.clear()
                field.addItems([tr(f"steady.s.{path}.{v}") for v in (0, 1)])
                field.setCurrentIndex(now)
            if isinstance(field, NumberField):  # a key the model does not have: its default, greyed
                field.setPlaceholderText(help_.default_text or "" if help_ is not None else "")


# ---------------------------------------------------------------- Fluidos


class FluidSection(Retranslatable, Panel):
    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(tr("steady.fluids"), parent)
        self.docs = docs
        self.mode = SegmentedControl([(k, tr(FLUID_LABELS[k])) for k in rm.FLUIDS], "blackoil",
                                     accessible=tr("mode.fluid"))
        self.mode.changed.connect(self._mode)
        self.pvt = QLineEdit()
        self.pvt.editingFinished.connect(self._pvt_typed)
        self.browse_btn = icon_button("open-folder", key="steady.pvt.browse")
        self.browse_btn.clicked.connect(self.browse)
        pvt_row = QHBoxLayout()
        pvt_row.setContentsMargins(0, 0, 0, 0)
        pvt_row.addWidget(self.pvt, 1)
        pvt_row.addWidget(self.browse_btn)
        self.pvt_box = QWidget()
        self.pvt_box.setLayout(pvt_row)
        self.fluid_type = QComboBox()
        self.fluid_type.activated.connect(self._type)
        self.form = _form()
        self.mode_label, self.pvt_label, self.type_label = QLabel(), QLabel(), QLabel()
        self.form.addRow(self.mode_label, self.mode)
        self.form.addRow(self.pvt_label, self.pvt_box)
        self.form.addRow(self.type_label, self.fluid_type)
        holder = QWidget()
        holder.setLayout(self.form)
        self.table = QTableWidget(0, 1 + len(FLUID_KEYS))
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.itemChanged.connect(lambda item: self._put([(item, item.text())]))
        CellPaste(self.table, self._put)
        self.body_layout.addWidget(holder)
        tl = QVBoxLayout()
        tl.setContentsMargins(12, 0, 12, 12)
        tl.addWidget(self.table)
        self.body_layout.addLayout(tl)
        self.retranslate()

    def _model(self) -> dict[str, Any] | None:
        return model_of(self.docs)

    def _mode(self, key: str) -> None:
        model = self._model()
        if model is not None:
            write(self.docs, rm.fluid_changes(model, key))

    def _pvt_typed(self) -> None:
        if self.pvt.isModified():
            self.pvt.setModified(False)
            self._write_pvt(self.pvt.text().strip())

    def _write_pvt(self, name: str) -> None:
        model = self._model()
        if model is None:
            return
        pointer = st.setting_pointer("pvtsimArq")
        if not name:
            if st.value(model, pointer) is not None:
                self.docs.remove(pointer)
            return
        write(self.docs, st.set_changes(model, pointer, name))

    def browse(self) -> None:
        doc = self.docs.doc
        folder = doc.path.parent if doc is not None and doc.path is not None else Path.home()
        path, _ = QFileDialog.getOpenFileName(self, tr("steady.pvt"), str(folder), tr("fluids.pvtFilter"))
        if not path:
            return
        base = doc.path.parent if doc is not None and doc.path is not None else None
        try:
            name = os.path.relpath(path, base) if base is not None else path
        except ValueError:  # another drive (Windows)
            name = path
        self._write_pvt(name.replace(os.sep, "/"))

    def _type(self, index: int) -> None:
        model = self._model()
        if model is not None:
            write(self.docs, st.set_changes(model, st.setting_pointer("tipoFluido"), self.fluid_type.itemData(index)))

    def _put(self, cells: list[tuple[QTableWidgetItem, str]]) -> None:
        write_numbers(self.docs, [(pointer, text) for item, text in cells if (pointer := item.data(POINTER))])

    def refresh(self, model: dict[str, Any]) -> None:
        fluid = rm.fluid(model)
        self.mode.setEnabled(fluid is not None)
        self.mode.set_value(fluid or "blackoil")
        pvt = st.value(model, st.setting_pointer("pvtsimArq"))
        if not self.pvt.hasFocus():
            self.pvt.setText(pvt if isinstance(pvt, str) else "")
        ft = st.value(model, st.setting_pointer("tipoFluido"))
        self.fluid_type.setCurrentIndex(max(0, self.fluid_type.findData(ft if ft in (0, 1) else 0)))
        self.table.blockSignals(True)
        items = [(i, f) for i, f in enumerate(as_list(model.get("fluidosProducao"))) if is_obj(f)]
        self.table.setRowCount(len(items))
        for row, (i, f) in enumerate(items):
            ident = QTableWidgetItem(format_cell(f.get("id", i)) + (f" · {f['rotulo']}" if f.get("rotulo") else ""))
            ident.setFlags(ident.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 0, ident)
            for col, key in enumerate(FLUID_KEYS, 1):
                v, pointer = f.get(key), jp.join(["fluidosProducao", i, key])
                unit = unit_of(self.docs, pointer)
                cell = QTableWidgetItem("" if v is None else us.display_text(v, unit, key) if unit else format_cell(v))
                cell.setData(POINTER, pointer)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, col, cell)
        self.table.blockSignals(False)
        rows_h = sum(self.table.rowHeight(r) for r in range(self.table.rowCount()))
        self.table.setFixedHeight(self.table.horizontalHeader().height() + rows_h + 2 * self.table.frameWidth() + 2)

    def retranslate(self) -> None:
        self.title.setText(tr("steady.fluids"))
        for k in rm.FLUIDS:
            self.mode.set_text(k, tr(FLUID_LABELS[k]))
        self.mode_label.setText(tr("mode.fluid"))
        self.pvt_label.setText(tr("steady.pvt"))
        self.type_label.setText(tr("steady.fluidType"))
        current = self.fluid_type.currentData()
        self.fluid_type.clear()
        for v in (0, 1):
            self.fluid_type.addItem(tr(f"steady.fluidType.{v}"), v)
        self.fluid_type.setCurrentIndex(max(0, self.fluid_type.findData(current)))
        heads = []
        for k in FLUID_KEYS:
            unit = shown_unit(self.docs, jp.join(["fluidosProducao", 0, k]))
            heads.append(tr("steady.f." + k) + (f" ({unit})" if unit else ""))
        self.table.setHorizontalHeaderLabels([tr("steady.f.id")] + heads)
        for pointer, w in ((st.setting_pointer("pvtsimArq"), self.pvt),
                           (st.setting_pointer("tipoFluido"), self.fluid_type)):
            w.setToolTip(help_tooltip(self.docs.help_for(pointer), pointer))


# ---------------------------------------------------------------- Modelo de escoamento


def _correlation_combo(options) -> QComboBox:
    box = QComboBox()
    for v, name in options:
        box.addItem(f"{v} · {name}", v)
    return box


class FlowModelSection(Retranslatable, Panel):
    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(tr("steady.flow"), parent)
        self.docs = docs
        self.drift = QCheckBox()
        self.drift.clicked.connect(self._drift_toggled)
        self.correlation = _correlation_combo(st.DRIFT_CORRELATIONS)
        self.correlation.activated.connect(self._correlation)
        self.vertical = _correlation_combo(st.SS_MODELS)
        self.horizontal = _correlation_combo(st.SS_MODELS)
        self.angle = DecimalBox()
        self.angle.setRange(0, 90)
        self.angle.setDecimals(1)
        self.angle.setSuffix(" °")
        self.angle.setValue(st.DEFAULT_ANGLE)
        self.apply_btn = QPushButton()
        self.apply_btn.clicked.connect(self.apply_black_box)
        self.summary = QLabel(objectName="muted", wordWrap=True)
        self.drift_form, self.box_form = _form(), _form()
        self.correlation_label = QLabel()
        self.drift_form.addRow(self.correlation_label, self.correlation)
        self.vertical_label, self.horizontal_label, self.angle_label = QLabel(), QLabel(), QLabel()
        self.box_form.addRow(self.vertical_label, self.vertical)
        self.box_form.addRow(self.horizontal_label, self.horizontal)
        self.box_form.addRow(self.angle_label, self.angle)
        self.box_form.addRow("", self.apply_btn)
        self.tuffp_note = IconLabel(objectName="muted", wrap=True)  # the library model 51 needs
        self.box_form.addRow(self.tuffp_note)
        self.box_form.addRow(self.summary)
        self.drift_box, self.black_box = QWidget(), QWidget()
        self.drift_box.setLayout(self.drift_form)
        self.black_box.setLayout(self.box_form)
        top = QHBoxLayout()
        top.setContentsMargins(12, 4, 12, 0)
        top.addWidget(self.drift)
        self.body_layout.addLayout(top)
        self.body_layout.addWidget(self.drift_box)
        self.body_layout.addWidget(self.black_box)
        self.picked = False  # the user chose the black-box fields: refreshes keep them
        for w in (self.vertical, self.horizontal):
            w.activated.connect(self._picked)
        self.angle.valueChanged.connect(self._picked)
        self.retranslate()

    def _picked(self, *_a) -> None:
        self.picked = True
        self._show_note()

    def _show_note(self) -> None:
        """The external library TUFFP's model needs, while it is chosen for either inclination."""
        chosen = st.TUFFP_MODEL in (self.vertical.currentData(), self.horizontal.currentData())
        self.tuffp_note.set_message("info", tr("steady.flow.tuffp") if chosen else "")
        self.tuffp_note.setVisible(chosen)

    def _drift_toggled(self, on: bool) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, st.set_changes(model, st.setting_pointer(st.DRIFT), on))

    def _correlation(self, index: int) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, st.drift_changes(model, self.correlation.itemData(index)))

    def apply_black_box(self) -> bool:
        model = model_of(self.docs)
        if model is None:
            return False
        v, h, a = self.vertical.currentData(), self.horizontal.currentData(), self.angle.value()
        changes = st.flow_model_changes(model, v, h, a)
        if not changes:
            QMessageBox.information(self, tr("steady.flow.apply"), tr("steady.flow.none"))
            return False
        text = tr("steady.flow.confirm", count=len(changes), vertical=self.vertical.currentText(),
                  horizontal=self.horizontal.currentText(), angle=format_cell(a))
        if QMessageBox.question(self, tr("steady.flow.apply"), text) != QMessageBox.StandardButton.Yes:
            return False
        return write(self.docs, changes)

    def refresh(self, model: dict[str, Any]) -> None:
        on = st.drift_enabled(model)
        self.drift.setChecked(on)
        self.drift_box.setVisible(on)
        self.black_box.setVisible(not on)
        current = st.drift_correlation(model)
        if current is None:
            self.correlation.setCurrentIndex(-1)
            self.correlation.setPlaceholderText(tr("steady.flow.mixed"))
        else:
            self.correlation.setCurrentIndex(self.correlation.findData(current))
        ducts = st.production_ducts(model)
        if not self.picked:
            angle = self.angle.value()
            vert = [d.current for d in ducts if d.inclination >= angle and d.current is not None]
            horiz = [d.current for d in ducts if d.inclination < angle and d.current is not None]
            for box, found, default in ((self.vertical, vert, st.DEFAULT_VERTICAL),
                                        (self.horizontal, horiz, st.DEFAULT_HORIZONTAL)):
                i = box.findData(max(set(found), key=found.count) if found else default)
                box.setCurrentIndex(max(0, i))
        self._show_note()
        names = dict(st.SS_MODELS)
        counts: dict[str, int] = {}
        for d in ducts:
            name = names.get(d.current, tr("steady.flow.unset")) if d.current is not None else tr("steady.flow.unset")
            counts[name] = counts.get(name, 0) + 1
        self.summary.setText(tr("steady.flow.now", ducts=len(ducts),
                                list=", ".join(f"{n} × {c}" for c, n in counts.items()) or "—"))

    def retranslate(self) -> None:
        self.title.setText(tr("steady.flow"))
        self.drift.setText(tr("steady.flow.drift"))
        pointer = st.setting_pointer(st.DRIFT)
        self.drift.setToolTip(help_tooltip(self.docs.help_for(pointer), pointer))
        self.correlation_label.setText(tr("steady.flow.correlation"))
        self.correlation.setToolTip(tr("steady.flow.correlation.tip"))
        self.vertical_label.setText(tr("steady.flow.vertical"))
        self.horizontal_label.setText(tr("steady.flow.horizontal"))
        self.angle_label.setText(tr("steady.flow.angle"))
        self.angle.setToolTip(tr("steady.flow.angle.tip"))
        self.apply_btn.setText(tr("steady.flow.apply"))
        self._show_note()


# ---------------------------------------------------------------- Condições de contorno


class BoundaryTable(QTableWidget):
    """Ativo · Objeto · Grandeza · Valor · Unidade; Valor edits in place, rows select together."""

    VALUE = 3

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(0, 5, parent)
        self.docs = docs
        self.rows: list[st.Boundary] = []
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.AnyKeyPressed)
        head = self.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.itemChanged.connect(self._changed)
        CellPaste(self, self._put)

    def _put(self, cells: list[tuple[QTableWidgetItem, str]]) -> None:
        write_numbers(self.docs, [(self.rows[item.row()].pointer, text) for item, text in cells])

    def fill(self, rows: list[st.Boundary]) -> None:
        self.rows = rows
        self.blockSignals(True)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            active = QTableWidgetItem()
            active.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            active.setCheckState(Qt.CheckState.Checked if row.active else Qt.CheckState.Unchecked)
            name = tr("steady.g." + row.group) + (f" {row.item}" if row.item else "")
            texts = (name, tr("steady.q." + row.quantity),
                     self._value_text(row), shown_unit(self.docs, row.pointer))
            self.setItem(r, 0, active)
            for c, text in enumerate(texts, 1):
                item = QTableWidgetItem(text)
                if c != self.VALUE:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if row.series > 1:
                        item.setToolTip(tr("steady.bc.series", count=row.series))
                if not row.active:
                    item.setForeground(self.palette().placeholderText())
                self.setItem(r, c, item)
        self.blockSignals(False)
        shown = min(len(rows), 14) or 1  # every row up to 14, then the table scrolls
        self.setFixedHeight(self.horizontalHeader().height() + shown * self.verticalHeader().defaultSectionSize()
                            + 2 * self.frameWidth() + 2)

    def _value_text(self, row: st.Boundary) -> str:
        if row.value is None:
            return ""
        unit = unit_of(self.docs, row.pointer)
        return us.display_text(st.tidy(row.value), unit, us.key_of(row.pointer)) if unit else format_cell(st.tidy(row.value))

    def _changed(self, item: QTableWidgetItem) -> None:
        r = item.row()
        if not 0 <= r < len(self.rows):
            return
        row = self.rows[r]
        model = model_of(self.docs)
        if model is None:
            return
        if item.column() == 0:
            on = item.checkState() == Qt.CheckState.Checked
            write(self.docs, st.set_changes(model, jp.child(row.owner, "ativo"), on))
        elif item.column() == self.VALUE:
            self._put([(item, item.text())])

    def selected(self) -> list[st.Boundary]:
        picked = sorted({i.row() for i in self.selectedIndexes()})
        return [self.rows[r] for r in picked if r < len(self.rows) and not self.isRowHidden(r)]

    def shown(self) -> list[st.Boundary]:
        return [row for r, row in enumerate(self.rows) if not self.isRowHidden(r)]


class BoundarySection(Retranslatable, Panel):
    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(tr("steady.bc"), parent)
        self.docs = docs
        self.kind = SegmentedControl([("all", tr("steady.bc.all"))] + [(k, tr("steady.bc." + k)) for k in st.KINDS],
                                     "all", accessible=tr("steady.bc"))
        self.kind.changed.connect(self.filter)
        self.table = BoundaryTable(docs)
        self.operation = QComboBox()
        self.amount = QLineEdit()
        self.amount.setMaximumWidth(140)
        self.amount.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.amount.returnPressed.connect(self.apply)
        self.apply_btn = QPushButton()
        self.apply_btn.clicked.connect(self.apply)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.operation)
        bar.addWidget(self.amount)
        bar.addWidget(self.apply_btn)
        bar.addStretch(1)
        lay = QVBoxLayout()
        lay.setContentsMargins(12, 4, 12, 12)
        lay.setSpacing(6)
        lay.addWidget(self.kind, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.table, 1)
        lay.addLayout(bar)
        lay.addWidget(self.hint)
        self.body_layout.addLayout(lay)
        self.retranslate()

    def refresh(self, model: dict[str, Any]) -> None:
        self.table.fill(st.boundary_rows(model))
        self.filter(self.kind.value() or "all")

    def filter(self, kind: str) -> None:
        for r, row in enumerate(self.table.rows):
            self.table.setRowHidden(r, kind != "all" and row.kind != kind)

    def targets(self) -> list[st.Boundary]:
        """The selected rows, or every row shown when none is."""
        return self.table.selected() or self.table.shown()

    def apply(self) -> bool:
        model = model_of(self.docs)
        rows = self.targets()
        op = self.operation.currentData()
        amount = (typed_factor(self.docs, self.amount.text()) if op == "multiply" or not rows  # a factor has no unit
                  else typed_number(self.docs, rows[0].pointer, self.amount.text(), difference=op == "add"))
        if model is None or amount is None or not rows:
            if amount is None:
                self.amount.setFocus()
            return False
        kinds = {row.kind for row in rows}
        # a value or an offset in one unit only: the same engine unit and the same unit shown on every row
        # (the "flow" kind holds gas and liquid rates, kg/s and ppm)
        shown = {(un.canonical(unit_of(self.docs, r.pointer)) or unit_of(self.docs, r.pointer),
                  shown_unit(self.docs, r.pointer)) for r in rows}
        if op != "multiply" and (len(kinds) > 1 or len(shown) > 1):
            QMessageBox.warning(self, tr("steady.bc.apply"), tr("steady.bc.mixed"))
            return False
        if op == "multiply" and any(un.family(unit_of(self.docs, r.pointer)) == "temperature" for r in rows):
            QMessageBox.warning(self, tr("steady.bc.apply"), tr("steady.bc.noFactor"))  # °C × 2 is no °F × 2
            return False
        changes = st.adjust(rows, op, float(amount))
        if not changes:
            QMessageBox.information(self, tr("steady.bc.apply"), tr("steady.bc.none"))
            return False
        text = tr("steady.bc.confirm", count=len(changes), operation=self.operation.currentText(),
                  amount=self.amount.text().strip())
        if QMessageBox.question(self, tr("steady.bc.apply"), text) != QMessageBox.StandardButton.Yes:
            return False
        return write(self.docs, changes)

    def retranslate(self) -> None:
        self.title.setText(tr("steady.bc"))
        self.kind.set_text("all", tr("steady.bc.all"))
        for k in st.KINDS:
            self.kind.set_text(k, tr("steady.bc." + k))
        current = self.operation.currentData()
        self.operation.clear()
        for op in st.OPERATIONS:
            self.operation.addItem(tr("steady.bc.op." + op), op)
        self.operation.setCurrentIndex(max(0, self.operation.findData(current)))
        self.amount.setPlaceholderText(tr("steady.bc.amount"))
        self.apply_btn.setText(tr("steady.bc.apply"))
        self.hint.setText(tr("steady.bc.hint"))
        self.table.setHorizontalHeaderLabels([tr("steady.bc.col." + c)
                                              for c in ("active", "object", "quantity", "value", "unit")])


# ---------------------------------------------------------------- the view


class SteadyView(Retranslatable, UnitAware, LazyRefresh, QWidget):
    """Permanente: ``slot`` (Tramo's XY and Ambiente, moved here while shown) │ the form."""

    def __init__(self, docs, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        self.slot = QWidget()
        self.slot_layout = QVBoxLayout(self.slot)
        self.slot_layout.setContentsMargins(0, 0, 0, 0)
        self.notice = QFrame(objectName="banner")
        self.notice.setProperty("kind", "info")
        nl = QHBoxLayout(self.notice)
        nl.setContentsMargins(12, 6, 8, 6)
        self.notice_text = QLabel(wordWrap=True)
        self.to_steady = QPushButton()
        self.to_steady.clicked.connect(self.make_steady)
        nl.addWidget(self.notice_text, 1)
        nl.addWidget(self.to_steady)
        self.geometry_settings = SettingsSection(docs, "steady.geometry", st.GEOMETRY)
        self.selected_settings = SettingsSection(docs, "steady.selected", st.SELECTED)
        self.fluids = FluidSection(docs)
        self.flow = FlowModelSection(docs)
        self.boundary = BoundarySection(docs)
        self.sections = (self.geometry_settings, self.selected_settings, self.fluids, self.flow, self.boundary)
        form = QWidget()
        fl = QVBoxLayout(form)
        fl.setContentsMargins(0, 0, 4, 0)
        fl.setSpacing(8)
        fl.addWidget(self.notice)
        for s in self.sections:
            fl.addWidget(s)
        fl.addStretch(1)
        self.form_scroll = QScrollArea(objectName="panelScroll")
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setWidget(form)
        self.form = form
        self.form_scroll.setMinimumWidth(360)
        self.empty = QLabel(objectName="muted", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(6)
        self.split.addWidget(self.slot)
        self.split.addWidget(self.form_scroll)
        self.split.setCollapsible(1, False)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 1)
        lay.addWidget(self.split, 1)
        lay.addWidget(self.empty, 1)
        self.labelled: object = None  # the schema the labels were written with
        docs.changed.connect(self.request_refresh)
        self.retranslate()
        self.refresh()

    def refresh(self) -> None:
        model = model_of(self.docs)
        self.form.setEnabled(model is not None)
        self.empty.setVisible(model is None)
        self.split.setVisible(model is not None)
        if model is None:
            return
        self.notice.setVisible(rm.regime(model) == "transient")
        schema = self.docs.schema
        if schema is not self.labelled:  # labels carry the schema's units and help
            self.labelled = schema
            for s in self.sections:
                s.retranslate()
        for s in self.sections:
            s.refresh(model)

    def make_steady(self) -> None:
        model = model_of(self.docs)
        if model is not None:
            write(self.docs, rm.regime_changes(model, "steady"))

    def apply_units(self) -> None:
        self.labelled = None  # labels and values in the units now shown
        if model_of(self.docs) is not None:
            self.request_refresh()

    def retranslate(self) -> None:
        self.notice_text.setText(tr("steady.transient"))
        self.to_steady.setText(tr("steady.toSteady"))
        self.empty.setText(tr("steady.empty"))
        self.labelled = None  # labels again on the next refresh (inside the tables too)
        if model_of(self.docs) is not None:
            self.request_refresh()
