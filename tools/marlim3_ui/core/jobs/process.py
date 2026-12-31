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
            # a windowless console engine ignores taskkill without /F: Ctrl+Break reaches its process
            # group (created with CREATE_NEW_PROCESS_GROUP) at once instead of after the whole grace
            try:
                proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
            except (OSError, ValueError, AttributeError):
                pass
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


def stop_wsl(base: list[str], control: str, token: str, proc: subprocess.Popen[Any]) -> bool:
    """Stop a WSL job: the wrapper signals only the recorded Linux process group, then the Windows side.
    False when the wrapper could not confirm the Linux engine stopped (it may still run)."""
    confirmed = False
    try:
        done = subprocess.run(base + ["bash", wsl_wrapper(base), "--stop", control, token],
                              capture_output=True, timeout=45, stdin=subprocess.DEVNULL, **_hidden_kwargs())
        confirmed = done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        terminate(proc)  # the Windows-side wsl.exe tree only
    return confirmed


# ---- engines left by an earlier session (the interface closed or crashed; the engine went on)


def process_start(pid: int | None) -> float | None:
    """When process ``pid`` started (seconds since the epoch), or None when it is not running or unknown.
    Compared with the start recorded for a job, it tells the engine from another process given its pid."""
    if not pid or pid <= 0:
        return None
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            fields = stat.rsplit(")", 1)[1].split()
            if fields[0] in ("Z", "X"):  # a zombie has ended
                return None
            ticks = int(fields[19])  # field 22: start time, clock ticks after boot
            uptime = float(Path("/proc/uptime").read_text().split()[0])
            import time

            return time.time() - uptime + ticks / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError):
            return None
    if IS_WINDOWS:
        return _windows_start(pid)
    try:  # macOS and other POSIX: ps gives the elapsed seconds
        out = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        text = out.stdout.strip()
        if not text:
            return None
        days, _, rest = text.rpartition("-")
        parts = [int(x) for x in rest.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        import time

        return time.time() - ((int(days) if days else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _windows_start(pid: int) -> float | None:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, exited, kernel_t, user_t = (wintypes.FILETIME() for _ in range(4))
        code = wintypes.DWORD()
        if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:  # not STILL_ACTIVE
            return None
        if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_t),
                                      ctypes.byref(user_t)):
            return None
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime  # 100 ns since 1601
        return ticks / 1e7 - 11644473600
    finally:
        kernel.CloseHandle(handle)


START_TOLERANCE = 5.0  # seconds between the recorded start and the process's own


def same_process(pid: int | None, started: float | None) -> bool:
    """``pid`` is still the process that started at ``started`` (None: no start recorded, so unknown)."""
    now = process_start(pid)
    if now is None:
        return False
    return started is None or abs(now - started) <= START_TOLERANCE


def kill_pid(pid: int) -> None:
    """Stop process ``pid`` and its group / tree (an engine started by an earlier session): only it."""
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **_hidden_kwargs())
        else:
            try:
                os.killpg(pid, signal.SIGTERM)  # started with its own session: the group is the pid
            except OSError:
                os.kill(pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        pass
