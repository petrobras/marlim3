"""Simulação: the engines to run with, Lote, Status das execuções and Logs.

::

    [banner: Nenhum motor habilitado … [Configurar motor]]     (only without an engine)
    Motores: ☑ Marlim 3.10  ☐ Marlim 3.9 (WSL)
    ┌Lote──────────────────┐┌Status das execuções──────────┬Detalhes┐
    │ Caso [……] [▶] [■]    ││ Mostrar [▾]   [Abrir][■][…]  │        │
    │ [+arquivos][+pasta]  ││ origem motor (● estado) 2:03 │        │
    │ (drop zone or list)  │├Logs──────────────────────────┴────────┤
    │ [remover] [▶ lote][■]││ [run ▾] [file ▾] [filtro] ☑ [abrir]   │
    └──────────────────────┘└───────────────────────────────────────┘

State and rules: ``app/viewmodels/simulation.py``; panels: ``ui/simulation/``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..app.services import services
from ..app.viewmodels.simulation import SimulationViewModel, job_command
from ..core.i18n import tr
from .live import Retranslatable, say
from .simulation.batch import BatchPanel
from .simulation.logs import LogPanel
from .simulation.runs import RunsPanel
from .widgets import Banner, FlowLayout, PaneSplitter, PanesButton, remember_panes

__all__ = ["EngineChecks", "SimulationPage", "job_command"]


class EngineChecks(QWidget):
    """Engine checkboxes; the default enabled engine (or the first enabled one) starts checked."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.lay = FlowLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.boxes: dict[str, QCheckBox] = {}
        services().settingsChanged.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        checked = {k for k, b in self.boxes.items() if b.isChecked()}
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.boxes = {}
        s = services().settings
        default = s.default_engine()
        for e in (e for e in s.engines if e.enabled):
            cb = QCheckBox(e.name + ("  (WSL)" if e.kind == "wsl" else ""))
            cb.setToolTip(e.executable)
            cb.setChecked(e.id in checked if checked else (default is not None and e.id == default.id))
            self.boxes[e.id] = cb
            self.lay.addWidget(cb)

    def selected(self):
        ids = {k for k, b in self.boxes.items() if b.isChecked()}
        return [e for e in services().settings.engines if e.id in ids and e.enabled]


class SimulationPage(Retranslatable, QWidget):
    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        self.svc = services()
        self.vm = SimulationViewModel(self.svc, self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self.banner = Banner()
        lay.addWidget(self.banner)
        engines_row = QHBoxLayout()
        self.engines_label = QLabel()
        self.engines = EngineChecks()
        engines_row.addWidget(self.engines_label)
        engines_row.addWidget(self.engines, 1)
        lay.addLayout(engines_row)

        self.batch_panel = BatchPanel(self.vm, window, self.engines)
        self.status_panel = RunsPanel(self.vm, window)
        self.log_panel = LogPanel(self.vm, window)
        # panes as in a model tab: Lote | Execuções over Log, each hidden and shown again (▥)
        self.right = right = PaneSplitter(Qt.Orientation.Vertical)
        right.add_pane("runs", self.status_panel, 3, scroll=False)
        right.add_pane("log", self.log_panel, 2, scroll=False)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("batch", self.batch_panel, 2)
        self.split.addWidget(right)
        self.split.setStretchFactor(1, 3)
        self.split.setSizes([480, 800])
        lay.addWidget(self.split, 1)
        remember_panes(self.split, self.svc.prefs, "simulation")
        remember_panes(right, self.svc.prefs, "simulation.right")
        self.panels_btn = PanesButton(lambda: [(self.split, "batch"), (right, "runs"), (right, "log"),
                                               (self.status_panel.split, "details")])
        engines_row.addWidget(self.panels_btn)

        # what the tests and the window reach directly
        bp, rp, lp = self.batch_panel, self.status_panel, self.log_panel
        self.case_edit, self.run_btn, self.stop_btn = bp.case_edit, bp.run_btn, bp.stop_btn
        self.batch_list, self.batch_count = bp.batch_list, bp.batch_count
        self.run_batch_btn, self.stop_batch_btn = bp.run_batch_btn, bp.stop_batch_btn
        self.filter, self.table = rp.filter, rp.table
        self.log_job, self.log_file, self.log_filter, self.log_view = lp.log_job, lp.log_file, lp.log_filter, lp.log_view

        rp.table.selectionModel().selectionChanged.connect(self._job_selected)
        self.vm.runs.modelReset.connect(lambda: self.isVisible() and lp.fill_jobs())
        self.svc.settingsChanged.connect(self._engines_changed)
        docs.pathChanged.connect(self._doc_path)
        self._doc_path()
        self.retranslate()

    def _doc_path(self) -> None:
        doc = self.docs.doc
        if doc is not None and doc.path is not None:
            self.case_edit.setText(str(doc.path))

    def _job_selected(self, *_a) -> None:
        job_id = self.status_panel.job_id()
        if job_id is not None and self.log_job.currentData() != job_id:
            self.log_panel.show_job(job_id)

    def _engines_changed(self) -> None:
        if any(e.enabled for e in self.svc.settings.engines):
            self.banner.hide()
        else:
            configure = say(QPushButton(clicked=lambda: self.window_.configure_engine()), setText="start.engine.add")
            self.banner.show_message("warning", tr("sim.noEngines"), [configure])  # the banner owns its buttons

    def show_log(self, job_id: str) -> None:
        self.log_panel.show_job(job_id)

    def focus_batch(self) -> None:
        self.batch_list.setFocus()

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self.log_panel.fill_jobs()
        self.log_panel.timer.start()  # the log tail refreshes while the page is shown

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.log_panel.timer.stop()
        super().hideEvent(e)

    def retranslate(self) -> None:
        self.engines_label.setText(tr("sim.engines"))
        for sp in (self.split, self.right):
            sp.refresh_labels()
        self.engines.reload()
        self._engines_changed()
