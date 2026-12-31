"""Logging, hooks for unhandled errors and diagnostic information (no Qt).

* ``setup_logging(folder)`` writes ``marlim3-ui.log`` in ``folder``: a rotating
  file (the current one plus ``BACKUPS`` older ones, ``MAX_BYTES`` each). The
  level comes from ``MARLIM3_UI_LOG`` (``DEBUG``, ``INFO``, ``WARNING``…;
  ``INFO`` by default). Warnings and errors are echoed to a real console.
  Logging never stops the app: a folder that cannot be written is replaced by
  ``fallback_folder()`` (in the temporary folder), and if that fails too the
  package logs to the console only.
* ``install_hooks(report)`` logs every unhandled exception, on the main thread
  or any other, and passes ``(summary, details)`` to ``report`` (the UI shows
  them in a dialog). Unraisable exceptions (raised in ``__del__`` or by the
  garbage collector) are only logged.
* ``watch_crashes(folder)`` keeps the trace of a crash that Python can't catch
  (in Qt or a driver): the next start finds it and says so.
* ``StartupClock`` times the start of the interface, from the launch of the
  process where the system tells it (``process_age``): one log line when the
  window is ready, with the time each phase ended.

Modules log through ``logging.getLogger(__name__)``: every logger of the
package is a child of ``marlim3_ui``, the one configured here.
"""

from __future__ import annotations

import contextlib
import faulthandler
import io
import logging
import logging.handlers
import os
import platform
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from collections.abc import Callable
from typing import Any

LOGGER_NAME = "marlim3_ui"
LOG_FILE = "marlim3-ui.log"
LOG_ENV = "MARLIM3_UI_LOG"
FALLBACK_FOLDER = "marlim3-ui-logs"  # in the temporary folder
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 4
FORMAT = "%(asctime)s %(levelname)-8s [%(threadName)s] %(name)s: %(message)s"
RUNNING = "marlim3-ui-running-"  # + process id and start: where a crash of a running interface is written
CRASH = "marlim3-ui-crash-"  # + time: the trace a crash left
MAX_CRASHES = 5  # traces kept
MAX_START_AGE = 600.0  # seconds: an older process was not just launched (the clock then counts from its creation)

Report = Callable[[str, str], None]  # (summary, details)

log = logging.getLogger(LOGGER_NAME)


def log_level(value: str | None) -> int:
    """The level named by ``value`` (any case); ``INFO`` when empty or unknown."""
    level = logging.getLevelName((value or "").strip().upper())
    return level if isinstance(level, int) else logging.INFO


def _real_console(stream) -> bool:
    """False for the placeholder a windowed build puts in place of a missing console."""
    return stream is not None and not isinstance(stream, io.StringIO)


def fallback_folder() -> Path:
    """Where the log goes when the folder given to ``setup_logging`` cannot be written."""
    return Path(tempfile.gettempdir()) / FALLBACK_FOLDER


def _file_handler(folder: Path) -> logging.Handler:
    folder.mkdir(parents=True, exist_ok=True)
    return logging.handlers.RotatingFileHandler(folder / LOG_FILE, maxBytes=MAX_BYTES, backupCount=BACKUPS,
                                                encoding="utf-8")


def setup_logging(folder: Path, level: str | None = None, console: bool = True) -> Path | None:
    """Log the package to ``folder/marlim3-ui.log``. Calling it again replaces the previous set-up.

    Returns the log file: in ``fallback_folder()`` when ``folder`` cannot be written, and ``None``
    when neither can (the console only).
    """
    logger = logging.getLogger(LOGGER_NAME)
    stop_logging()
    handlers: list[logging.Handler] = []
    path: Path | None = None
    failed: list[tuple[Path, OSError]] = []
    for candidate in (Path(folder), fallback_folder()):
        try:
            handlers.append(_file_handler(candidate))
        except OSError as e:
            failed.append((candidate, e))
            continue
        path = candidate / LOG_FILE
        break
    if console and _real_console(sys.stderr):
        echo = logging.StreamHandler(sys.stderr)
        echo.setLevel(logging.WARNING)
        handlers.append(echo)
    formatter = logging.Formatter(FORMAT)
    for handler in handlers:
        handler.setFormatter(formatter)
        handler._marlim3_ui = True  # type: ignore[attr-defined]  # marks the handlers this function owns
        logger.addHandler(handler)
    logger.setLevel(log_level(level if level is not None else os.environ.get(LOG_ENV)))
    for candidate, error in failed:
        log.warning("could not write the log in %s (%s); logging to %s", candidate, error, path or "the console only")
    return path


def stop_logging() -> None:
    """Detach and close the handlers ``setup_logging`` added (the file is flushed and released)."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in [h for h in logger.handlers if getattr(h, "_marlim3_ui", False)]:
        logger.removeHandler(handler)
        handler.close()


def log_file() -> Path | None:
    """The file the package logs to, or ``None`` before ``setup_logging``."""
    for handler in logging.getLogger(LOGGER_NAME).handlers:
        if getattr(handler, "_marlim3_ui", False) and isinstance(handler, logging.FileHandler):
            return Path(handler.baseFilename)
    return None


def describe(exc_type, exc, tb) -> tuple[str, str]:
    """One-line summary and the full traceback of an exception."""
    try:
        text = str(exc).strip()
    except Exception:  # noqa: BLE001 - the hooks must describe any exception, even one that cannot print itself
        text = "<exception str() failed>"
    first = text.splitlines()[0] if text else ""
    summary = f"{exc_type.__name__}: {first}" if first else exc_type.__name__
    return summary, "".join(traceback.format_exception(exc_type, exc, tb))


class _Hooks:
    """Installed hooks and the ones they replaced (restored by ``uninstall_hooks``)."""

    def __init__(self, report: Report | None):
        self.report = report
        self.previous = (sys.excepthook, threading.excepthook, sys.unraisablehook)
        self.reporting = threading.local()

    def handle(self, where: str, exc_type, exc, tb) -> None:
        summary, details = describe(exc_type, exc, tb)
        log.error("%s: %s", where, summary, exc_info=(exc_type, exc, tb))
        if self.report is None or getattr(self.reporting, "busy", False):
            return  # a report that fails itself is only logged, never reported again
        self.reporting.busy = True
        try:
            self.report(summary, details)
        except Exception:  # noqa: BLE001 - the hook must never raise
            log.exception("could not report the error")
        finally:
            self.reporting.busy = False

    def on_main(self, exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            self.previous[0](exc_type, exc, tb)
            return
        self.handle("unhandled exception", exc_type, exc, tb)

    def on_thread(self, args) -> None:
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "?"
        self.handle(f"unhandled exception in thread {name}", args.exc_type, args.exc_value, args.exc_traceback)

    def on_unraisable(self, args) -> None:
        if args.exc_type is None:
            return
        where = args.err_msg or "unraisable exception"
        log.warning("%s: %r", where, args.object,
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


_hooks: _Hooks | None = None


def install_hooks(report: Report | None = None) -> None:
    """Log unhandled exceptions and pass them to ``report`` (replaces a previous install)."""
    global _hooks
    uninstall_hooks()
    _hooks = _Hooks(report)
    sys.excepthook = _hooks.on_main
    threading.excepthook = _hooks.on_thread
    sys.unraisablehook = _hooks.on_unraisable


def uninstall_hooks() -> None:
    """Restore the hooks that were in place before ``install_hooks``."""
    global _hooks
    if _hooks is None:
        return
    sys.excepthook, threading.excepthook, sys.unraisablehook = _hooks.previous
    _hooks = None


_crash_file: Any = None


def crash_traces(folder: Path) -> list[Path]:
    """The traces that crashed interfaces left in ``folder``, renamed after their time: each is found once."""
    from .core.jobs.process import same_process

    found = []
    for file in sorted(folder.glob(RUNNING + "*.txt")):
        try:
            pid, _, started = file.stem.removeprefix(RUNNING).partition("-")
            if same_process(int(pid), float(started) if started else None):
                continue  # another interface, running
            info = file.stat()
            if not info.st_size:  # it was stopped from outside: nothing to tell
                file.unlink()
                continue
            when = time.strftime("%Y%m%d-%H%M%S", time.localtime(info.st_mtime))
            found.append(file.replace(folder / f"{CRASH}{when}-{pid}.txt"))
        except (OSError, ValueError) as e:
            log.warning("could not read the crash file %s: %s", file, e)
    for old in sorted(folder.glob(CRASH + "*.txt"))[:-MAX_CRASHES]:
        with contextlib.suppress(OSError):
            old.unlink()
    return found


def watch_crashes(folder: Path) -> list[Path]:
    """From now on a native crash writes what each thread was doing to a file in ``folder``. Returns the traces
    of earlier crashes not told yet. Never fatal."""
    global _crash_file
    from .core.jobs.process import process_start

    end_crash_watch()
    found = crash_traces(folder)
    for path in found:
        log.error("the interface crashed in an earlier session: %s", path)
    try:
        started = process_start(os.getpid())
        name = f"{RUNNING}{os.getpid()}" + (f"-{started:.0f}" if started is not None else "")
        _crash_file = open(folder / f"{name}.txt", "w", encoding="utf-8")
        faulthandler.enable(_crash_file, all_threads=True)
    except (OSError, ValueError, RuntimeError) as e:
        log.warning("a crash would leave no trace: %s", e)
    return found


def end_crash_watch() -> None:
    """A normal end: the file, empty or with errors the system recovered from, goes."""
    global _crash_file
    if _crash_file is None:
        return
    faulthandler.disable()
    _crash_file.close()
    with contextlib.suppress(OSError):
        os.unlink(_crash_file.name)
    _crash_file = None


def diagnostic_info(extra: dict[str, str] | None = None) -> str:
    """Versions and platform, one ``name: value`` per line, for bug reports."""
    from . import __version__
    from .resources import marlim3_version

    rows = {
        "Marlim 3 UI": __version__,
        "Marlim 3 tools": marlim3_version(),  # the engine repository's version, also the converter's
        "Python": f"{platform.python_version()} ({platform.python_implementation()})",
        "OS": platform.platform(),
        "Frozen build": "yes" if getattr(sys, "frozen", False) else "no",
    }
    rows.update(extra or {})
    path = log_file()
    rows["Log file"] = str(path) if path else "-"
    return "\n".join(f"{k}: {v}" for k, v in rows.items())


def process_age() -> float | None:
    """Seconds since the system started this process (before Python loaded), or ``None`` where that cannot be
    read (only Windows and Linux are asked)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            kernel32.GetProcessTimes.restype = wintypes.BOOL
            times = [wintypes.FILETIME() for _ in range(4)]  # creation, exit, kernel and user time
            if not kernel32.GetProcessTimes(kernel32.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
                return None
            created = (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) / 1e7  # seconds since 1601 (UTC)
            return time.time() - (created - 11_644_473_600)  # 1601 to 1970
        if sys.platform.startswith("linux"):
            with open("/proc/self/stat", encoding="ascii") as f:
                fields = f.read().rpartition(")")[2].split()  # after the command name, which may hold spaces
            with open("/proc/uptime", encoding="ascii") as f:
                uptime = float(f.read().split()[0])
            return uptime - int(fields[19]) / os.sysconf("SC_CLK_TCK")  # field 22, the start in ticks after boot
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    return None


class StartupClock:
    """The start of the interface: ``mark(name)`` when each phase ends, ``summary()`` for the log.

    Times count from the launch of the process where the system tells it: the first mark, ``python``, is
    then the time the process took to reach the clock (the interpreter and the imports before it).
    Elsewhere they count from the creation of the clock, the first thing ``main()`` does.
    """

    def __init__(self) -> None:
        age = process_age()
        now = time.perf_counter()
        if age is None or not 0.0 <= age < MAX_START_AGE:
            age = None  # unknown, or not a process that was just launched
        self.from_launch = age is not None
        self.origin = now - (age or 0.0)
        self.marks: list[tuple[str, float]] = [("python", age)] if age is not None else []

    def elapsed(self) -> float:
        return time.perf_counter() - self.origin

    def mark(self, name: str) -> float:
        """Ends the phase ``name``; returns its time."""
        t = self.elapsed()
        self.marks.append((name, t))
        return t

    def summary(self) -> str:
        """``start-up: ready in 2.31 s (python 0.20, qt 0.45, …; seconds since the launch)``: the last mark,
        then the time each phase before it ended."""
        if not self.marks:
            return "start-up: nothing timed"
        *phases, (last, total) = self.marks
        since = "the launch" if self.from_launch else "the start of main()"
        times = ", ".join(f"{name} {t:.2f}" for name, t in phases)
        return f"start-up: {last} in {total:.2f} s ({times}{'; ' if times else ''}seconds since {since})"
