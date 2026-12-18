"""Logging, the hooks for unhandled errors and the start-up clock (no Qt).

Run: ``uv run pytest tests/test_ui_diagnostics.py``
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import tempfile
import threading
import time
import types

import pytest

from marlim3_ui import diagnostics


@pytest.fixture
def logs(tmp_path):
    """Logging set up in ``tmp_path`` at DEBUG level; removed afterwards."""
    path = diagnostics.setup_logging(tmp_path / "logs", level="DEBUG", console=False)
    yield path
    diagnostics.stop_logging()
    logging.getLogger(diagnostics.LOGGER_NAME).setLevel(logging.NOTSET)


@pytest.fixture
def reports(logs):
    """Hooks installed with a recording ``report``; the previous hooks come back afterwards."""
    received: list[tuple[str, str]] = []
    diagnostics.install_hooks(lambda summary, details: received.append((summary, details)))
    yield received
    diagnostics.uninstall_hooks()


def _text(path) -> str:
    for handler in logging.getLogger(diagnostics.LOGGER_NAME).handlers:
        handler.flush()
    return path.read_text(encoding="utf-8")


def _raised(exc: BaseException):
    try:
        raise exc
    except BaseException as e:  # noqa: BLE001 - the test needs the traceback
        return type(e), e, e.__traceback__


@pytest.mark.parametrize("value, level", [
    ("debug", logging.DEBUG), ("WARNING", logging.WARNING), (" info ", logging.INFO),
    ("", logging.INFO), (None, logging.INFO), ("loud", logging.INFO),
])
def test_log_level_names(value, level):
    assert diagnostics.log_level(value) == level


def test_package_loggers_write_to_a_rotating_file(logs):
    logging.getLogger("marlim3_ui.core.jobs").debug("job 1 queued")
    text = _text(logs)
    assert "job 1 queued" in text and "marlim3_ui.core.jobs" in text and "DEBUG" in text
    handlers = [h for h in logging.getLogger(diagnostics.LOGGER_NAME).handlers if getattr(h, "_marlim3_ui", False)]
    assert len(handlers) == 1
    assert isinstance(handlers[0], logging.handlers.RotatingFileHandler)
    assert handlers[0].maxBytes == diagnostics.MAX_BYTES and handlers[0].backupCount == diagnostics.BACKUPS
    assert diagnostics.log_file() == logs


def test_setting_up_again_replaces_the_handlers(logs, tmp_path):
    other = diagnostics.setup_logging(tmp_path / "other", level="INFO", console=False)
    logging.getLogger("marlim3_ui.ui").info("only here")
    owned = [h for h in logging.getLogger(diagnostics.LOGGER_NAME).handlers if getattr(h, "_marlim3_ui", False)]
    assert len(owned) == 1
    assert "only here" in _text(other)
    assert "only here" not in logs.read_text(encoding="utf-8")


def test_environment_variable_sets_the_level(monkeypatch, tmp_path):
    monkeypatch.setenv(diagnostics.LOG_ENV, "warning")
    try:
        diagnostics.setup_logging(tmp_path, console=False)
        assert logging.getLogger(diagnostics.LOGGER_NAME).level == logging.WARNING
    finally:
        diagnostics.stop_logging()
        logging.getLogger(diagnostics.LOGGER_NAME).setLevel(logging.NOTSET)


@pytest.fixture
def blocked(tmp_path):
    """A path under a regular file: no folder can be created there, not even by root."""
    file = tmp_path / "blocked"
    file.write_text("a file, not a folder", encoding="utf-8")
    yield file
    diagnostics.stop_logging()
    logging.getLogger(diagnostics.LOGGER_NAME).setLevel(logging.NOTSET)


def test_an_unwritable_folder_logs_to_the_temporary_folder(blocked, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    path = diagnostics.setup_logging(blocked / "logs", level="INFO", console=False)
    assert path == tmp_path / "tmp" / diagnostics.FALLBACK_FOLDER / diagnostics.LOG_FILE
    assert diagnostics.log_file() == path
    logging.getLogger("marlim3_ui.ui").info("still logged")
    text = _text(path)
    assert f"could not write the log in {blocked / 'logs'}" in text and "still logged" in text


def test_logging_never_stops_the_app(blocked, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(blocked / "tmp"))  # the fallback cannot be written either
    assert diagnostics.setup_logging(blocked / "logs", console=False) is None
    assert diagnostics.log_file() is None
    logging.getLogger("marlim3_ui.ui").error("nowhere to write, and no exception")
    assert "Log file: -" in diagnostics.diagnostic_info()


def test_unhandled_exception_is_logged_and_reported(reports, logs):
    sys.excepthook(*_raised(ValueError("boom\nsecond line")))
    assert len(reports) == 1
    summary, details = reports[0]
    assert summary == "ValueError: boom"
    assert "Traceback" in details and "second line" in details
    text = _text(logs)
    assert "unhandled exception: ValueError: boom" in text and "Traceback" in text


def test_an_exception_that_cannot_print_itself_is_still_reported(reports, logs):
    class Unprintable(Exception):
        def __str__(self):
            raise RuntimeError("no text")

    sys.excepthook(*_raised(Unprintable()))
    summary, details = reports[0]
    assert summary == "Unprintable: <exception str() failed>"
    assert "Unprintable" in details and "unhandled exception: Unprintable" in _text(logs)


def test_exception_in_a_thread_is_reported(reports, logs):
    def work():
        raise RuntimeError("worker failed")

    t = threading.Thread(target=work, name="worker-1")
    t.start()
    t.join()
    assert reports and reports[0][0] == "RuntimeError: worker failed"
    assert "unhandled exception in thread worker-1" in _text(logs)


def test_a_report_that_fails_is_only_logged(logs):
    def broken(_summary, _details):
        raise OSError("no display")

    diagnostics.install_hooks(broken)
    try:
        sys.excepthook(*_raised(KeyError("x")))  # must not raise
    finally:
        diagnostics.uninstall_hooks()
    text = _text(logs)
    assert "unhandled exception: KeyError" in text and "could not report the error" in text


def test_unraisable_exceptions_are_logged_not_reported(reports, logs):
    exc_type, exc, tb = _raised(AttributeError("gone"))
    sys.unraisablehook(types.SimpleNamespace(exc_type=exc_type, exc_value=exc, exc_traceback=tb,
                                             err_msg="Exception ignored in", object="<obj>"))
    assert reports == []
    assert "Exception ignored in" in _text(logs)


def test_keyboard_interrupt_goes_to_the_previous_hook(monkeypatch, logs):
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: seen.append(a[0]))
    received = []
    diagnostics.install_hooks(lambda *a: received.append(a))
    try:
        sys.excepthook(*_raised(KeyboardInterrupt()))
    finally:
        diagnostics.uninstall_hooks()
    assert seen == [KeyboardInterrupt] and received == []


def test_uninstall_restores_the_previous_hooks():
    before = (sys.excepthook, threading.excepthook, sys.unraisablehook)
    diagnostics.install_hooks(lambda *a: None)
    assert sys.excepthook is not before[0]
    diagnostics.install_hooks(lambda *a: None)  # a second install still restores the original hooks
    diagnostics.uninstall_hooks()
    assert (sys.excepthook, threading.excepthook, sys.unraisablehook) == before
    diagnostics.uninstall_hooks()  # harmless when nothing is installed


def test_diagnostic_info_lists_versions_and_the_log_file(logs):
    text = diagnostics.diagnostic_info({"Engines": "3.10.3 (native)"})
    for name in ("Marlim 3 UI:", "Marlim 3 tools:", "Python:", "OS:", "Engines: 3.10.3 (native)"):
        assert name in text
    assert f"Log file: {logs}" in text


@pytest.mark.skipif(sys.platform not in ("linux", "win32"), reason="asked of Windows and Linux only")
def test_the_process_age_is_the_time_since_the_process_started():
    age = diagnostics.process_age()
    assert age is not None and age >= 0.0
    time.sleep(0.05)
    assert diagnostics.process_age() >= age


def test_the_startup_clock_gives_the_time_each_phase_ended(monkeypatch):
    monkeypatch.setattr(diagnostics, "process_age", lambda: 0.25)
    clock = diagnostics.StartupClock()
    assert clock.from_launch and clock.marks == [("python", 0.25)]
    qt = clock.mark("qt")
    ready = clock.mark("ready")
    assert 0.25 <= qt <= ready < 1.0
    assert clock.summary() == f"start-up: ready in {ready:.2f} s (python 0.25, qt {qt:.2f}; seconds since the launch)"


@pytest.mark.parametrize("age", [None, -1.0, 3600.0], ids=["unknown", "negative", "an-old-process"])
def test_without_a_launch_time_the_startup_clock_counts_from_its_creation(monkeypatch, age):
    monkeypatch.setattr(diagnostics, "process_age", lambda: age)
    clock = diagnostics.StartupClock()
    assert not clock.from_launch and clock.marks == []
    assert clock.summary() == "start-up: nothing timed"
    ready = clock.mark("ready")
    assert 0.0 <= ready < 1.0
    assert clock.summary() == f"start-up: ready in {ready:.2f} s (seconds since the start of main())"
