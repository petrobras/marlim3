"""Lote: the single case on top, the batch list (a drop zone while empty) and its run buttons."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ...app.services import BATCH, INPUT
from ...app.viewmodels.simulation import PathRole
from ...core.i18n import tr
from .. import icons
from ..components.empty_state import EmptyState
from ..launcher import launch
from ..live import Retranslatable
from ..widgets import Panel, context_menu


class BatchList(QListView):
    """The batch files; Delete removes the selection."""

    def __init__(self, panel: BatchPanel):
        super().__init__()
        self.panel = panel
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setUniformItemSizes(True)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.panel.remove_selected()
            return
        super().keyPressEvent(e)


class BatchPanel(Retranslatable, Panel):
    def __init__(self, vm, window, engines):
        super().__init__(tr("sim.tab.batch"))
        self.vm, self.window_, self.engines = vm, window, engines
        self.setAcceptDrops(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        case = QFormLayout()
        self.case_label = QLabel()
        row = QHBoxLayout()
        self.case_edit = QLineEdit()
        self.case_edit.textChanged.connect(vm.set_case)
        self.case_btn = QPushButton(clicked=self.pick_case)
        self.run_btn = QPushButton(clicked=self.run_case)
        self.run_btn.setProperty("role", "primary")
        self.stop_btn = QPushButton(clicked=lambda: vm.stop_inputs([vm.case]))
        for w, s in ((self.case_edit, 1), (self.case_btn, 0), (self.run_btn, 0), (self.stop_btn, 0)):
            row.addWidget(w, s)
        case.addRow(self.case_label, row)
        lay.addLayout(case)
        lay.addSpacing(8)

        tools = QHBoxLayout()
        self.add_files_btn = QPushButton(clicked=self.add_files)
        self.add_folder_btn = QPushButton(clicked=self.add_folder)
        self.path_edit = QLineEdit()
        self.path_edit.returnPressed.connect(self.add_path)
        self.add_path_btn = QPushButton(clicked=self.add_path)
        tools.addWidget(self.add_files_btn)
        tools.addWidget(self.add_folder_btn)
        tools.addStretch(1)
        lay.addLayout(tools)
        typed = QHBoxLayout()
        typed.addWidget(self.path_edit, 1)
        typed.addWidget(self.add_path_btn)
        lay.addLayout(typed)
        self.batch_list = BatchList(self)
        self.batch_list.setModel(vm.batch)
        self.batch_list.doubleClicked.connect(lambda i: window.open_path(i.data(PathRole)))
        context_menu(self.batch_list, self.build_menu)
        self.empty = EmptyState("drop", compact=True, actions=())
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.batch_list)
        lay.addWidget(self.stack, 1)
        for edit in (self.case_edit, self.path_edit):  # a path refused before was changed
            edit.textChanged.connect(lambda _text: vm.svc.settled.emit(INPUT, ""))
        self.batch_count = QLabel(objectName="muted")  # a row of its own: it wraps as a sentence
        self.batch_count.setWordWrap(True)
        lay.addWidget(self.batch_count)
        bottom = QHBoxLayout()
        self.remove_batch_btn = QPushButton(clicked=self.remove_selected)
        self.run_batch_btn = QPushButton(clicked=self.run_batch)
        self.run_batch_btn.setProperty("role", "primary")
        self.stop_batch_btn = QPushButton(clicked=lambda: vm.stop_inputs(vm.svc.batch()))
        bottom.addWidget(self.remove_batch_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.run_batch_btn)
        bottom.addWidget(self.stop_batch_btn)
        lay.addLayout(bottom)
        self.body_layout.addWidget(body)
        vm.changed.connect(self.refresh)
        self.batch_list.selectionModel().selectionChanged.connect(self.refresh)
        self.retranslate()

    # ---- state

    def refresh(self, *_a) -> None:
        vm = self.vm
        n = vm.batch.rowCount()
        self.stack.setCurrentWidget(self.batch_list if n else self.empty)
        self.batch_count.setText(tr("batch.count", count=n) if n else tr("batch.empty"))
        self.batch_count.setVisible(n > 0)  # the empty state already says it
        self.run_btn.setEnabled(vm.can_run_case())
        self.stop_btn.setEnabled(vm.can_stop_case())
        self.run_batch_btn.setEnabled(vm.can_run_batch())
        self.stop_batch_btn.setEnabled(vm.can_stop_batch())
        self.remove_batch_btn.setEnabled(bool(self.selected_files()))  # only with something to remove

    def selected_files(self) -> list[str]:
        return [i.data(PathRole) for i in self.batch_list.selectionModel().selectedRows()]

    # ---- the single case

    def pick_case(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("dialog.open.title"),
                                              self.case_edit.text() or str(Path.home()), tr("dialog.open.filter"))
        if path:
            self.case_edit.setText(path)

    def run_case(self) -> None:
        case, why = self.vm.case_path()
        if case is None:
            self.vm.svc.problem.emit(INPUT, why)
            return
        launch(self.window_, [case], self.engines.selected())

    # ---- the batch

    def report(self, added: int, offered: int) -> None:
        if offered and not added:
            self.vm.svc.notice.emit(tr("batch.nothingAdded"))
        elif added < offered:
            self.vm.svc.notice.emit(tr("batch.added", added=added, skipped=offered - added))

    def add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("batch.addFiles"), str(Path.home()), tr("dialog.open.filter"))
        if paths:
            self.report(*self.vm.add(paths))

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("batch.addFolder"), str(Path.home()))
        if folder:
            self.report(*self.vm.add([folder]))

    def add_path(self) -> None:
        if not self.path_edit.text().strip():
            return
        error = self.vm.add_typed_path(self.path_edit.text())
        if error:
            self.vm.svc.problem.emit(INPUT, error)
        else:
            self.path_edit.clear()

    def remove_selected(self) -> None:
        self.vm.remove(self.selected_files())

    def run_batch(self) -> None:
        files, missing = self.vm.batch_files()
        self.vm.svc.settled.emit(BATCH, "")
        if missing:
            self.vm.svc.problem.emit(BATCH, tr("batch.missing", files="\n".join(map(str, missing[:10]))))
        if files:
            launch(self.window_, files, self.engines.selected())

    def run_files(self, files: list[Path]) -> None:
        files = [f for f in files if f.is_file()]
        if files:
            launch(self.window_, files, self.engines.selected())

    def build_menu(self, pos) -> QMenu | None:
        index = self.batch_list.indexAt(pos)
        if index.isValid() and not self.batch_list.selectionModel().isSelected(index):
            self.batch_list.setCurrentIndex(index)
        selected = [Path(f) for f in self.selected_files()]
        menu = QMenu(self)
        menu.addAction(tr("batch.menu.runSelected"), lambda: self.run_files(selected)).setEnabled(bool(selected))
        menu.addAction(tr("batch.menu.open"), lambda: [self.window_.open_path(p) for p in selected]).setEnabled(
            any(p.is_file() for p in selected))
        menu.addAction(tr("doc.reveal"), lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(selected[0].parent)))).setEnabled(bool(selected))
        menu.addSeparator()
        menu.addAction(tr("batch.remove"), self.remove_selected).setEnabled(bool(selected))
        menu.addAction(tr("batch.menu.clear"), self.vm.svc.clear_batch).setEnabled(self.vm.batch.rowCount() > 0)
        return menu

    # ---- drops: files and folders (their models, not recursive)

    def dragEnterEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # noqa: N802 - Qt API
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.report(*self.vm.add(paths))
        e.acceptProposedAction()

    # ---- language

    def retranslate(self) -> None:
        self.set_title(tr("sim.tab.batch"))
        self.case_label.setText(tr("sim.case"))
        self.case_edit.setPlaceholderText(tr("sim.case.placeholder"))
        self.case_btn.setText(tr("common.browse"))
        self.run_btn.setText(tr("sim.run"))
        self.run_btn.setIcon(icons.icon("run", "accent_text"))
        self.stop_btn.setText(tr("sim.stop"))
        self.stop_btn.setIcon(icons.icon("stop", "error"))
        self.add_files_btn.setText(tr("batch.addFiles"))
        self.add_folder_btn.setText(tr("batch.addFolder"))
        self.path_edit.setPlaceholderText(tr("batch.path.placeholder"))
        self.add_path_btn.setText(tr("batch.addPath"))
        self.empty.set_text(tr("batch.emptyTitle"), tr("batch.emptyHint"))
        self.remove_batch_btn.setText(tr("batch.remove"))
        self.run_batch_btn.setText(tr("batch.run"))
        self.run_batch_btn.setIcon(icons.icon("run", "accent_text"))
        self.stop_batch_btn.setText(tr("batch.stop"))
        self.stop_batch_btn.setIcon(icons.icon("stop", "error"))
        self.refresh()
