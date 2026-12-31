"""Application-wide services shared by every window.

Settings and their draft, job history and execution, the batch list, the tree
clipboard metadata and the long tools' locks (one TPL/PPL conversion, one study, one
converter run at a time) live here, so several windows (or several views of one document)
stay consistent. One instance per application, on ``AppContext.services``.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, Signal
from PySide6.QtGui import QGuiApplication

from . import preferences as pref
from .blocked_runs import BlockedRuns
from .preferences import Preferences
from .tasks import TaskBusy

from ..core import engines_local
from ..core import settings as settings_mod
from ..core import jobs as jobs_mod
from ..core import tplppl
from ..core.editing import TreeClipboard
from ..core.i18n import tr
from ..core.jobs import Job, JobService
from ..core.settings import Engine, Settings

if TYPE_CHECKING:
    from .tasks import TaskManager

TPLPPL = "tplppl"  # the task-lock name of the TPL/PPL conversion

#: What a ``problem`` is about: a value typed in Parametrização, what a page needs to do what was asked (a path
#: that exists, an option, a model with a file), a file read or written, a tool or a study, a folder of
#: results, the batch, the settings, the run history (and ``blocked_runs.RUN``, the cases that did not start).
VALUE, INPUT, FILE, TOOL = "value", "input", "file", "tool"
RESULTS, BATCH, SETTINGS, HISTORY = "results", "batch", "settings", "history"

log = logging.getLogger(__name__)


def config_dir() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation))


def data_dir() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))


class Services(QObject):
    settingsChanged = Signal()
    draftChanged = Signal()
    jobsChanged = Signal(object)  # Job
    jobOutput = Signal(str, str, str)  # job id, channel, text
    batchChanged = Signal()
    toolStateChanged = Signal()  # TPL/PPL / conversions / study progress
    progress = Signal(str, str)  # tool, message
    notice = Signal(str)
    error = Signal(str)  # told in the window's bar until dismissed
    problem = Signal(str, str)  # what it is about, the message: told until ``settled`` (or dismissed)
    settled = Signal(str, str)  # what it is about, what is left to say: with nothing, the message goes
    cameBack = Signal()  # the user is back from another program, where files may have changed

    def __init__(self, prefs: Preferences | QSettings | None = None, storage: Path | None = None,
                 settings_path: Path | None = None, tasks: TaskManager | None = None):
        super().__init__()
        self._tasks = tasks
        self.prefs = Preferences.of(prefs)
        self.storage = Path(storage) if storage is not None else data_dir()  # job history, batch, draft
        pref.migrate(self.prefs, self.storage)
        self.settings_path = settings_path or (config_dir() / "settings.json")
        self.settings_error: str | None = None
        try:
            self.settings: Settings = settings_mod.load(self.settings_path)
        except settings_mod.SettingsError as e:
            self.settings = Settings()  # never apply a broken file partially
            self.settings_error = str(e)
            log.warning("settings file %s is invalid, defaults in use: %s", self.settings_path, e)
        self.jobs = JobService(
            self.storage,
            on_change=lambda job: self.tasks.call_soon(lambda: self.jobsChanged.emit(job)),
            on_output=lambda job, ch, text: self.tasks.call_soon(lambda: self.jobOutput.emit(job.id, ch, text)),
            discard=to_trash,
            on_history=lambda error: self.tasks.call_soon(lambda: self._history_told(error)),
        )
        self.jobs.parallelism = self.settings.parallelism
        self.clipboard = TreeClipboard()
        self.tasks.locksChanged.connect(self.toolStateChanged)
        self.batchChanged.connect(lambda: self.settled.emit(BATCH, ""))
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.applicationStateChanged.connect(self._state_changed)
        self.blocked = BlockedRuns(self)  # the cases the last run left out

    def _history_told(self, error: str) -> None:
        """The run history can't be written (``error``), or it can again: the runs themselves go on."""
        if error:
            self.problem.emit(HISTORY, tr("jobs.historyNotSaved", error=error))
        else:
            self.settled.emit(HISTORY, "")

    def _state_changed(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.cameBack.emit()

    @property
    def tasks(self) -> TaskManager:
        """The application's task manager (from the context unless one was given)."""
        if self._tasks is None:
            from .context import context

            self._tasks = context().tasks
        return self._tasks

    # ---- settings

    def apply_settings(self, s: Settings) -> None:
        problems = settings_mod.validate(s)
        if problems:
            raise settings_mod.SettingsError("\n".join(problems))
        settings_mod.save(s, self.settings_path)
        self.settings = s
        self.settings_error = None
        self.jobs.set_parallelism(s.parallelism)  # raised: queued jobs start now
        self._draft_path.unlink(missing_ok=True)
        for about in (SETTINGS, INPUT):  # a setting may be what a page needed
            self.settled.emit(about, "")
        self.settingsChanged.emit()
        self.draftChanged.emit()

    def ensure_local_engine(self) -> Engine | None:
        """First start: with no engine configured, the one in ``<UI folder>/engine`` becomes the default.

        Engines the user already has are never touched; a broken settings
        file is left for the user to fix.
        """
        if self.settings_error:
            return None
        cleaned = settings_mod.without_empty_engines(self.settings)
        if cleaned is not self.settings:  # empty rows left by a previous session are dropped
            try:
                self.apply_settings(cleaned)
            except settings_mod.SettingsError:
                return None
            except OSError as e:
                log.warning("the settings can't be saved: %s", e)
                self.settings = cleaned
        if self.settings.engines:
            return None
        exe = engines_local.find_local_engine()
        if exe is None:
            return None
        name = engines_local.suggest_engine_name(exe) or "Marlim 3"
        engine = Engine(settings_mod.make_engine_id(name), name, str(exe), "native", True, True)
        s = dataclasses.replace(self.settings, engines=[engine])
        try:
            self.apply_settings(s)
        except settings_mod.SettingsError:
            return None
        except OSError as e:  # a folder that can't be written: the engine serves this session
            log.warning("the settings can't be saved: %s", e)
            self.settings = s
            self.settingsChanged.emit()
        log.info("bundled engine %s added as the default engine (%s)", name, exe)
        return engine

    def import_settings(self, path: Path) -> Settings:
        """Validate the whole file, then apply globally (nothing applied on error)."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise settings_mod.SettingsError(f"{path}: {e}") from None
        s = settings_mod.from_json(data)
        self.apply_settings(s)
        return s

    @staticmethod
    def export_settings(s: Settings, path: Path, protected: list[Path]) -> None:
        """Save a settings JSON without applying it; never over an open model."""
        target = Path(path).resolve()
        for p in protected:
            if p is not None and Path(p).resolve() == target:
                raise settings_mod.SettingsError(tr("settings.err.overModel"))
        problems = settings_mod.validate(s)
        if problems:
            raise settings_mod.SettingsError("\n".join(problems))
        settings_mod.save(s, target)

    def draft(self) -> Settings:
        """Unapplied form state (incomplete engines included), shared by all windows."""
        data = pref.read_json(self._draft_path)
        if isinstance(data, dict):
            try:
                s = Settings(**{k: v for k, v in data.items() if k != "engines"})
                s.engines = [settings_mod.Engine(**e) for e in data.get("engines", [])]
                return s
            except (ValueError, TypeError):
                pass
        return settings_mod.from_json(self.settings.to_json())

    def save_draft(self, s: Settings) -> None:
        data = s.to_json()["settings"]
        data["engines"] = [e.__dict__ for e in s.engines]
        pref.write_json(self._draft_path, data)
        self.draftChanged.emit()

    def discard_draft(self) -> None:
        self._draft_path.unlink(missing_ok=True)
        self.draftChanged.emit()

    @property
    def has_draft(self) -> bool:
        return self._draft_path.is_file()

    @property
    def _draft_path(self) -> Path:
        return self.storage / pref.DRAFT_FILE

    @property
    def _batch_path(self) -> Path:
        return self.storage / pref.BATCH_FILE

    # ---- batch

    def batch(self) -> list[str]:
        value = pref.read_json(self._batch_path, [])
        return [str(v) for v in value] if isinstance(value, list) else []

    def add_to_batch(self, paths: list[str | Path]) -> int:
        current = self.batch()
        keys = {jobs_mod.path_key(Path(p).resolve()) for p in current}  # case-insensitive on Windows only
        added = 0
        for p in paths:
            path = Path(p)
            if path.suffix.lower() not in (".mr3", ".json") or not path.is_file():
                continue
            key = jobs_mod.path_key(path.resolve())
            if key in keys:
                continue
            keys.add(key)
            current.append(str(path.resolve()))
            added += 1
        pref.write_json(self._batch_path, current)
        self.batchChanged.emit()
        return added

    def remove_from_batch(self, path: str) -> None:
        pref.write_json(self._batch_path, [p for p in self.batch() if p != path])
        self.batchChanged.emit()

    def clear_batch(self) -> None:
        pref.write_json(self._batch_path, [])
        self.batchChanged.emit()

    # ---- TPL/PPL lock (one conversion per application)

    @property
    def tplppl_busy(self) -> bool:
        return self.tasks.busy(TPLPPL)

    def begin_tplppl(self) -> threading.Event:
        tplppl.begin()  # raises Busy (also held by command-line conversions in this process)
        try:
            cancel = self.tasks.acquire(TPLPPL)
        except TaskBusy:
            tplppl.end()
            raise tplppl.Busy(tr("tools.busy")) from None
        self._tool_begins()
        return cancel

    def end_tplppl(self) -> None:
        if self.tasks.busy(TPLPPL):
            self.tasks.release(TPLPPL)
            tplppl.end()

    def cancel_tplppl(self) -> None:
        self.tasks.cancel(TPLPPL)

    # ---- other long tools ("conversion", "study")

    def tool_busy(self, name: str) -> bool:
        return self.tasks.busy(name)

    def begin_tool(self, name: str) -> threading.Event:
        try:
            cancel = self.tasks.acquire(name)
        except TaskBusy:
            raise RuntimeError(tr("tools.busy")) from None
        self._tool_begins()
        return cancel

    def _tool_begins(self) -> None:
        """It has what it needs, and what an earlier try said is history."""
        for about in (INPUT, TOOL):
            self.settled.emit(about, "")

    def end_tool(self, name: str) -> None:
        self.tasks.release(name)

    def cancel_tool(self, name: str) -> None:
        self.tasks.cancel(name)

    def shutdown(self) -> None:
        for name in ("conversion", "study", TPLPPL):
            self.tasks.cancel(name)
        # Bounded wait: the grace period plus the forced kill, so no engine outlives the app.
        self.jobs.stop_all(wait=jobs_mod.STOP_GRACE_SECONDS * 2 + 5)


def services() -> Services:
    """The application's services (``context().services``)."""
    from .context import context

    return context().services


def set_services(s: Services | None) -> None:
    """Install (tests) or drop the application's services."""
    from .context import context

    context().set_services(s)


def job_label(job: Job) -> str:
    return f"{Path(job.input).name} · {job.engine.get('name', job.engine.get('id', ''))}"


def to_trash(path: Path) -> bool:
    """Send ``path`` to the Recycle Bin (the Trash); False where the drive has none (a network share): the
    caller then deletes it."""
    from PySide6.QtCore import QFile

    try:
        return bool(QFile.moveToTrash(str(path)))
    except (RuntimeError, OSError):
        return False
