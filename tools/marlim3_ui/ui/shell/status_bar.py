"""The status bar's permanent items: problems · activity · line/column · engine.

* Problems: the count of the current model's problems; a click shows or hides them.
* Activity: what is running (``activity.py``), with a popover to follow and stop it.
* Line and column of the cursor while the Texto view is shown.
* The engine this window runs with.

Messages that need action never appear only here: they use banners and toasts.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLabel, QToolButton

from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable, Themed
from .activity import ActivityItem


class StatusItems(Retranslatable, Themed, QLabel):
    """Owns the items it adds to ``window.statusBar()`` (it is the line/column label itself)."""

    def __init__(self, window):
        super().__init__(objectName="muted")
        self.window_ = window
        sb = window.statusBar()
        sb.setSizeGripEnabled(False)
        self.problems = QToolButton(objectName="statusButton")
        self.problems.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.problems.setIconSize(QSize(14, 14))
        self.problems.setAutoRaise(True)
        self.problems.clicked.connect(window.toggle_problems)
        self.activity = ActivityItem(window)
        self.engine = QLabel(objectName="muted")
        for w in (self.problems, self.activity, self, self.engine):  # permanent: never under a message
            sb.addPermanentWidget(w)
        self.retranslate()

    def refresh(self) -> None:
        w = self.window_
        tab = w.current_tab()
        engine = w.runs.engine
        self.engine.setText(tr("status.engine", name=engine.name) if engine else tr("status.noEngine"))
        if hasattr(w, "bottom"):
            self.problems.setText(str(w.bottom.problem_count) if tab else "")
            self.problems.setVisible(tab is not None)
        self.activity.refresh()
        self.refresh_cursor()

    def refresh_cursor(self) -> None:
        tab = self.window_.current_tab()
        showing = tab is not None and tab.current_view() == "text"
        if showing:
            cursor = tab.text.edit.textCursor()
            self.setText(tr("status.cursor", line=cursor.blockNumber() + 1, column=cursor.positionInBlock() + 1))
        self.setVisible(showing)

    def retranslate(self) -> None:
        self.problems.setToolTip(tr("bottom.toggleProblems"))
        self.problems.setAccessibleName(tr("bottom.toggleProblems"))
        self.apply_theme()
        if hasattr(self.window_, "documents"):
            self.refresh()

    def apply_theme(self) -> None:
        self.problems.setIcon(icons.icon("warning", "warning", active="warning"))
