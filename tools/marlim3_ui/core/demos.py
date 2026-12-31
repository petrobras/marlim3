"""Demo models shipped beside the interface (``<UI folder>/demos``), listed in Arquivo › Demos.

Most are the engine repository's; those of ``resources/demos`` are the interface's own (a network, which the
engine's demos do not have). A desktop build puts both in the same folder.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..resources import repo_demos_dir, ui_demos_dir
from .network import is_network

DEMOS_DIR = "demos"
ENV_DIR = "MARLIM3_DEMOS_DIR"  # overrides the folder (tests, unusual installs)
SUFFIXES = (".mr3",)
SKIP_DIRS = {"reference"}  # reference results, not models


def demos_folder() -> Path | None:
    """``<UI executable folder>/demos`` in a desktop build; the repository's ``demos`` from source."""
    env = os.environ.get(ENV_DIR)
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / DEMOS_DIR
    return repo_demos_dir()


def _is_network(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
        return '"Arquivos"' in text and is_network(json.loads(text))
    except (OSError, ValueError):
        return False


def list_demos(folder: Path | None = None) -> list[tuple[str, list[Path]]]:
    """``[(group, [model, ...]), ...]``: files at the top under ``""``, then one group per sub-folder; of a
    network's folder, the network alone (its branches open from it).

    Only the first level of sub-folders is read; deeper folders hold results.
    """
    if folder is None:
        own = [] if getattr(sys, "frozen", False) or os.environ.get(ENV_DIR) else list_demos(ui_demos_dir())
        return own + list_demos(demos_folder() or Path())
    if folder is None or not folder.is_dir():
        return []

    def models(d: Path) -> list[Path]:
        return sorted((p for p in d.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES),
                      key=lambda p: p.name.casefold())

    groups = []
    top = models(folder)
    if top:
        groups.append(("", top))
    for d in sorted((d for d in folder.iterdir() if d.is_dir() and d.name not in SKIP_DIRS),
                    key=lambda d: d.name.casefold()):
        found = models(d)
        found = [p for p in found if _is_network(p)] or found
        if found:
            groups.append((d.name, found))
    return groups
