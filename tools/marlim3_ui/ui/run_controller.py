"""Result status, Overview run and TPL/PPL export for the case open in one window."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from ..core import results as results_mod
from ..core import tplppl
from ..core.i18n import tr
from ..core.jobs import Job, JobService
from ..core.results import FolderInspection
from ..core.settings import Settings
from . import tasks
from .launcher import launch
from ..app.services import INPUT, TOOL, services
from .widgets import WhenShown, alive

POLL_MS = 4000


class RunController(QObject):
    statusChanged = Signal()
    jobsChanged = Signal()
    settingsChanged = Signal()
    tplpplChanged = Signal()
    runFailed = Signal(str)  # the case's run failed: the message (the tab shows it until the case runs again)

    def __init__(self, docs, parent: QObject | None = None):
        super().__init__(parent)
        self.docs = docs
        self.svc = services()
        self.state = "pending"
        self.folder: Path | None = None
        self.inspection: FolderInspection | None = None
        self.status_error: str | None = None
        self.planning = False
        self.closed = False  # the tab is going: what was planned no longer starts
        self.engine_id: str | None = None  # the window's engine choice; None = the default engine
        self._request = 0
        self._poll = QTimer(self, interval=POLL_MS)
        self._poll.timeout.connect(self._look_again)
        self._poll.start()
        self._told: object = None  # what ``statusChanged`` last announced
        self._when_shown = WhenShown(parent, self.refresh_status) if isinstance(parent, QWidget) else None  # the tab
        docs.pathChanged.connect(self.refresh_status)
        self.svc.jobsChanged.connect(self._job_changed)
        self.svc.settingsChanged.connect(self._settings_changed)
        self.svc.toolStateChanged.connect(self.tplpplChanged)

    def _look_again(self) -> None:
        """The results on disk, now and then: for a tab in view or with a run under way, else once it is shown."""
        if self._when_shown is None or self.active_job() is not None:
            self.refresh_status()
        else:
            self._when_shown()

    def _tell(self) -> None:
        """``statusChanged``, when something it tells about changed. A run of an earlier session has no output here
        that says how far it is: it is told at each look."""
        engine, job = self.engine, self.current_job()
        now = (self.state, self.folder, self.inspection, self.status_error, self.planning, self.input_path,
               engine.id if engine else None, (job.id, job.state, job.unreconciled) if job else None)
        if now != self._told or (job is not None and job.unreconciled):
            self._told = now
            self.statusChanged.emit()

    # ---- shared state

    @property
    def settings(self) -> Settings:
        return self.svc.settings

    @property
    def jobs(self) -> JobService:
        return self.svc.jobs

    @property
    def settings_error(self) -> str | None:
        return self.svc.settings_error

    @property
    def engine(self):
        if self.engine_id:
            chosen = next((e for e in self.settings.engines if e.id == self.engine_id and e.enabled), None)
            if chosen is not None:
                return chosen
        return self.settings.default_engine()

    def set_engine(self, engine_id: str | None) -> None:
        if engine_id != self.engine_id:
            self.engine_id = engine_id
            self.refresh_status()

    def save_settings(self, settings: Settings) -> None:
        self.svc.apply_settings(settings)

    def _settings_changed(self) -> None:
        self.settingsChanged.emit()
        self.refresh_status()

    # ---- job state for the open case

    @property
    def input_path(self) -> Path | None:
        doc = self.docs.doc
        return doc.path if doc else None

    def current_job(self) -> Job | None:
        if self.input_path is None:
            return None
        engine = self.engine
        return self.jobs.latest_for(self.input_path, engine.id if engine else None)

    def active_job(self) -> Job | None:
        job = self.current_job()
        return job if job and (results_mod.is_active(job.state) or job.unreconciled) else None

    def destination(self) -> Path | None:
        """Last job of the case/default engine, else the configured rule, else the sibling folder."""
        if self.input_path is None:
            return None
        job = self.current_job()
        if job is not None:
            return Path(job.output)
        return results_mod.output_base(self.input_path, self.settings.outputDirectory)

    def _job_changed(self, job: Job) -> None:
        self.jobsChanged.emit()
        mine = self.input_path is not None and Path(job.input) == self.input_path
        if mine and job.state in results_mod.TERMINAL and not job.unreconciled:
            msg = tr("run.finished." + job.state, output=job.output, error=job.error or "")
            (self.runFailed if job.state == "failed" else self.docs.notice).emit(msg)
        if mine or self.input_path is None:
            self.refresh_status()

    def refresh_status(self) -> None:
        folder = self.destination()
        self._request += 1
        request = self._request
        job = self.current_job()
        if folder is None:
            self.folder, self.inspection, self.state = None, None, "pending"
            self._tell()
            return
        if self.folder != folder:
            self.state = "pending"
        self.folder = folder
        active = job.state if job and results_mod.is_active(job.state) else None
        unreconciled = bool(job and job.unreconciled)

        def done(inspection: FolderInspection) -> None:
            if not alive(self) or request != self._request:
                return  # the tab was closed, or a newer request superseded this one
            self.inspection = inspection
            self.status_error = "; ".join(inspection.errors) or None
            self.state = "unreconciled" if unreconciled else results_mod.derive_status(inspection, active)
            self._tell()

        def failed(e: BaseException) -> None:
            if alive(self) and request == self._request:
                self.status_error = str(e)
                self._tell()

        tasks.run(lambda: results_mod.inspect_folder(folder), done, failed)
        self._tell()

    # ---- run (Overview: default engine only)

    def can_run(self) -> tuple[bool, str]:
        if self.input_path is None:
            return False, tr("bar.run.noFile")
        if self.engine is None:
            return False, tr("bar.run.noEngine")
        if self.planning or self.active_job():
            return False, tr("bar.run.active")
        return True, ""

    def run(self, window: QWidget) -> None:
        ok, why = self.can_run()
        if not ok:
            self.docs.error.emit(why)
            return
        self.planning = True
        self.state = "preparing"
        self._tell()

        def finished(_started) -> None:
            self.planning = False
            self.refresh_status()

        if not launch(window, [self.input_path], [self.engine], finished, owner=self):
            finished([])

    def stop(self) -> None:
        job = self.current_job()
        if job and results_mod.is_active(job.state):
            self.jobs.stop(job.id)

    def recover(self, job: Job) -> None:
        self.jobs.recover(job.id)
        self.refresh_status()

    def shutdown(self) -> None:
        self.closed = True
        self._poll.stop()

    # ---- TPL/PPL

    @property
    def tplppl_busy(self) -> bool:
        return self.svc.tplppl_busy

    def result_folder(self, inspection: FolderInspection | None = None) -> Path | None:
        """Folder converted by "Saída TPL/PPL": the case's detected output folder."""
        inspection = inspection or self.inspection
        if inspection and inspection.exists and inspection.dat_files:
            folders = inspection.dat_folders
            return inspection.folder if inspection.folder in folders else folders[0]
        return None

    def export_tplppl(self, window: QWidget) -> None:
        """Saída TPL/PPL: the results read now (not the last poll's, a run may have just written them); when
        there are none, or a conversion is running, says so instead of doing nothing."""
        if self.tplppl_busy:
            self.svc.problem.emit(TOOL, tr("tools.busy"))
            return
        where = self.destination()
        folder = self.result_folder(results_mod.inspect_folder(where)) if where is not None else None
        if folder is None:
            self.svc.problem.emit(INPUT, tr("tplppl.noResults", path=where or "—"))
            return
        export_tplppl(window, [folder])

    def cancel_tplppl(self) -> None:
        self.svc.cancel_tplppl()


def export_tplppl(window: QWidget, folders: list[Path], on_done=None) -> bool:
    """Convert folders in sequence; one conversion per application.

    Each folder keeps its own overwrite confirmation; a failure is reported and
    the next folder continues; cancelling stops the current one and skips the rest.
    """
    svc = services()
    try:
        cancel = svc.begin_tplppl()
    except tplppl.Busy as e:
        svc.problem.emit(TOOL, str(e))
        return False
    queue = list(folders)
    summary: list[tuple[Path, str, str]] = []  # folder, outcome, detail

    def finish() -> None:
        svc.end_tplppl()
        skipped = [(f, "skipped", tr("tplppl.batch.notRun")) for f in queue]
        rows = summary + (skipped if cancel.is_set() else [])
        if len(folders) == 1 and summary:
            f, outcome, detail = summary[0]
            if outcome == "converted":
                svc.notice.emit(tr("tplppl.done", path=f, files=detail))
            elif outcome == "failed":
                svc.problem.emit(TOOL, tr("tplppl.failed", error=detail))
            else:
                svc.notice.emit(detail)
        elif rows:
            text = "\n".join(f"• {f}: {tr('tplppl.batch.' + o)} {d}".rstrip() for f, o, d in rows)
            text = tr("tplppl.batch.summary") + "\n" + text
            if any(o == "failed" for _f, o, _d in rows):
                svc.problem.emit(TOOL, text)
            else:
                svc.notice.emit(text)
        if on_done:
            on_done(rows)

    def next_folder() -> None:
        if cancel.is_set() or not queue:
            return finish()
        folder = queue.pop(0)
        svc.progress.emit("tplppl", tr("tplppl.progress", path=folder))

        def converted(conv: tplppl.Conversion) -> None:
            if cancel.is_set():
                conv.discard()
                summary.append((folder, "cancelled", tr("tplppl.cancelled")))
                return finish()
            if not conv.files:
                conv.discard()
                summary.append((folder, "failed", tr("tplppl.nothing")))
                return next_folder()
            if conv.conflicts:
                listing = "\n".join("• " + n for n in conv.conflicts[:20])
                answer = QMessageBox.warning(
                    window, tr("bar.tplppl"),
                    tr("tplppl.confirm", count=len(conv.conflicts), path=conv.target, files=listing),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    conv.discard()
                    summary.append((folder, "skipped", tr("tplppl.batch.declined")))
                    return next_folder()
            try:
                published = tplppl.publish(conv, cancel)
            except tplppl.Cancelled:
                summary.append((folder, "cancelled", tr("tplppl.cancelled")))
                return finish()
            except OSError as e:
                summary.append((folder, "failed", str(e)))
                return next_folder()
            summary.append((conv.target, "converted", ", ".join(published)))  # named where they went
            next_folder()

        def failed(e: BaseException) -> None:
            if isinstance(e, tplppl.Cancelled):
                summary.append((folder, "cancelled", tr("tplppl.cancelled")))
                return finish()
            if isinstance(e, tplppl.ConversionUnavailable):
                summary.append((folder, "failed", tr("tplppl.unavailable")))
            else:
                summary.append((folder, "failed", f"{e} {getattr(e, 'suggestion', '')}".strip()))
            next_folder()

        def work() -> tplppl.Conversion:  # TPL/PPL go beside the model (.mr3) that wrote the results
            model = results_mod.input_model(folder)
            return tplppl.convert(folder, cancel, destination=model.parent if model is not None else None)

        tasks.run(work, converted, failed)

    next_folder()
    return True
