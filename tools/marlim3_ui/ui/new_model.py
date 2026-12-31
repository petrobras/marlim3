"""*Arquivo › Novo modelo…*: a complete, runnable model from a few numbers (``core/templates.py``).

The kind on the left (a producer well, a flowline with its riser, a gathering network); on the right its numbers,
in the units chosen, already filled with ordinary ones; below, the name and the folder. The model is written
there and opens in a tab; nothing is ever written over. A network gets a folder of its own, with a file per
branch.

The same window adds a branch to a network (``place``): it goes in the network's folder and starts or ends at the
branch it is connected to.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QScrollArea, QVBoxLayout, QWidget,
)

from ..core import templates
from ..core import unit_system as us
from ..core.equipment import ICONS
from ..core.i18n import tr
from ..resources import icon_path
from . import icons
from .components.icon_label import IconLabel
from .components.value_form import UnitField
from .widgets import icon_button, plain

KIND = Qt.ItemDataRole.UserRole


def _picture(kind: str) -> QIcon:
    if kind == templates.WELL:
        return QIcon(str(icon_path(ICONS["ipr"]) or ""))
    return icons.icon("dutos" if kind == templates.LINE else "network", "text")


@dataclass(frozen=True)
class Place:
    """Where a new branch of a network goes: the point it shares with branch ``name`` (none: it is free)."""

    folder: Path
    name: str = ""
    start: tuple[float, float] | None = None  # of the branch a well would flow into
    end: tuple[float, float] | None = None  # of the branch that would flow into a line


class NewModelDialog(QDialog):
    def __init__(self, folder: Path, parent: QWidget | None = None, place: Place | None = None):
        super().__init__(parent)
        self.place = place
        self.created: Path | None = None
        self.setWindowTitle(tr("new.title.branch" if place else "new.title"))
        self.resize(860, 680)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("new.kind"))
        self.list.setIconSize(QSize(22, 22))
        self.list.setFixedWidth(250)
        for kind in templates.KINDS if place is None else (templates.WELL, templates.LINE):
            item = QListWidgetItem(_picture(kind), tr(f"new.kind.{kind}"))
            item.setData(KIND, kind)
            self.list.addItem(item)
        self.list.currentItemChanged.connect(self._show)
        self.about = QLabel(wordWrap=True)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.fields: dict[str, UnitField] = {}
        self.values_: dict[str, float] = {}  # typed for one kind, kept for the others
        self.name = QLineEdit()
        self.name.textEdited.connect(self._named)
        self._own_name = False  # typed by the user: a change of kind leaves it
        self.folder = QLineEdit(str(folder))
        self.browse = icon_button("open-folder", key="new.folder.browse")
        self.browse.clicked.connect(self._browse)
        self.where = plain(QLabel(objectName="muted", wordWrap=True))
        self.folder.textChanged.connect(self._tell_where)
        self.said = IconLabel(wrap=True)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        create = self.box.button(QDialogButtonBox.StandardButton.Ok)
        create.setText(tr("new.create"))
        create.setProperty("role", "primary")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        self._lay_out()
        self.list.setCurrentRow(0)

    def _lay_out(self) -> None:
        files = QFormLayout()
        files.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.name.setAccessibleName(tr("new.name"))
        self.folder.setAccessibleName(tr("new.folder"))
        files.addRow(tr("new.name"), self.name)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(self.browse)
        files.addRow(tr("new.folder"), row)
        files.setRowVisible(1, self.place is None)
        right = QVBoxLayout()
        right.addWidget(self.about)
        right.addWidget(self.area, 1)
        right.addLayout(files)
        right.addWidget(self.where)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.list)
        body.addLayout(right, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.addLayout(body, 1)
        lay.addWidget(self.said)
        lay.addWidget(self.box)

    @property
    def kind(self) -> str:
        item = self.list.currentItem()
        return str(item.data(KIND)) if item is not None else templates.WELL

    def choose(self, kind: str) -> None:
        self.list.setCurrentRow(next(i for i in range(self.list.count()) if self.list.item(i).data(KIND) == kind))

    # ---- the form

    def _shared(self) -> tuple[float, float] | None:
        """The point the new branch shares with the one it is connected to."""
        if self.place is None:
            return None
        return self.place.start if self.kind == templates.WELL else self.place.end

    def _show(self, *_a) -> None:
        self._keep()
        kind, at = self.kind, self._shared()
        self.about.setText(tr(f"new.kind.{kind}.about"))
        self.said.clear()
        start = {**templates.defaults(kind), **{k: v for k, v in self.values_.items() if k != "wells"}}
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 4, 12, 4)
        self.fields = {}
        group, form, labels = "", QFormLayout(), []
        for f in templates.FIELDS[kind]:
            if f.group != group:
                group = f.group
                lay.addWidget(QLabel(tr(f"new.group.{group}"), objectName="sectionTitle"))
                form = QFormLayout()
                form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
                form.setContentsMargins(12, 0, 0, 8)
                lay.addLayout(form)
            field = UnitField(f.unit, f.key)
            name = tr(f"new.field.{f.key}")
            field.set_name(name)
            field.set_value(start[f.key])
            field.edited.connect(self.said.clear)
            if f.key == "waterDepth" and at is not None:
                field.set_value(-at[1])
                field.setEnabled(False)
            labels.append(QLabel(name))
            form.addRow(labels[-1], field)
            self.fields[f.key] = field
        if self.place is not None and kind == templates.LINE and at is not None:
            for key in ("liquidRate", "sourceTemperature"):  # the branches that arrive feed it
                self.fields[key].setEnabled(False)
        for label in labels:  # one column of numbers for all the groups
            label.setMinimumWidth(max(other.sizeHint().width() for other in labels))
        lay.addStretch(1)
        self.area.setWidget(body)
        self._propose_name()

    def _keep(self) -> None:
        self.values_.update({k: v for k, f in self.fields.items() if f.isEnabled() and (v := f.value()) is not None})

    # ---- the name and the folder

    def _propose_name(self) -> None:
        if not self._own_name:
            wanted = {templates.WELL: tr("new.file.well", n=1), templates.LINE: tr("new.file.line"),
                      templates.NETWORK: tr("new.file.network")}[self.kind]
            self.name.setText(templates.free_name(Path(self.folder.text()), wanted, self.kind == templates.NETWORK))
        self._tell_where()

    def _named(self, *_a) -> None:
        self._own_name = bool(self.name.text())
        self._tell_where()

    def _tell_where(self, *_a) -> None:
        self.said.clear()
        name, folder = self.name.text().strip(), Path(self.folder.text())
        target = folder / name / (name + templates.SUFFIX) if self.kind == templates.NETWORK else \
            folder / (name + templates.SUFFIX)
        self.where.setText(tr("new.where.network" if self.kind == templates.NETWORK else "new.where", path=target))
        if self.place is not None and self.place.name and self._shared() is not None:
            self.where.setText(tr(f"new.where.{self.kind}", name=self.place.name))

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("new.folder.browse"), self.folder.text())
        if folder:
            self.folder.setText(folder)
            self._propose_name()

    # ---- writing it

    def problem(self) -> str:
        """Why the model cannot be written; empty when it can."""
        values = {k: v for k, f in self.fields.items() if (v := f.value()) is not None}
        for f in templates.FIELDS[self.kind]:
            if f.key not in values:
                return tr("equip.wrong.number", field=tr(f"new.field.{f.key}"))
        key = templates.wrong(self.kind, values)
        if key is not None:
            f = next(f for f in templates.FIELDS[self.kind] if f.key == key)
            if key == "reservoirDepth" and f.minimum <= values[key] <= f.maximum:
                return tr("new.wrong.depth")
            return tr("equip.wrong.value", field=tr(f"new.field.{key}"), unit=us.current().shown(f.unit, key),
                      low=us.display_text(f.minimum, f.unit, key), high=us.display_text(f.maximum, f.unit, key), row=0)
        if not templates.good_name(self.name.text().strip()):
            return tr("new.wrong.name", chars=" ".join(templates.FORBIDDEN))
        return "" if Path(self.folder.text()).is_dir() else tr("new.wrong.folder")

    def _write(self) -> Path:
        self._keep()
        values, folder, name = self.values_, Path(self.folder.text()), self.name.text().strip()
        at = self._shared()
        if at is None:
            return templates.create(self.kind, values, folder, name)
        values = {**values, "waterDepth": -at[1]}
        model = templates.well(values, at[0]) if self.kind == templates.WELL else \
            templates.line(values, at[0], fed=True)
        return templates.write_new(folder / (name + templates.SUFFIX), model)

    def accept(self) -> None:
        self.setFocus()
        why = self.problem()
        if not why:
            try:
                self.created = self._write()
            except templates.NameTaken as e:
                why = tr("new.wrong.taken", path=e)
            except OSError as e:
                why = str(e)
        if why:
            self.said.set_message("error", why)
            return
        super().accept()
