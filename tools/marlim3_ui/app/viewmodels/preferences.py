"""Preferências: the rules of the settings form, apart from its widgets.

* ``normalized``: without an explicit default engine, the first enabled one is the default.
* ``with_ids``: engines never saved get an id from their name; saved ids stay stable.
* ``new_engine``: a blank engine row (the first one is the default).
* ``engine_hint``: what is wrong with an executable as it is typed (before Testar motor runs it).
* ``folder_engines``: the engines of ``<UI folder>/engine`` that are not configured yet.
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

from ...core import engines_local
from ...core import settings as settings_mod
from ...core.i18n import tr
from ...core.settings import Engine, Settings

SECTIONS = ("general", "charts", "units", "engines", "execution", "python", "mr2", "data")
SECTION_ICONS = {"general": "settings", "charts": "results", "units": "units", "engines": "engine",
                 "execution": "run", "python": "command", "mr2": "file", "data": "reopen"}


def normalized(s: Settings) -> Settings:
    if s.engines and not any(e.default and e.enabled for e in s.engines):
        first = next((e for e in s.engines if e.enabled), None)
        if first is not None:
            first.default = True
    return s


def with_ids(s: Settings, saved: set[str]) -> Settings:
    s = copy.deepcopy(s)
    taken = [e.id for e in s.engines if e.id in saved]
    for e in s.engines:
        if e.id not in saved and e.name:
            e.id = settings_mod.make_engine_id(e.name, taken)
        taken.append(e.id)
    return s


def new_engine(name: str, exe: str, engines: list[Engine]) -> Engine:
    taken = [e.id for e in engines]
    return Engine(settings_mod.make_engine_id(name or "motor", taken), name, exe, default=not engines)


def engine_hint(executable: str, wsl: bool) -> str:
    """Why ``executable`` will not run, as far as can be told without running it; "" when it looks fine."""
    exe = executable.strip()
    if not exe or wsl:  # a WSL path is checked inside the distribution, by Testar motor
        return ""
    p = Path(exe)
    if p.is_dir():
        return tr("settings.engine.isFolder")
    if not p.is_file():
        return tr("settings.engine.notFound")
    if not sys.platform.startswith("win") and not os.access(p, os.X_OK):
        return tr("settings.engine.notExecutable")
    return ""


def folder_engines(known: list[str]) -> tuple[list[Path], Path | None]:
    """(the engines of the engine folder that are not in ``known``, the folder)."""
    folder = engines_local.engine_folder()
    keys = {str(Path(k)).casefold() for k in known}
    return [p for p in engines_local.list_local_engines(folder) if str(p).casefold() not in keys], folder
