"""Engine processes: checking an engine (native or WSL), process flags, stopping a process tree."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..i18n import tr
from ..settings import Engine, SettingsError, host_to_wsl, wsl_target
from .common import IS_WINDOWS, STOP_GRACE_SECONDS


@dataclass
class EngineCheck:
    ok: bool
    message: str
    version: str | None = None


def _wsl_base(distribution: str | None) -> list[str]:
    return ["wsl.exe"] + (["-d", distribution] if distribution else []) + ["--exec"]


def _parse_help(text: str, exe: str) -> EngineCheck:
    if not all(re.search(rf"(?:^|\s)-{f}(?:[\s,:=]|$)", text, re.MULTILINE) for f in "idop"):
        return EngineCheck(False, tr("run.err.engineArgs"))
    m = re.search(r"(?:vers[aã]o|version)\s*[:=]?\s*([^\r\n]+)", text, re.IGNORECASE)
    return EngineCheck(True, exe, m.group(1).strip() if m else "unknown")


def check_wsl_engine(engine: Engine, timeout: float = 30.0) -> EngineCheck:
    """WSL engines run only from Windows; the Linux binary is never run as a Windows program."""
    if not IS_WINDOWS:
        return EngineCheck(False, tr("run.err.wslHost"))
    try:
        dist, linux_exe = wsl_target(engine.executable, engine.distribution)
    except SettingsError as e:
        return EngineCheck(False, str(e))
    base = _wsl_base(dist)
    try:
        probe = subprocess.run(
            base + ["sh", "-c", 'if [ ! -e "$1" ]; then echo missing; elif [ -d "$1" ]; then echo dir; '
                    'elif [ ! -x "$1" ]; then echo noexec; else echo ok; fi', "sh", linux_exe],
            capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **_hidden_kwargs())
    except (OSError, subprocess.SubprocessError) as e:
        return EngineCheck(False, tr("run.err.wslUnavailable", error=e))
    verdict = (probe.stdout or b"").decode("utf-8", "replace").strip()
    if probe.returncode != 0 or verdict not in ("ok", "missing", "dir", "noexec"):
        encoding = "utf-16-le" if b"\x00" in (probe.stderr or b"") else "utf-8"
        err = (probe.stderr or probe.stdout or b"").decode(encoding, "replace")
        return EngineCheck(False, tr("run.err.wslUnavailable", error=err.strip() or probe.returncode))
    if verdict == "missing":
        return EngineCheck(False, tr("run.err.engineMissing", path=linux_exe))
    if verdict == "dir":
        return EngineCheck(False, tr("run.err.engineNotFile"))
    if verdict == "noexec":
        return EngineCheck(False, tr("run.err.engineNoExec", path=linux_exe))
    try:
        proc = subprocess.run(base + [linux_exe, "-h"], capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, **_hidden_kwargs())
    except (OSError, subprocess.SubprocessError) as e:
        return EngineCheck(False, tr("run.err.process", error=e))
    text = (proc.stdout or b"").decode("utf-8", "replace") + (proc.stderr or b"").decode("utf-8", "replace")
    return _parse_help(text, linux_exe)


def check_engine(engine: Engine | None, timeout: float = 20.0) -> EngineCheck:
    if engine is None or not engine.executable:
        return EngineCheck(False, tr("bar.run.noEngine"))
    if engine.kind == "wsl":
        return check_wsl_engine(engine)
    exe = Path(engine.executable).expanduser()
    if not exe.is_absolute():
        return EngineCheck(False, tr("run.err.engineRelative", path=engine.executable))
    if not exe.exists():
        return EngineCheck(False, tr("run.err.engineMissing", path=exe))
    if not exe.is_file():
        return EngineCheck(False, tr("run.err.engineNotFile"))
    if not IS_WINDOWS and not os.access(exe, os.X_OK):
        return EngineCheck(False, tr("run.err.engineNoExec", path=exe))
    try:
        proc = subprocess.run(
            [str(exe), "-h"], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
            **_hidden_kwargs(),
        )
        text = (proc.stdout or b"").decode("utf-8", "replace") + (proc.stderr or b"").decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as e:
        return EngineCheck(False, tr("run.err.process", error=e))
    return _parse_help(text, str(exe))


def _hidden_kwargs() -> dict[str, Any]:
    if sys.platform == "win32":  # IS_WINDOWS, spelled so type checkers know the Windows-only flags exist
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _group_kwargs() -> dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def wsl_wrapper(base: list[str]) -> str:
    """The WSL path of ``run-wsl.sh`` (runs the engine in its own process group, stops only that group)."""
    from ...resources import RESOURCES

    dist = base[base.index("-d") + 1] if "-d" in base else None
    return host_to_wsl(str(RESOURCES / "run-wsl.sh"), dist)


def terminate(proc: subprocess.Popen[Any]) -> None:
    """Stop only this job's process group / tree; never by process name."""
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T"], capture_output=True, **_hidden_kwargs())
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.wait(timeout=STOP_GRACE_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, **_hidden_kwargs())
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def stop_wsl(base: list[str], control: str, token: str, proc: subprocess.Popen[Any]) -> None:
    """Stop a WSL job: the wrapper signals only the recorded Linux process group, then the Windows side."""
    try:
        subprocess.run(base + ["bash", wsl_wrapper(base), "--stop", control, token],
                       capture_output=True, timeout=30, stdin=subprocess.DEVNULL, **_hidden_kwargs())
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        terminate(proc)  # the Windows-side wsl.exe tree only
