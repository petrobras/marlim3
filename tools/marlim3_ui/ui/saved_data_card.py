"""Preferências › Dados salvos: where the interface keeps its state, and buttons that erase it.

The rules are in ``app/saved_data.py``; every button asks first and says what is kept.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ..app import preferences as pref
from ..app import saved_data
from ..app.context import context
from ..app.services import services
from ..core.i18n import tr
from . import icons
from .live import Retranslatable

ACTIONS = ("history", "layout", "runs", "all")  # tr("prefs.data.<action>"), ".tip", ".confirm", ".done"
ACTION_ICONS = {"history": "reopen", "layout": "panes", "runs": "logs", "all": "reload"}


def _runs_reload(workspace) -> None:
    """Simulação lists again what is left of the run history, in every window."""
    for w in workspace.windows:
        page = getattr(w, "simulation", None)
        if page is not None and hasattr(page, "vm"):
            page.vm.runs.reload()


class SavedDataCard(Retranslatable, QWidget):
    """Reabrir as abas ao iniciar, the four erase buttons (each with what it does) and the locations."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.svc = services()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.restore = QCheckBox()
        self.restore.setChecked(self.svc.prefs.get(pref.RESTORE_SESSION))
        self.restore.toggled.connect(lambda on: self.svc.prefs.set(pref.RESTORE_SESSION, bool(on)))
        lay.addWidget(self.restore)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.buttons: dict[str, QPushButton] = {}
        self.notes: dict[str, QLabel] = {}
        for row, action in enumerate(ACTIONS):
            b = QPushButton(icons.icon(ACTION_ICONS[action]), "")
            b.clicked.connect(self._handler(action))
            note = QLabel(objectName="muted", wordWrap=True)
            grid.addWidget(b, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(note, row, 1)
            self.buttons[action], self.notes[action] = b, note
        lay.addLayout(grid)
        self.where = QLabel(objectName="muted", wordWrap=True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.where)
        self.open_btn = QPushButton(icons.icon("reveal"), "")
        self.open_btn.clicked.connect(self.open_folder)
        lay.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.status = QLabel(objectName="muted", wordWrap=True)
        lay.addWidget(self.status)
        self.retranslate()

    def _handler(self, action: str) -> Callable[[], None]:
        def run() -> None:
            self.erase(action)
        return run

    def erase(self, action: str, confirm: bool = True) -> bool:
        """Ask, then erase; ``confirm`` False skips the question (tests). Returns True when erased."""
        if confirm:
            answer = QMessageBox.question(self, tr("prefs.card.data"), tr(f"prefs.data.{action}.confirm"),
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        prefs, workspace = self.svc.prefs, context().workspace
        if action == "history":
            saved_data.clear_history(prefs, workspace)
        elif action == "layout":
            saved_data.reset_layout(prefs, workspace)
        elif action == "runs":
            n = self.svc.jobs.forget_finished()
            _runs_reload(workspace)
            self.status.setText(tr("prefs.data.runs.done", count=n))
            return True
        else:
            saved_data.reset_all(prefs, workspace)
            self.svc.jobs.forget_finished()
            _runs_reload(workspace)
            self.restore.setChecked(prefs.get(pref.RESTORE_SESSION))
        self.status.setText(tr(f"prefs.data.{action}.done"))
        return True

    def open_folder(self) -> None:
        folder = saved_data.data_location(self.svc.storage)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def retranslate(self) -> None:
        self.restore.setText(tr("menu.restoreSession"))
        self.restore.setToolTip(tr("prefs.data.restore.tip"))
        for action in ACTIONS:
            self.buttons[action].setText(tr(f"prefs.data.{action}"))
            self.notes[action].setText(tr(f"prefs.data.{action}.tip"))
        self.where.setText(tr("prefs.data.where", prefs=saved_data.preferences_location(self.svc.prefs),
                              data=str(saved_data.data_location(self.svc.storage))))
        self.open_btn.setText(tr("prefs.data.open"))
