"""Status das execuções: the runs table (state as a chip, elapsed time) and a details drawer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QStyle, QToolButton, QStyledItemDelegate, QTableView, QVBoxLayout, QWidget,
)

from ...app.viewmodels.simulation import COLUMNS, STATUS_FILTERS, JobIdRole, StateRole, job_command
from ...core import results as results_mod
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable
from ..theme import mono_font, tokens
from ..widgets import FlowLayout, Panel, PaneSplitter, context_menu, icon_button

TICK_MS = 1000  # elapsed time of running jobs


class StateDelegate(QStyledItemDelegate):
    """The state as a chip: icon and word in the state's colour, inside a rounded outline."""

    def paint(self, painter: QPainter, option, index) -> None:
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(tokens().selection))
        name, role, key = index.data(StateRole)
        colour = QColor(tokens().status(role))
        text = tr(key)
        painter.save()
        painter.setFont(option.font)
        fm = painter.fontMetrics()  # what drawText will use
        w = min(option.rect.width() - 8, fm.horizontalAdvance(text) + 40)
        chip = QRect(option.rect.left() + 4, option.rect.center().y() - 11, w, 22)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(colour)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(chip.adjusted(0, 0, -1, -1), 11, 11)
        icons.icon(name, role).paint(painter, QRect(chip.left() + 8, chip.center().y() - 7, 14, 14))
        painter.drawText(chip.adjusted(28, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         fm.elidedText(text, Qt.TextElideMode.ElideRight, chip.width() - 34))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt API
        return QSize(option.fontMetrics.horizontalAdvance(tr(index.data(StateRole)[2])) + 56, 28)


class RunsPanel(Retranslatable, Panel):
    def __init__(self, vm, window):
        super().__init__(tr("sim.status"))
        self.vm, self.window_ = vm, window
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        row = FlowLayout()
        self.filter_label = QLabel()
        self.filter = QComboBox()
        for key in STATUS_FILTERS:
            self.filter.addItem("", key)
        self.filter.currentIndexChanged.connect(lambda _i: vm.runs.set_filter(self.filter.currentData()))
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.filter_label)
        bl.addWidget(self.filter)
        row.addWidget(box)
        self.results_btn = QPushButton(clicked=self.open_results)
        self.stop_job_btn = QPushButton(clicked=lambda: self.job() and vm.svc.jobs.stop(self.job().id))
        self.more_menu = QMenu(self)  # the rare commands
        self.recover_action = self.more_menu.addAction("", self.recover)
        self.clear_action = self.more_menu.addAction("", self.clear)
        self.more_btn = icon_button("more")
        self.more_btn.setMenu(self.more_menu)
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        for b in (self.results_btn, self.stop_job_btn, self.more_btn):
            row.add_trailing(b)
        lay.addLayout(row)
        self.table = QTableView()
        self.table.setModel(vm.runs)
        self.table.setItemDelegateForColumn(COLUMNS.index("state"), StateDelegate(self.table))
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COLUMNS.index("input"), QHeaderView.Stretch)
        self.table.setTextElideMode(Qt.ElideMiddle)  # a long path keeps its file name
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.doubleClicked.connect(lambda _i: self.open_results())
        context_menu(self.table, self.build_menu)
        self.details_panel = Panel(tr("sim.details"))
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setFont(mono_font())
        self.details_panel.body_layout.addWidget(self.details)
        self.split = PaneSplitter(Qt.Horizontal)  # Detalhes is a drawer: it collapses to a rail
        self.split.addWidget(self.table)
        self.split.add_pane("details", self.details_panel, 2)
        self.split.setStretchFactor(0, 3)
        self.split.set_collapsed("details", True)  # a drawer: closed until asked for
        lay.addWidget(self.split, 1)
        self.body_layout.addWidget(body)
        self._selected: str | None = None  # kept across the model's resets
        vm.runs.modelAboutToBeReset.connect(lambda: setattr(self, "_selected", self.job_id()))
        vm.runs.modelReset.connect(self._reselect)
        self.table.selectionModel().selectionChanged.connect(self.refresh)
        self.timer = QTimer(self, interval=TICK_MS)
        self.timer.timeout.connect(vm.runs.tick)
        self.timer.start()
        self.retranslate()

    # ---- selection

    def job_id(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].data(JobIdRole) if rows else None

    def job(self):
        return self.vm.job(self.job_id())

    def select(self, job_id: str) -> None:
        row = self.vm.runs.row_of(job_id)
        if row >= 0:
            self.table.selectRow(row)

    def _reselect(self) -> None:
        if self._selected is not None:
            self.select(self._selected)
        self.refresh()

    def refresh(self, *_a) -> None:
        job = self.job()
        self.results_btn.setEnabled(job is not None)
        self.stop_job_btn.setEnabled(bool(job and results_mod.is_active(job.state)))
        self.recover_action.setEnabled(bool(job and job.unreconciled))
        self.details.setPlainText(self.vm.details(job) if job is not None else "")

    # ---- commands

    def open_results(self) -> None:
        job = self.job()
        if job is not None:
            self.window_.show_results([Path(job.output)])

    def recover(self) -> None:
        job = self.job()
        if job is None or not job.unreconciled:
            return
        answer = QMessageBox.warning(self, tr("run.recover.button"),
                                     tr("run.recover.confirm", input=job.input, output=job.output),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                     QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.vm.svc.jobs.recover(job.id)

    def clear(self) -> None:
        if QMessageBox.question(self, tr("sim.clear"), tr("sim.clear.confirm")) == QMessageBox.StandardButton.Yes:
            self.vm.svc.jobs.clear_finished()
            self.vm.runs.reload()

    def hide_job(self, job_id: str) -> None:
        self.vm.svc.jobs.hide(job_id)
        self.vm.runs.reload()

    def build_menu(self, pos) -> QMenu | None:
        index = self.table.indexAt(pos)
        if not index.isValid():
            return None
        self.table.selectRow(index.row())
        job = self.job()
        output = Path(job.output)
        menu = QMenu(self)
        menu.addAction(tr("jobs.stop"), lambda: self.vm.svc.jobs.stop(job.id)).setEnabled(
            results_mod.is_active(job.state))
        menu.addAction(tr("sim.details"), lambda: self.split.set_collapsed("details", False))
        menu.addAction(tr("jobs.viewLog"), lambda: self.window_.simulation.show_log(job.id))
        menu.addAction(tr("jobs.openResults"), self.open_results).setEnabled(output.is_dir())
        menu.addAction(tr("jobs.openFolder"),
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(output)))).setEnabled(output.is_dir())
        menu.addAction(tr("jobs.copyCommand"), lambda: QGuiApplication.clipboard().setText(job_command(job)))
        menu.addSeparator()
        menu.addAction(tr("run.recover.button"), self.recover).setEnabled(job.unreconciled)
        menu.addAction(tr("jobs.hide"), lambda: self.hide_job(job.id)).setEnabled(
            job.state in results_mod.TERMINAL and not job.unreconciled)
        return menu

    # ---- language

    def retranslate(self) -> None:
        self.set_title(tr("sim.status"))
        self.details_panel.set_title(tr("sim.details"))
        self.filter_label.setText(tr("sim.filter"))
        for i, key in enumerate(STATUS_FILTERS):
            self.filter.setItemText(i, tr("sim.filter." + key))
        self.results_btn.setText(tr("sim.openResults"))
        self.stop_job_btn.setText(tr("sim.stop"))
        self.stop_job_btn.setIcon(icons.icon("stop", "error"))
        self.recover_action.setText(tr("run.recover.button"))
        self.clear_action.setText(tr("sim.clear"))
        self.more_btn.setToolTip(tr("doc.more"))
        self.more_btn.setAccessibleName(tr("doc.more"))
        self.split.refresh_labels()
        self.vm.runs.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(COLUMNS) - 1)
        self.refresh()
