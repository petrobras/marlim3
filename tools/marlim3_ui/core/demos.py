"""Demo models shipped beside the interface (``<UI folder>/demos``), listed in Arquivo › Demos."""

from __future__ import annotations

import os
import sys
from pathlib import Path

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
    from ..resources import repo_demos_dir

    return repo_demos_dir()


def list_demos(folder: Path | None = None) -> list[tuple[str, list[Path]]]:
    """``[(group, [model, ...]), ...]``: files at the top under ``""``, then one group per sub-folder.

    Only the first level of sub-folders is read; deeper folders hold results.
    """
    folder = folder if folder is not None else demos_folder()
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
        if found:
            groups.append((d.name, found))
    return groups
