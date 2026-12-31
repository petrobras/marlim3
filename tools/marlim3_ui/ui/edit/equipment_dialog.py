"""*Modelo › Adicionar equipamento…*: a form for each kind of equipment (``core/equipment_forms.py``).

The kinds are on the left, with their XY symbols; the ones the model cannot take now are off and say why. On the
right, the position on the line (and the duct it falls in), the values, what changes over time in a table (one
row: a constant) and, for a pump, its curve. **Add** writes the object in one undo step and selects it.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QScrollArea,
    QVBoxLayout, QWidget,
)

from ...core import equipment_forms as ef
from ...core import jsonpointer as jp
from ...core import unit_system as us
from ...core.equipment import ICONS
from ...core.geometry import PRODUCTION, Line
from ...core.i18n import tr
from ...core.model import is_obj
from ...resources import icon_path
from ..components.icon_label import IconLabel
from ..components.value_form import Column, UnitField, ValueTable
from ..controller import line as line_of_model
from ..widgets import icon_button, plain, plain_tip
from .steady_view import model_of

KEY = Qt.ItemDataRole.UserRole


def position_of(docs: Any, line: Line) -> float | None:
    """Where to put equipment for what is selected in the model: the middle of its duct, in the order of the
    ducts; None when no duct is selected."""
    chosen = docs.model_pointer(docs.selection)
    for seg in line.segments:
        if chosen == seg.pointer or chosen.startswith(seg.pointer + "/"):
            s = (seg.s_start + seg.s_end) / 2
            return line.total_length - s if line.reversed else s
    return None


class TableBox(QWidget):
    """A ``ValueTable`` with its title, a note and the buttons for its rows."""

    def __init__(self, fixed_first: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.title = QLabel(objectName="sectionTitle")
        self.note = QLabel(objectName="muted", wordWrap=True)
        self.table = ValueTable(fixed_first)
        self.add_btn = icon_button("add", key="equip.row.add")
        self.add_btn.clicked.connect(self.table.add_row)
        self.remove_btn = icon_button("remove", key="equip.row.remove")
        self.remove_btn.clicked.connect(self.table.remove_row)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.add_btn)
        top.addWidget(self.remove_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.note)
        lay.addWidget(self.table)

    def fill(self, title: str, note: str, columns: list[Column], rows: list[list[float | int | None]]) -> None:
        self.title.setText(title)
        self.note.setText(note)
        self.table.setAccessibleName(title)
        self.table.show_rows(columns, rows)
        self.table.setFixedHeight(60 + 30 * min(max(len(rows), 2), 7))


class EquipmentForm(QWidget):
    """The values of one kind."""

    def __init__(self, docs: Any, kind: ef.Kind, line: Line, at: float | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.kind, self.line = docs, kind, line
        self.model = model_of(docs) or {}
        self.about = QLabel(tr(kind.text + ".about"), wordWrap=True)
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.fields: dict[str, UnitField | QComboBox] = {}
        self.rows: dict[str, QWidget] = {}  # what the form has beside the label of each
        self.places: dict[str, QLabel] = {}
        self.schedule = TableBox(fixed_first=True)
        self.curve = TableBox(fixed_first=False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 12, 0)
        lay.addWidget(self.about)
        lay.addSpacing(8)
        lay.addLayout(self.form)
        lay.addWidget(self.schedule)
        lay.addWidget(self.curve)
        lay.addStretch(1)
        start = ef.defaults(kind, self.model, line, at)
        for f in kind.fields:
            self._add_field(f, start[f.key])
        self._kept = {c.key: c.default for c in kind.schedule}  # of the columns not shown now
        self._fill_schedule([[0, *(c.default for c in kind.columns(self.values()))]])
        if kind.curve:
            self.curve.fill(tr("equip.curve"), tr("equip.curve.note"), [self._column(f) for f in kind.curve],
                            [list(row) for row in kind.curve_rows])
        self.schedule.setVisible(bool(kind.schedule))
        self.curve.setVisible(bool(kind.curve))
        self._follow()

    # ---- the fields

    def _tip(self, f: ef.Field) -> str:
        """What the schema says of the property."""
        schema = self.docs.schema
        pointer = jp.join([self.kind.key, 0, f.key] if self.kind.several else [self.kind.key, f.key])
        help_ = schema.help(self.docs.doc_pointer(pointer)) if schema is not None else None
        return plain_tip(help_.description) if help_ is not None and help_.description else ""

    def _add_field(self, f: ef.Field, value: float | int) -> None:
        name, tip = tr(f.text), self._tip(f)
        label = QLabel(name)
        label.setToolTip(tip)
        field: UnitField | QComboBox
        if f.kind in (ef.CHOICE, ef.FLAG, ef.FLUID):
            field = QComboBox()
            for choice in ef.fluids(self.model) if f.kind == ef.FLUID else f.choices:
                field.addItem(self._fluid(choice) if f.kind == ef.FLUID else tr(f"{f.text}.{choice}"), choice)
            field.setCurrentIndex(max(0, field.findData(value)))
            field.currentIndexChanged.connect(self._follow)
            field.setAccessibleName(name)
            field.setToolTip(tip)
        else:
            field = UnitField(f.unit, f.key)
            field.set_value(value)
            field.set_name(name, tip)
            field.edited.connect(self._told_places)
        self.fields[f.key] = self.rows[f.key] = field
        if f.kind != ef.POSITION:
            self.form.addRow(label, field)
            return
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.places[f.key] = plain(QLabel(objectName="muted", wordWrap=True))
        lay.addWidget(field)
        lay.addWidget(self.places[f.key])
        self.rows[f.key] = box
        self.form.addRow(label, box)

    def _fluid(self, ident: int) -> str:
        for f in self.model.get("fluidosProducao") or []:
            if is_obj(f) and f.get("id") == ident:
                text = f.get("rotulo") or (tr("equip.fluid.api", api=f["api"]) if "api" in f else "")
                return f"{ident} · {text}" if text else str(ident)
        return str(ident)

    def values(self) -> dict[str, Any]:
        """The fields as they are; one that is not a number has none."""
        found = {k: f.currentData() if isinstance(f, QComboBox) else f.value() for k, f in self.fields.items()}
        return {k: v for k, v in found.items() if v is not None}

    def _told_places(self) -> None:
        for key, label in self.places.items():
            field = self.fields[key]
            s = field.value() if isinstance(field, UnitField) else None
            flow = self.line.total_length - s if s is not None and self.line.reversed else s
            at = self.line.position_at(flow) if flow is not None else None
            total = us.measure(self.line.total_length, "m", "comprimento", 1)
            if at is None:
                label.setText(tr("equip.place.out", total=total))
                continue
            duct = self.docs.model_pointer(at[2].pointer)
            name = at[2].config.get("rotulo") or tr("equip.place.duct", n=jp.leaf(duct))
            label.setText(tr("equip.place", duct=name, y=us.measure(at[1], "m", "y", 1), total=total))

    def _follow(self) -> None:
        """A choice changed: the fields and the columns that go with it."""
        values = self.values()
        shown = {f.key for f in self.kind.shown(values)}
        for f in self.kind.fields:
            self.form.setRowVisible(self.rows[f.key], f.key in shown)
        columns = [self._column(ef.TIME), *(self._column(c) for c in self.kind.columns(values))]
        if [c.hint for c in columns] != [c.hint for c in self.schedule.table.columns_]:
            old = {c.hint: n for n, c in enumerate(self.schedule.table.columns_)}
            self._fill_schedule([[row[old[c.hint]] if c.hint in old else self._kept[c.hint] for c in columns]
                                 for row in self.schedule.table.rows()])
        self._told_places()

    def _column(self, f: ef.Field) -> Column:
        return Column(tr(f.text), f.unit, f.key, self._tip(f))

    def _fill_schedule(self, rows: list[list[float | int | None]]) -> None:
        columns = [self._column(ef.TIME), *(self._column(c) for c in self.kind.columns(self.values()))]
        self.schedule.fill(tr("equip.schedule"), tr("equip.schedule.note"), columns, rows)

    # ---- what to write

    def problem(self) -> str:
        """Why the values cannot be written; empty when they can."""
        values = self.values()
        for f in self.kind.shown(values):
            if f.key not in values:
                return tr("equip.wrong.number", field=tr(f.text))
        for box, used in ((self.schedule, self.kind.schedule), (self.curve, self.kind.curve)):
            for r, row in enumerate(box.table.rows() if used else ()):
                for c, value in enumerate(row):
                    if value is None:
                        return tr("equip.wrong.cell", field=box.table.columns_[c].title, row=r + 1)
        found = ef.wrong(self.kind, values, self.schedule.table.numbers(), self.curve.table.numbers(), self.line)
        if found is None:
            return ""
        about = found.field or ef.TIME
        low, high = (us.display_text(v, about.unit, about.key) if abs(v) < 1e300 else "∞"
                     for v in (about.minimum, about.maximum))
        return tr(found.text, field=tr(about.text), row=found.row + 1, low=low, high=high,
                  unit=us.current().shown(about.unit, about.key) if about.unit else "",
                  total=us.measure(self.line.total_length, "m", "comprimento", 1)).strip()

    def write(self) -> bool:
        """Put it in the model, and select it there."""
        built = ef.build(self.kind, self.model, self.values(), self.schedule.table.numbers(),
                         self.curve.table.numbers())
        parent, key, value, pointer = ef.insertion(self.kind, self.model, built)
        if not self.docs.insert(parent, key, value):
            return False
        self.docs.select(self.docs.doc_pointer(pointer))
        return True


class EquipmentDialog(QDialog):
    def __init__(self, docs: Any, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.line = line_of_model(docs, PRODUCTION)
        self.at = position_of(docs, self.line)
        self.form: EquipmentForm | None = None
        self.setWindowTitle(tr("equip.title").rstrip("…"))
        self.resize(860, 640)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("equip.kinds"))
        self.list.setIconSize(QSize(22, 22))
        self.list.setFixedWidth(260)
        model = model_of(docs) or {}
        for kind in ef.KINDS:
            item = QListWidgetItem(QIcon(str(icon_path(ICONS[kind.key]) or "")), tr(kind.text))
            item.setData(KEY, kind.key)
            why = ef.why_not(model, kind, self.line)
            if why:
                item.setFlags(item.flags() & ~(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable))
                item.setToolTip(tr(why))
            self.list.addItem(item)
        self.list.currentItemChanged.connect(self._show)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.said = IconLabel(wrap=True)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.add_btn = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self.add_btn.setText(tr("equip.add"))
        self.add_btn.setProperty("role", "primary")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.list)
        body.addWidget(self.area, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.addLayout(body, 1)
        lay.addWidget(self.said)
        lay.addWidget(self.box)
        first = next((i for i in range(self.list.count())
                      if self.list.item(i).flags() & Qt.ItemFlag.ItemIsEnabled), -1)
        self.list.setCurrentRow(first)
        self.add_btn.setEnabled(first >= 0)

    def choose(self, key: str) -> None:
        """Show the form of kind ``key``."""
        self.list.setCurrentRow(next(i for i, k in enumerate(ef.KINDS) if k.key == key))

    def _show(self, item: QListWidgetItem | None) -> None:
        self.said.clear()
        if item is None:
            return
        self.form = EquipmentForm(self.docs, ef.BY_KEY[item.data(KEY)], self.line, self.at)
        self.area.setWidget(self.form)
        for table in (self.form.schedule.table, self.form.curve.table):
            table.edited.connect(self.said.clear)

    def accept(self) -> None:
        if self.form is None:
            return
        self.setFocus()  # a cell being edited is written
        why = self.form.problem()
        if why:
            self.said.set_message("error", why)
        elif self.form.write():
            super().accept()
        else:
            self.said.set_message("error", tr("equip.refused"))


def open_equipment(docs: Any, parent: QWidget | None) -> None:
    """The form, over ``parent``, for the model of ``docs``."""
    docs.flush()
    dialog = EquipmentDialog(docs, parent)
    dialog.exec()
    dialog.deleteLater()
