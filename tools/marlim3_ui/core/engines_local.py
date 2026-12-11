"""The engine shipped beside the interface, and engine names suggested from versions.

A desktop build may carry the engine in an ``engine`` folder next to the UI
executable (``Marlim3-UI/engine/Marlim3-v3.10.3-windows-x64.exe``). At first
start, when no engine is configured yet, that engine becomes the default.

Names are suggested from the version found in the file name, else in its
folder name (``Marlim3-v3.10.3-linux-x64`` → ``3.10.3``); engines run
through WSL get ``_WSL`` (``3.10.3_WSL``). The user may type any name.
"""

from __future__ import annotations

from collections.abc import Iterable

import os
import re
import sys
from pathlib import Path

ENGINE_DIR = "engine"
ENV_DIR = "MARLIM3_ENGINE_DIR"  # overrides the folder (tests, unusual installs)
_VERSION_RE = re.compile(r"(?<![\d.])v?(\d+\.\d+\.\d+)(?![\d.])", re.IGNORECASE)
_SKIP_SUFFIXES = {".txt", ".md", ".json", ".log", ".dll", ".so", ".dylib", ".pdf", ".zip", ".sh", ".bat"}


def engine_folder() -> Path | None:
    """``<UI executable folder>/engine`` in a desktop build; ``$MARLIM3_ENGINE_DIR`` when set."""
    env = os.environ.get(ENV_DIR)
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / ENGINE_DIR
    return None  # running from source: engines are configured by hand


def _is_engine(p: Path, windows: bool) -> bool:
    if not p.is_file() or not p.name.lower().startswith("marlim3"):
        return False
    suffix = p.suffix.lower()
    if windows:
        return suffix == ".exe"
    return suffix not in _SKIP_SUFFIXES and suffix != ".exe"


def list_local_engines(folder: Path | None = None, windows: bool | None = None) -> list[Path]:
    """Every ``Marlim3*`` executable in the engine folder, newest version first."""
    folder = folder if folder is not None else engine_folder()
    if folder is None or not folder.is_dir():
        return []
    windows = sys.platform.startswith("win") if windows is None else windows

    def key(p: Path) -> tuple[tuple[int, ...], str]:
        v = version_from_path(p)
        return (tuple(int(x) for x in v.split(".")) if v else (), p.name)

    return sorted((p for p in folder.iterdir() if _is_engine(p, windows)), key=key, reverse=True)


def find_local_engine(folder: Path | None = None, windows: bool | None = None) -> Path | None:
    """The ``Marlim3*`` executable in the engine folder; the newest version when there are several."""
    folder = folder if folder is not None else engine_folder()
    if folder is None or not folder.is_dir():
        return None
    windows = sys.platform.startswith("win") if windows is None else windows
    found = [p for p in folder.iterdir() if _is_engine(p, windows)]
    if not found:
        return None

    def key(p: Path) -> tuple[tuple[int, ...], str]:
        v = version_from_path(p)
        return (tuple(int(x) for x in v.split(".")) if v else (), p.name)

    return max(found, key=key)


def version_from_path(path: str | Path) -> str | None:
    """``3.10.3`` from ``Marlim3-v3.10.3-linux-x64`` (file name first, then the folders above it)."""
    p = Path(str(path).replace("\\", "/"))
    for part in [p.name] + [q.name for q in p.parents][:3]:
        m = _VERSION_RE.search(part)
        if m:
            return m.group(1)
    return None


def suggest_engine_name(path: str | Path, wsl: bool = False) -> str:
    """Version (``3.10.3``, ``3.10.3_WSL``), else the file name without extension; ``""`` for no path."""
    text = str(path).strip()
    if not text:
        return ""
    base = version_from_path(text) or Path(text.replace("\\", "/")).stem
    return f"{base}_WSL" if wsl else base


def unique_name(name: str, taken: Iterable[str]) -> str:
    """``name``, or ``name (2)``, ``name (3)``… when another engine already uses it."""
    taken = {t.strip().casefold() for t in taken if t}
    if name.casefold() not in taken:
        return name
    n = 2
    while f"{name} ({n})".casefold() in taken:
        n += 1
    return f"{name} ({n})"
