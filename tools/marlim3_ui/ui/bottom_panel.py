"""Bottom panel of a window: Problemas (current model), Execuções and Log (what a run writes).

Toggled with Ctrl+J or from the problem counter in the status bar. The job
list and the log tail follow the shared job service; the Simulação page keeps
the full status table, batch and log browser.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QHeaderView, QMenu, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from .live import Retranslatable
from ..core import results as results_mod
from ..core.i18n import tr
from ..core.jobs import Job
from . import icons
from .edit.views import ProblemsView
from .simulation.log_view import LogView, open_at
from ..app.services import services
from ..app.viewmodels.simulation import SimulationViewModel
from .table_tools import TableTools
from .widgets import ElidedLabel, connect_while, icon_button, plain_tip

LOG_TAIL = 64 * 1024
JOB_ROLE = Qt.ItemDataRole.UserRole


class JobsList(QTreeWidget):
    """Compact list of the visible jobs, newest first, with a context menu."""

    showLog = Signal(str)  # job id

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.svc = services()
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setColumnCount(5)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.header().setStretchLastSection(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemActivated.connect(lambda item, _c: self.showLog.emit(item.data(0, JOB_ROLE)))
        connect_while(self, self.svc.jobsChanged, lambda *_: self.refresh())
        self.tools = TableTools(self, "jobs")
        self.refresh()

    def jobs(self) -> list[Job]:
        jobs = list(self.svc.jobs.visible())
        return sorted(jobs, key=lambda j: j.startedAt or "", reverse=True)

    def refresh(self) -> None:
        self.setHeaderLabels([tr("jobs.col.state"), tr("jobs.col.case"), tr("jobs.col.engine"),
                              tr("jobs.col.started"), tr("jobs.col.output")])
        current = self.selected_id()
        self.clear()
        for job in self.jobs():
            name, role, key = results_mod.DISPLAY.get(job.shown_state, results_mod.DISPLAY["pending"])
            text = tr("status.partialCount", count=job.failedCases) if job.shown_state == "partial" else tr(key)
            item = QTreeWidgetItem([text, Path(job.input).name, str(job.engine.get("name", "")),
                                    (job.startedAt or "").replace("T", " ")[:19], job.output])
            item.setIcon(0, icons.icon(name, role))
            item.setData(0, JOB_ROLE, job.id)
            item.setToolTip(1, plain_tip(job.input))
            item.setToolTip(4, plain_tip(job.output))
            self.addTopLevelItem(item)
            if job.id == current:
                self.setCurrentItem(item)

    def selected_id(self) -> str | None:
        item = self.currentItem()
        return item.data(0, JOB_ROLE) if item else None

    def selected_job(self) -> Job | None:
        return self.svc.jobs.jobs.get(self.selected_id())

    def _menu(self, pos) -> None:
        item = self.itemAt(pos)
        if item is None:
            return
        self.setCurrentItem(item)
        menu = self.build_menu(self.svc.jobs.jobs.get(item.data(0, JOB_ROLE)))
        if menu is not None:
            menu.exec(self.viewport().mapToGlobal(pos))

    def build_menu(self, job: Job | None) -> QMenu | None:
        if job is None:
            return None
        active = results_mod.is_active(job.state)
        output = Path(job.output)
        menu = QMenu(self)
        menu.addAction(tr("jobs.stop"), lambda: self.svc.jobs.stop(job.id)).setEnabled(active)
        menu.addAction(tr("jobs.viewLog"), lambda: self.showLog.emit(job.id))
        menu.addSeparator()
        menu.addAction(tr("jobs.openResults"), lambda: self.window_.show_results([output])).setEnabled(
            output.is_dir())
        menu.addAction(tr("jobs.openFolder"),
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(output)))).setEnabled(output.is_dir())
        menu.addAction(tr("jobs.openModel"), lambda: self.window_.open_path(job.input)).setEnabled(
            Path(job.input).is_file())
        menu.addAction(tr("jobs.copyOutput"), lambda: QApplication.clipboard().setText(job.output))
        menu.addSeparator()
        menu.addAction(tr("jobs.openCenter"), lambda: self.window_.show_page("simulation"))
        return menu


class LogTail(QWidget):
    """The log of one job, refreshed every second while shown: what the engine prints while it runs, then
    its own log (``simulacao.log``, written when it ends)."""

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.svc = services()
        self.job_id: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.label = ElidedLabel(objectName="muted")
        self.view = LogView(limit=LOG_TAIL)
        self.view.plain.setFrameShape(QFrame.Shape.NoFrame)
        self.view.located.connect(self._locate)
        top = QHBoxLayout()
        top.setContentsMargins(8, 4, 8, 0)
        top.addWidget(self.label, 1)
        top.addWidget(self.view.raw_cb)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)

    def show_job(self, job_id: str | None) -> None:
        self.job_id = job_id
        self.refresh()

    def refresh(self) -> None:
        job = self.svc.jobs.jobs.get(self.job_id) if self.job_id else None
        files = SimulationViewModel.log_files(job) if job is not None else []
        text = f"{Path(job.input).name} · {files[0] if files else tr('logs.none')}" if job else tr("logs.noJobs")
        self.label.setText(text)
        self.label.setToolTip(plain_tip(text))
        self.view.show_file(files[0] if files else None)

    def _locate(self, pointer: str, line: int) -> None:
        job = self.svc.jobs.jobs.get(self.job_id) if self.job_id else None
        if job is not None:
            open_at(self.window_, job.input, pointer, line)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self.refresh()
        self.timer.start()

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.timer.stop()
        super().hideEvent(e)


class BottomPanel(Retranslatable, QFrame):
    closed = Signal()

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("bottomPanel")
        self.window_ = window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget(objectName="bottomTabs")
        self.tabs.setDocumentMode(True)
        self.problems = ProblemsView(window.docs, self._goto_issue)
        self.problems.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.problems.customContextMenuRequested.connect(self._problems_menu)
        self.jobs = JobsList(window)
        self.log = LogTail(window)
        self.jobs.showLog.connect(self.show_log)
        self.tabs.addTab(self.problems, "")
        self.tabs.addTab(self.jobs, "")
        self.tabs.addTab(self.log, "")
        corner = QWidget()
        cl = QHBoxLayout(corner)
        cl.setContentsMargins(0, 0, 8, 0)
        self.check_btn = icon_button("check-model", tr("menu.check"))  # beside Problemas only
        self.check_btn.clicked.connect(lambda: window.check_current())
        cl.addWidget(self.check_btn)
        self.close_btn = icon_button("close", tr("bottom.close"))
        self.close_btn.clicked.connect(self.closed)
        cl.addWidget(self.close_btn)
        self.tabs.currentChanged.connect(lambda _i: self.check_btn.setVisible(self.tabs.currentWidget() is self.problems))
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)
        lay.addWidget(self.tabs)
        window.docs.changed.connect(self.update_counts)
        window.docs.checked.connect(self.update_counts)
        window.docs.pathChanged.connect(self.update_counts)
        self.retranslate()

    @property
    def problem_count(self) -> int:
        return self.problems.count

    def _goto_issue(self, pointer: str, offset) -> None:
        tab = self.window_.current_tab()
        if tab is not None:
            self.window_.show_page("models")
            tab.goto_issue(pointer, offset)

    def _problems_menu(self, pos) -> None:
        menu = self.build_problems_menu(self.problems.itemAt(pos))
        menu.exec(self.problems.viewport().mapToGlobal(pos))

    def build_problems_menu(self, item: QTreeWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        if item is not None and item.data(0, Qt.ItemDataRole.UserRole) is not None:
            menu.addAction(tr("problems.goto"), lambda: self.problems._go(item))
            menu.addAction(tr("problems.copy"), lambda: QApplication.clipboard().setText(
                "\t".join(item.text(c) for c in range(item.columnCount()))))
        menu.addAction(tr("problems.copyAll"), self.copy_all_problems).setEnabled(self.problems.count > 0)
        menu.addSeparator()
        menu.addAction(tr("menu.check"), self.window_.check_current).setEnabled(self.window_.current_tab() is not None)
        return menu

    def copy_all_problems(self) -> None:
        lines = []
        for i in range(self.problems.topLevelItemCount()):
            item = self.problems.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) is not None:
                lines.append("\t".join(item.text(c) for c in range(item.columnCount())))
        QApplication.clipboard().setText("\n".join(lines))

    def show_problems(self) -> None:
        self.tabs.setCurrentWidget(self.problems)

    def show_log(self, job_id: str | None = None) -> None:
        if job_id is None:
            job = self.window_.runs.current_job()
            job_id = job.id if job else self.jobs.selected_id()
        self.log.show_job(job_id)
        self.tabs.setCurrentWidget(self.log)

    def refresh_problems(self) -> None:
        self.problems.refresh()
        self.update_counts()

    def update_counts(self) -> None:
        n = self.problems.count
        self.tabs.setTabText(0, tr("bottom.problems") + (f" ({n})" if n else ""))

    def retranslate(self) -> None:
        self.jobs.refresh()
        self.log.refresh()
        self.tabs.setTabText(1, tr("bottom.jobs"))
        self.tabs.setTabText(2, tr("bottom.log"))
        for button, key in ((self.check_btn, "menu.check"), (self.close_btn, "bottom.close")):
            button.setToolTip(tr(key))
            button.setAccessibleName(tr(key))
        self.update_counts()
