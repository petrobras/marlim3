"""What the commands that make something new run: a model, equipment in the open one (see ``command_targets.py``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...app.services import RESULTS
from ...core.case_model import parse_model
from ...core.i18n import tr
from ...core.schema import detect_language
from ..compare_models import CompareModels
from ..continue_run import ContinueDialog
from ..edit.equipment_dialog import open_equipment
from ..edit.steady_view import model_of
from ..new_model import NewModelDialog
from .host import Window as _Window


class CreateTargets(_Window):
    """New models, equipment, runs that go on and models side by side."""

    def new_model(self) -> None:
        """A new model from a template, written where the user says and opened in a tab."""
        recent = self.recent_files()
        folder = Path(recent[0]).parent if recent else Path.home()
        dialog = NewModelDialog(folder if folder.is_dir() else Path.home(), self)
        if dialog.exec() and dialog.created is not None:
            self.open_path(dialog.created)
        dialog.deleteLater()

    def add_equipment(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            open_equipment(tab.docs, self)

    def compare_models(self, first: Path | None = None, second: Path | None = None) -> CompareModels:
        """What changed between two models: the one open and another, to start with."""
        tab = self.current_tab()
        window = CompareModels(self, first or (tab.path if tab is not None else None), second)
        window.show()
        return window

    def continue_run(self) -> None:
        """A model that goes on from a state saved by a run of the model open."""
        tab = self.current_tab()
        if tab is None or tab.path is None:
            return
        tab.docs.flush()
        model = model_of(tab.docs)
        if model is not None:
            self._continue(tab.path, model, tab.runs.result_folder() or tab.runs.destination(),
                           tab.docs.language == "en", tab.is_dirty_now())

    def continue_case(self, path: Path, folder: Path) -> None:
        """The same for the model at ``path``, whose results are in ``folder``."""
        try:
            data = path.read_bytes()
        except OSError as e:
            self.svc.problem.emit(RESULTS, str(e))
            return
        model = parse_model(data)
        if model is None:
            self.svc.problem.emit(RESULTS, tr("continue.unreadable", path=path))
        else:
            self._continue(path, model, folder, detect_language(json.loads(data)) == "en")

    def _continue(self, path: Path, model: dict[str, Any], folder: Path | None, english: bool,
                  edited: bool = False) -> None:
        dialog = ContinueDialog(path, model, folder, english, self, edited)
        if dialog.exec() and dialog.created is not None:
            self.open_path(dialog.created)
        dialog.deleteLater()
