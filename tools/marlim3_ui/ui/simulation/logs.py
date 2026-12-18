"""Logs: one searchable run picker, the run's log files, a line filter and the tail of the log."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from ...app.viewmodels.simulation import display
from ...core.i18n import tr
from .. import icons
from ..components.search_field import SearchField
from ..live import Retranslatable
from ..theme import mono_font
from ..widgets import Panel

LOG_REFRESH_MS = 1000


class LogPanel(Retranslatable, Panel):
    def __init__(self, vm):
        super().__init__(tr("sim.tab.logs"))
        self.vm = vm
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout()
        self.log_job = QComboBox()
        self.log_job.setEditable(True)  # type to find a run: name, engine or state
        self.log_job.setInsertPolicy(QComboBox.NoInsert)
        completer = self.log_job.completer()
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        self.log_job.currentIndexChanged.connect(self.fill_files)
        self.log_job.activated.connect(lambda _i: setattr(self, "file_chosen", False))
        self.log_file = QComboBox()
        self.log_file.currentIndexChanged.connect(self.refresh)
        self.log_file.activated.connect(lambda _i: setattr(self, "file_chosen", True))
        self.file_chosen = False  # keep the user's file; otherwise the preferred log as it appears
        for combo in (self.log_job, self.log_file):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        row.addWidget(self.log_job, 2)
        row.addWidget(self.log_file, 1)
        lay.addLayout(row)
        tools = QHBoxLayout()
        self.log_filter = SearchField(tr("logs.filter"))
        self.log_filter.textChanged.connect(self.refresh)
        self.autoscroll = QCheckBox(checked=True)
        self.open_log_btn = QPushButton(clicked=self.open_log)
        tools.addWidget(self.log_filter, 1)
        tools.addWidget(self.autoscroll)
        tools.addWidget(self.open_log_btn)
        lay.addLayout(tools)
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setFont(mono_font())
        self.log_view.setMaximumBlockCount(20000)
        lay.addWidget(self.log_view, 1)
        self.body_layout.addWidget(body)
        self.timer = QTimer(self, interval=LOG_REFRESH_MS)  # started while the page is shown
        self.timer.timeout.connect(self.refresh)
        self.retranslate()

    def fill_jobs(self) -> None:
        current = self.log_job.currentData()
        self.log_job.blockSignals(True)
        self.log_job.clear()
        for job in self.vm.svc.jobs.visible():
            name, role, key = display(job)
            self.log_job.addItem(icons.icon(name, role),
                                 f"{Path(job.input).name} · {job.engine.get('name')} · {tr(key)}", job.id)
        i = self.log_job.findData(current) if current is not None else -1
        self.log_job.setCurrentIndex(i if i >= 0 else (0 if self.log_job.count() else -1))
        self.log_job.blockSignals(False)
        self.fill_files()

    def fill_files(self, *_a) -> None:
        job = self.vm.job(self.log_job.currentData())
        current = self.log_file.currentData()
        self.log_file.blockSignals(True)
        self.log_file.clear()
        if job is not None:
            for path in self.vm.log_files(job):
                self.log_file.addItem(path.name, str(path))
            i = self.log_file.findData(current) if self.file_chosen else -1
            self.log_file.setCurrentIndex(i if i >= 0 else 0)
        self.log_file.blockSignals(False)
        self.refresh()

    def show_job(self, job_id: str) -> None:
        if job_id != self.log_job.currentData():
            self.file_chosen = False
        self.fill_jobs()
        i = self.log_job.findData(job_id)
        if i >= 0:
            self.log_job.setCurrentIndex(i)

    def refresh(self, *_a) -> None:
        path = self.log_file.currentData()
        seen = (path, self.log_filter.text(), self.log_job.count(), _stamp(path))
        if seen == getattr(self, "_seen", None):
            return  # the timer's tick: nothing changed, nothing read (a network drive stays quiet)
        self._seen = seen
        if not path:
            text = tr("logs.none") if self.log_job.count() else tr("logs.noJobs")
        else:
            text = self.vm.log_text(Path(path), self.log_filter.text())
        if text == self.log_view.toPlainText():
            return
        bar = self.log_view.verticalScrollBar()
        at_end, keep = bar.value() >= bar.maximum() - 2, bar.value()
        self.log_view.setPlainText(text)
        if self.autoscroll.isChecked() or at_end:
            self.log_view.moveCursor(QTextCursor.MoveOperation.End)
        else:
            bar.setValue(keep)

    def open_log(self) -> None:
        path = self.log_file.currentData()
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def retranslate(self) -> None:
        self.set_title(tr("sim.tab.logs"))
        self.log_job.lineEdit().setPlaceholderText(tr("logs.pickRun"))
        self.autoscroll.setText(tr("logs.autoscroll"))
        self.open_log_btn.setText(tr("logs.open"))


def _stamp(path: str | None) -> tuple[int, int] | None:
    """Size and time of a log file: read again only when they change."""
    try:
        st = os.stat(path) if path else None
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns) if st else None
