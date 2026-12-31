"""*Modelo › Continuar de um estado salvo…*: a new model that goes on from where a run was (``core/restart.py``).

It asks for the state (those the last run of the model left, or any other file) and for how long to go on. The new
model and a copy of the state go beside the first model, so that the files it names are still found, and it opens in a
tab. The first model and its results stay as they are.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget,
)

from ..core import case_model, restart, templates, translation
from ..core import unit_system as us
from ..core.i18n import tr
from .components.icon_label import IconLabel
from .components.value_form import UnitField
from .widgets import ElidingComboBox, icon_button, plain

TIME = ("s", "tempo")


class ContinueDialog(QDialog):
    """``model``: the one at ``path``, with Portuguese keys; ``english``: the file has English ones. ``folder``: the
    results of its last run. ``edited``: ``model`` has changes that the file does not."""

    def __init__(self, path: Path, model: dict[str, Any], folder: Path | None, english: bool = False,
                 parent: QWidget | None = None, edited: bool = False):
        super().__init__(parent)
        self.path, self.model, self.english = path, model, english
        self.created: Path | None = None
        self.folder = folder
        self.changed = edited or (folder is not None and case_model.load(folder, path).changed)
        self.state: restart.State | None = None
        self._own_name = False
        self.setWindowTitle(tr("continue.title"))
        self.setMinimumWidth(620)
        self.about = QLabel(tr("continue.about"), wordWrap=True)
        self.states = ElidingComboBox(self)
        self.states.setAccessibleName(tr("continue.state"))
        self.browse = icon_button("open-folder", key="continue.browse")
        self.browse.clicked.connect(self._browse)
        self.duration = UnitField(*TIME)
        self.duration.set_name(tr("continue.duration"))
        self.duration.set_value(us.tidy(restart.duration_of(model)))
        self.name = QLineEdit()
        self.name.setAccessibleName(tr("new.name"))
        self.name.textEdited.connect(self._named)
        self.what = plain(QLabel(objectName="muted", wordWrap=True))
        self.said = IconLabel(wrap=True)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.box.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(tr("new.create"))
        self.ok.setProperty("role", "primary")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.states, 1)
        row.addWidget(self.browse)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.addRow(tr("continue.state"), row)
        form.addRow(tr("continue.duration"), self.duration)
        form.addRow(tr("new.name"), self.name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)
        for w in (self.about, self.what, self.said):
            lay.addWidget(w)
        lay.insertLayout(1, form)
        lay.addStretch(1)
        lay.addWidget(self.box)
        for file in restart.states_in(folder) if folder is not None else []:
            self._add(file)
        self.states.currentIndexChanged.connect(self._chosen)
        self.duration.edited.connect(self._tell)
        self._chosen()

    def _add(self, file: Path) -> int:
        try:
            text = us.measure(restart.time_of(file), *TIME) + f" · {file.name}"
        except (OSError, restart.BadState):
            text = file.name
        self.states.addItem(text, str(file))
        return self.states.count() - 1

    def _browse(self) -> None:
        start = self.states.currentData() or str(self.path)
        file, _ = QFileDialog.getOpenFileName(self, tr("continue.browse"), str(Path(start).parent),
                                              f"{tr('continue.files')} (*{restart.SUFFIX})")
        if file:
            i = self.states.findData(str(Path(file)))
            self.states.setCurrentIndex(i if i >= 0 else self._add(Path(file)))

    def _named(self, text: str) -> None:
        self._own_name = bool(text)
        self.said.clear()

    def _chosen(self, *_a: Any) -> None:
        self.state = None
        file = self.states.currentData()
        why = "" if file else tr("continue.none")
        if file:
            try:
                self.state = restart.read_state(Path(file))
                why = self._refused(self.state)
            except (OSError, restart.BadState) as e:
                why = tr("continue.bad", path=file) if isinstance(e, restart.BadState) else str(e)
        self.ok.setEnabled(not why)
        if why:
            self.said.set_message("warning" if not file else "error", why)
        elif self.changed and Path(file).parent == self.folder:
            self.said.set_message("info", tr("continue.changed"))
        else:
            self.said.clear()
        if self.state is not None and not self._own_name:
            stem = f"{restart.stem_of(self.path.stem)}-{self.origin():.0f}s"
            self.name.setText(templates.free_name(self.path.parent, stem))
        self._tell()

    def _refused(self, state: restart.State) -> str:
        """Why the model cannot go on from ``state``."""
        if state.pig:
            return tr("continue.pig")
        cells, gas = restart.cells_of(self.model), restart.service_cells(self.model)
        if (state.cells, state.gas_cells) != (cells, gas):
            return tr("continue.cells", state=state.cells + state.gas_cells, model=cells + gas)
        return ""

    def origin(self) -> float:
        """The instant of the state on the clock of the whole simulation."""
        if self.state is None:
            return 0.0
        if self.state.origin is not None:
            return self.state.origin
        return self.state.time + restart.origin_of(self.model, self.path.parent)

    def _tell(self) -> None:
        """What the new model will have."""
        lasts = self.duration.value()
        if self.state is None or not self.ok.isEnabled() or lasts is None or lasts <= 0:
            self.what.setText("")
            return
        made = restart.continuation(self.model, self.state.time, lasts, "")
        changing = translation.to_en(dict.fromkeys(made.changing)) if self.english else made.changing
        parts = [tr("continue.changes", names=", ".join(changing)) if made.changing else tr("continue.constant")]
        if made.pigs_gone:
            parts.append(tr("continue.pigsGone", count=made.pigs_gone))
        parts.append(tr("continue.where", folder=self.path.parent))
        self.what.setText(" ".join(parts))

    def problem(self) -> str:
        lasts = self.duration.value()
        if lasts is None or lasts <= 0:
            return tr("continue.wrong.duration")
        if not templates.good_name(self.name.text().strip()):
            return tr("new.wrong.name", chars=" ".join(templates.FORBIDDEN))
        return ""

    def _write(self, state: restart.State, lasts: float) -> Path:
        folder, name = self.path.parent, self.name.text().strip()
        copy = folder / (name + restart.SUFFIX)
        if copy.exists():
            raise templates.NameTaken(str(copy))
        model = restart.continuation(self.model, state.time, lasts, copy.name).model
        target = templates.write_new(folder / (name + templates.SUFFIX),
                                     translation.to_en(model) if self.english else model)
        try:
            restart.save_state(state, copy, self.origin())
        except OSError:
            target.unlink(missing_ok=True)  # written just now: a model without its state does not run
            raise
        return target

    def accept(self) -> None:
        self.setFocus()
        why, lasts = self.problem(), self.duration.value()
        if not why and self.state is not None and lasts is not None:
            try:
                self.created = self._write(self.state, float(lasts))
            except templates.NameTaken as e:
                why = tr("new.wrong.taken", path=e)
            except OSError as e:
                why = str(e)
        if why:
            self.said.set_message("error", why)
            return
        super().accept()
