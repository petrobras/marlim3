"""Simulação: the batch, the runs and their logs.

* ``BatchModel``: the batch files (``Services.batch()``), with whether each one runs now.
* ``RunsModel``: the jobs of the status table, filtered (running or failed, all, one state),
  with the state's icon and colour role and the elapsed time.
* ``SimulationViewModel``: what may run or stop, adding files to the batch, a job's details,
  its log files and the filtered log tail.

Starting runs needs dialogs (unsaved files, replacing results), so the page calls
``ui/launcher.py`` with the files and engines this view-model gives it.
"""

from __future__ import annotations

from collections.abc import Iterable

from typing import Any

import os
import json
import re
import shlex
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel, QAbstractTableModel, QModelIndex, QObject, QPersistentModelIndex, Qt, Signal,
)

from ...core import results as results_mod
from ...core.i18n import tr
from ...core.jobs import IS_WINDOWS, Job, path_key
from ...core.results import LOG_TAIL_BYTES, read_tail

STATUS_FILTERS = ("all", "runningOrFailed") + results_mod.JOB_STATES  # every run shown by default
MODEL_SUFFIXES = (".mr3", ".json")
MODEL_KEYS = ("configuracaoInicial", "initialConfig")
LOG_NAME = re.compile(r"(?:\.(?:log|txt)|^(?:LogEvento|EventosExternos)\.dat)$", re.IGNORECASE)
PREFERRED_LOGS = ("simulacao.log", "stdout.log", "stderr.log")
COLUMNS = ("input", "engine", "state", "elapsed", "output", "started")

PathRole = Qt.ItemDataRole.UserRole
JobIdRole = Qt.ItemDataRole.UserRole + 1
StateRole = Qt.ItemDataRole.UserRole + 2  # (icon name, colour role, label key) of ``results.DISPLAY``
RunningRole = Qt.ItemDataRole.UserRole + 3


def is_model_file(path: Path) -> bool:
    """True when the JSON in ``path`` has the keys of a model, in Portuguese or English."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and any(isinstance(data.get(k), dict) for k in MODEL_KEYS)


def model_files(folder: Path) -> list[Path]:
    """The models directly in ``folder`` (not recursive). Many other files are JSON: tables of parametric
    analysis, configurations of studies, library profiles."""
    return sorted(folder.glob("*.mr3")) + [p for p in sorted(folder.glob("*.json")) if is_model_file(p)]


def elapsed(job: Job, now: datetime | None = None) -> str:
    """``1:02:03`` or ``2:03`` from the start to the end (or to now while it runs); "" before it starts."""
    try:
        start = datetime.fromisoformat(job.startedAt) if job.startedAt else None
        end = datetime.fromisoformat(job.finishedAt) if job.finishedAt else None
    except ValueError:
        return ""
    if start is None:
        return ""
    if end is None:
        if not results_mod.is_active(job.state):
            return ""
        end = now or datetime.now(start.tzinfo)
    seconds = max(0, int((end - start).total_seconds()))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def job_command(job: Job) -> str:
    """The command line of a job, quoted for a shell."""
    args = [str(a) for a in job.args]
    exe = str(job.engine.get("executable") or "")
    if exe and (not args or args[0] != exe):
        args.insert(0, exe)
    return subprocess.list2cmdline(args) if IS_WINDOWS else shlex.join(args)


def display(job: Job) -> tuple[str, str, str]:
    state = "unreconciled" if job.unreconciled else job.shown_state
    return results_mod.DISPLAY.get(state, results_mod.DISPLAY["pending"])


class BatchModel(QAbstractListModel):
    def __init__(self, svc: Any, parent: QObject | None = None):
        super().__init__(parent)
        self.svc = svc
        self.files: list[str] = []
        self.active: set[str] = set()
        self.reload()

    def reload(self) -> None:
        self.beginResetModel()
        self.files = list(self.svc.batch())
        self.active = self.svc.jobs.active_inputs()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(self.files)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        f = self.files[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return Path(f).name
        if role in (Qt.ItemDataRole.ToolTipRole, PathRole):
            return f
        if role == RunningRole:
            return path_key(Path(f)) in self.active
        return None


class RunsModel(QAbstractTableModel):
    def __init__(self, svc: Any, parent: QObject | None = None):
        super().__init__(parent)
        self.svc = svc
        self.filter = STATUS_FILTERS[0]
        self.jobs: list[Job] = []
        self.reload()

    def set_filter(self, key: str) -> None:
        self.filter = key
        self.reload()

    def filtered(self) -> list[Job]:
        jobs: list[Job] = self.svc.jobs.visible()
        if self.filter == "runningOrFailed":
            return [j for j in jobs if j.state in ("running", "failed") or j.unreconciled]
        if self.filter == "all":
            return jobs
        return [j for j in jobs if j.state == self.filter]

    def reload(self) -> None:
        self.beginResetModel()
        self.jobs = self.filtered()
        self.endResetModel()

    def tick(self) -> None:
        """Running jobs: their elapsed time moved on."""
        rows = [r for r, j in enumerate(self.jobs) if results_mod.is_active(j.state)]
        col = COLUMNS.index("elapsed")
        for r in rows:
            i = self.index(r, col)
            self.dataChanged.emit(i, i, [Qt.ItemDataRole.DisplayRole])

    def row_of(self, job_id: str) -> int:
        return next((r for r, j in enumerate(self.jobs) if j.id == job_id), -1)

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(self.jobs)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation,  # noqa: N802 - Qt API
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr("sim.col." + COLUMNS[section])
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        job = self.jobs[index.row()]
        col = COLUMNS[index.column()]
        if role == JobIdRole:
            return job.id
        if role == StateRole:
            return display(job)
        if role == Qt.ItemDataRole.DisplayRole:
            return {"input": Path(job.input).name, "engine": job.engine.get("name", ""), "state": tr(display(job)[2]),
                    "elapsed": elapsed(job), "output": job.output,
                    "started": (job.startedAt or "").replace("T", " ")[:19]}[col]
        if role == Qt.ItemDataRole.ToolTipRole:
            return job.input if col == "input" else self.data(index)
        if role == Qt.ItemDataRole.TextAlignmentRole and col == "elapsed":
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class SimulationViewModel(QObject):
    changed = Signal()  # enabled states may have changed (batch, jobs or the chosen case)

    def __init__(self, svc: Any, parent: QObject | None = None):
        super().__init__(parent)
        self.svc = svc
        self.case = ""
        self.batch = BatchModel(svc, self)
        self.runs = RunsModel(svc, self)
        svc.batchChanged.connect(self._batch_changed)
        svc.jobsChanged.connect(self._jobs_changed)

    def _batch_changed(self, *_a: object) -> None:
        self.batch.reload()
        self.changed.emit()

    def _jobs_changed(self, *_a: object) -> None:
        self.batch.reload()
        self.runs.reload()
        self.changed.emit()

    # ---- what may run or stop

    def set_case(self, text: str) -> None:
        self.case = text.strip()
        self.changed.emit()

    def case_path(self) -> tuple[Path | None, str]:
        """The chosen case, or why it cannot run."""
        if not self.case:
            return None, tr("bar.run.noFile")
        p = Path(self.case)
        return (p, "") if p.is_file() else (None, tr("sim.case.missing", path=p))

    def can_run_case(self) -> bool:
        return bool(self.case)

    def can_stop_case(self) -> bool:
        return bool(self.case) and path_key(Path(self.case)) in self.svc.jobs.active_inputs()

    def can_run_batch(self) -> bool:
        return bool(self.svc.batch())

    def can_stop_batch(self) -> bool:
        active = self.svc.jobs.active_inputs()
        return any(path_key(Path(f)) in active for f in self.svc.batch())

    def stop_inputs(self, inputs: Iterable[str | Path]) -> None:
        for f in inputs:
            for job in self.svc.jobs.active_for(Path(f)):
                self.svc.jobs.stop(job.id)

    def batch_files(self) -> tuple[list[Path], list[Path]]:
        """The batch files that exist, and those that are missing."""
        files = [Path(f) for f in self.svc.batch()]
        return [f for f in files if f.is_file()], [f for f in files if not f.is_file()]

    # ---- the batch

    def add(self, paths: Iterable[str | Path]) -> tuple[int, int]:
        """Add files and folders (their models, not recursive): (added, offered)."""
        files: list[Path] = []
        for p in map(Path, paths):
            files += model_files(p) if p.is_dir() else [p]
        return self.svc.add_to_batch(files), len(files)

    def add_typed_path(self, text: str) -> str:
        """Add one typed path; the error message, or ""."""
        p = Path(text.strip().strip('"'))
        if not p.is_file() or p.suffix.lower() not in MODEL_SUFFIXES:
            return tr("batch.badPath", path=p)
        self.add([p])
        return ""

    def remove(self, files: Iterable[str]) -> None:
        for f in files:
            self.svc.remove_from_batch(f)

    # ---- a job: details and logs

    def job(self, job_id: str | None) -> Job | None:
        return self.svc.jobs.jobs.get(job_id) if job_id else None

    def details(self, job: Job) -> str:
        lines = [f"{tr('sim.col.input')}: {job.input}",
                 f"{tr('sim.col.engine')}: {job.engine.get('name')} ({job.engine.get('version') or '—'})",
                 f"{tr('sim.col.output')}: {job.output}"]
        if elapsed(job):
            lines.append(f"{tr('sim.col.elapsed')}: {elapsed(job)}")
        if job.error:
            lines.append(f"{tr('sim.error')}: {job.error}")
        if job.exitCode is not None or job.signal:
            lines.append(f"exit: {job.exitCode} {job.signal or ''}".rstrip())
        if job.schemaWarnings:
            lines += ["", tr("sim.schemaWarnings", count=len(job.schemaWarnings))]
            lines += ["  " + w for w in job.schemaWarnings[:50]]
        for ch in ("stdout", "stderr"):
            text = self.svc.jobs.tail(job.id, ch)
            if not text:
                p = Path(job.output) / f"{ch}.log"
                try:
                    text = read_tail(p, 16 * 1024) if p.is_file() else ""
                except OSError:
                    text = ""
            if text:
                lines += ["", f"── {ch} ──", text[-6000:]]
        return "\n".join(lines)

    @staticmethod
    def log_files(job: Job) -> list[Path]:
        """The job's log files, the engine's own log first."""
        folder = Path(job.logDirectory or job.output)
        try:
            names = [e.name for e in os.scandir(folder) if e.is_file() and LOG_NAME.search(e.name)]
        except OSError:
            names = []
        names.sort(key=lambda n: (PREFERRED_LOGS.index(n) if n in PREFERRED_LOGS else len(PREFERRED_LOGS), n))
        return [folder / n for n in names]

    @staticmethod
    def log_text(path: Path, contains: str = "", limit: int = LOG_TAIL_BYTES) -> str:
        try:
            text = read_tail(path, limit)
        except OSError as e:
            return str(e)
        flt = contains.strip().lower()
        return "\n".join(line for line in text.splitlines() if flt in line.lower()) if flt else text
