"""What is running, in one place: the status bar's Activity item and its popover.

The item shows a spinner and a count while anything runs, and nothing otherwise. The popover
lists, each with its progress and a way to stop it:

* simulations (queued, preparing or running jobs of the job service);
* operations that hold a lock across several steps (TPL/PPL output, conversions, case
  generation), with the last progress message they reported;
* background tasks that have a title (``TaskManager.submit(…, title=…)``), with their progress.

Untitled tasks (short reads behind a view) are not listed.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QSize, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from ...app.services import TPLPPL, job_label
from ...core.i18n import tr
from .. import icons
from ..components.status_chip import Spinner
from ..live import Retranslatable

ACTIVE_JOB_STATES = ("queued", "preparing", "running", "stopping")


def lock_title(name: str) -> str:
    if name == TPLPPL:
        return tr("bar.tplppl")
    if name == "study":
        return tr("tools.tab.generator")
    return f"{tr('tools.tab.converters')} · {name}"


class Activity(QObject):
    """The running work, read from the job service, the task locks and the titled tasks."""

    def __init__(self, svc, parent: QObject | None = None):
        super().__init__(parent)  # a QObject, so its connections end with it
        self.svc = svc
        self.messages: dict[str, str] = {}  # lock name -> last progress message
        svc.progress.connect(self._progress)

    def _progress(self, name: str, message: str) -> None:
        self.messages[name] = message

    def jobs(self) -> list:
        return [j for j in self.svc.jobs.snapshot() if j.state in ACTIVE_JOB_STATES]

    def locks(self) -> list[str]:
        return self.svc.tasks.locks()

    def tasks(self) -> list:
        return [h for h in self.svc.tasks.active if h.title and not h.done]

    def count(self) -> int:
        return len(self.jobs()) + len(self.locks()) + len(self.tasks())


class ActivityItem(Retranslatable, QToolButton):
    """Status-bar item: spinner and count while something runs; a click opens the popover."""

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("statusButton")
        self.window_ = window
        self.activity = Activity(window.svc, self)
        self.setAutoRaise(True)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(6, 0, 6, 0)
        self.lay.setSpacing(6)
        self.spinner = Spinner(icons.icon("preparing", "accent"), 14)
        self.label = QLabel()
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.spinner.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.lay.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lay.addWidget(self.label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.clicked.connect(self.open_popover)
        tasks = window.svc.tasks
        for signal in (tasks.taskStarted, tasks.taskEnded, tasks.locksChanged, window.svc.jobsChanged):
            signal.connect(self._changed)  # bound methods: Qt disconnects them when the item goes
        self.popover: ActivityPopover | None = None
        self.retranslate()

    def _changed(self, *_args) -> None:
        self.refresh()

    def refresh(self) -> None:
        n = self.activity.count()
        self.setVisible(n > 0)
        self.spinner.set_spinning(n > 0 and self.isVisible())
        self.label.setText(tr("activity.count", count=n) if n else "")
        self.updateGeometry()
        if self.popover is not None and self.popover.isVisible():
            self.popover.refresh()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.lay.sizeHint()

    def text(self) -> str:
        return self.label.text()

    def open_popover(self) -> None:
        if self.popover is None:
            self.popover = ActivityPopover(self.activity, self.window_)
        self.popover.refresh()
        self.popover.adjustSize()
        anchor = self.mapToGlobal(QPoint(self.width(), 0))
        self.popover.move(anchor - QPoint(self.popover.width(), self.popover.height() + 4))
        self.popover.show()

    def retranslate(self) -> None:
        self.setToolTip(tr("activity.title"))
        self.setAccessibleName(tr("activity.title"))
        self.refresh()


class ActivityPopover(QFrame):
    """The list of running work; rows are rebuilt whenever something starts, ends or reports."""

    def __init__(self, activity: Activity, window):
        super().__init__(window, Qt.WindowType.Popup)
        self.setObjectName("activityPopover")
        self.activity, self.window_ = activity, window
        self.setMinimumWidth(380)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 12, 12, 12)
        self.lay.setSpacing(8)
        self.rows: list[QWidget] = []
        activity.svc.progress.connect(self._progress)

    def _progress(self, *_args) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows = []
        title = QLabel(tr("activity.title"), objectName="sectionTitle")
        self.lay.addWidget(title)
        svc = self.activity.svc
        for job in self.activity.jobs():
            self._row(job_label(job), tr(f"status.{job.state}"), None,
                      tr("jobs.stop"), lambda j=job: svc.jobs.stop(j.id), job.state != "stopping")
        for name in self.activity.locks():
            self._row(lock_title(name), self.activity.messages.get(name, ""), None,
                      tr("activity.cancel"), lambda n=name: svc.tasks.cancel(n), True)
        for handle in self.activity.tasks():
            bar = TaskProgress()
            handle.progress.connect(bar.report)
            self._row(handle.title, "", bar, tr("activity.cancel") if handle.cancellable else "",
                      handle.cancel, handle.cancellable)
        if not self.rows:
            empty = QLabel(tr("activity.empty"), objectName="emptyHint")
            self.lay.addWidget(empty)
            self.rows.append(empty)
        self.adjustSize()

    def _row(self, title: str, detail: str, extra: QWidget | None, action: str, slot, enabled: bool) -> None:
        row = QFrame(objectName="activityRow")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel(title)
        name.setTextFormat(Qt.TextFormat.PlainText)
        text.addWidget(name)
        if detail:
            d = QLabel(detail, objectName="muted")
            d.setTextFormat(Qt.TextFormat.PlainText)
            d.setWordWrap(True)
            text.addWidget(d)
        if extra is not None:
            text.addWidget(extra)
        lay.addLayout(text, 1)
        if action:
            b = QPushButton(icons.icon("stop", "error"), action)
            b.setIconSize(QSize(14, 14))
            b.setEnabled(enabled)
            b.clicked.connect(slot)
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addWidget(row)
        self.rows.append(row)


class TaskProgress(QProgressBar):
    """A task's progress: busy until it reports a percentage."""

    def __init__(self):
        super().__init__()
        self.setRange(0, 0)
        self.setTextVisible(False)
        self.setFixedHeight(6)

    def report(self, percent: int, _message: str) -> None:
        if percent >= 0:
            self.setRange(0, 100)
            self.setValue(percent)
