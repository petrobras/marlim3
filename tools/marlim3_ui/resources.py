"""Locates packaged resources: icons, app icon, and everything the interface reads from the engine repository.

This module is the boundary with the rest of the repository: no other module of the interface names a path
outside ``tools/marlim3_ui`` (``tests/test_ui_engine_contract.py`` checks it). ``ENGINE_FILES`` lists what is
read from the engine tree, where a desktop build puts each file, and ``ENGINE_DIRS`` the folders shipped
beside the executable. Schemas are not duplicated in the package source: in development they are read from
``docs/schemas`` (the canonical copy); a frozen build copies them to ``marlim3_ui/resources/schemas``.
Nothing is ever downloaded.
"""

from __future__ import annotations

from typing import Any

import os
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
RESOURCES = PACKAGE_DIR / "resources"
ICONS = RESOURCES / "icons"
BUILD_ICONS = PACKAGE_DIR / "packaging" / "icons"  # the executable's icon (.ico, .icns), build only
REPO_ROOT = PACKAGE_DIR.parents[1]  # the engine repository, when running from source

# (path from the repository root, folder inside a desktop build): the files the interface reads from the
# engine tree. Renaming one upstream fails tests/test_ui_engine_contract.py first.
ENGINE_FILES: tuple[tuple[str, str], ...] = (
    ("docs/schemas/branch.pt.json", "marlim3_ui/resources/schemas"),  # model editor forms
    ("docs/schemas/branch.en.json", "marlim3_ui/resources/schemas"),
    ("docs/schemas/network.pt.json", "marlim3_ui/resources/schemas"),  # networks of branch models
    ("docs/schemas/network.en.json", "marlim3_ui/resources/schemas"),
    ("docs/schemas/leituraAP.pt.json", "marlim3_ui/resources/schemas"),  # parametric analysis editor
    ("_version.py", "."),  # the repository's version, written in TPL/PPL headers
    ("tools/marlim3/_output_headers.py", "marlim3"),  # TPL/PPL converter, loaded from source (core/tplppl.py)
    ("tools/marlim3/_conversores/_conversor_marlim3_tplppl.py", "marlim3/_conversores"),
    ("tools/marlim3/translations.json", "marlim3"),  # English-key models (core/translation.py)
)
ENGINE_DIRS: tuple[str, ...] = ("demos",)  # shipped beside the executable (core/demos.py)
ENGINE_BINARY_DIR = "tools/marlim3"  # where an engine built in the repository is found (Preferências › Motores)
SCHEMAS_DIR = "docs/schemas"
ENGINE_LICENSE = "LICENSE.md"  # of the whole repository, build only


def _schema_dirs() -> list[Path]:
    dirs = []
    override = os.environ.get("MARLIM3_UI_SCHEMA_DIR")
    if override:
        dirs.append(Path(override))
    dirs.append(RESOURCES / "schemas")
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "marlim3_ui" / "resources" / "schemas")
    dirs.append(REPO_ROOT / SCHEMAS_DIR)
    return dirs


def schema_path(language: str) -> Path | None:
    """``branch.pt.json`` or ``branch.en.json``, or ``None`` when not shipped."""
    name = f"branch.{'en' if language == 'en' else 'pt'}.json"
    for d in _schema_dirs():
        p = d / name
        if p.is_file():
            return p
    return None


def schema_file(name: str) -> Path | None:
    """Another shipped schema by file name (``leituraAP.pt.json``), or ``None``."""
    for d in _schema_dirs():
        p = d / name
        if p.is_file():
            return p
    return None


def icon_path(file_name: str) -> Path | None:
    p = ICONS / file_name
    return p if p.is_file() else None


def app_icon_path() -> Path:
    return RESOURCES / "app-icon.png"


def cursor_path(file_name: str) -> Path | None:
    p = RESOURCES / "cursors" / file_name
    return p if p.is_file() else None


def marlim3_tools_dir() -> Path | None:
    """The ``marlim3`` tools package folder holding the TPL/PPL converter."""
    candidates = [engine_tree_dir()]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "marlim3")
    for d in candidates:
        if (d / "_conversores" / "_conversor_marlim3_tplppl.py").is_file() and (d / "_output_headers.py").is_file():
            return d
    return None


def project_license() -> Path:
    """The repository's licence, which a portable build ships (``devtools/licenses.py``)."""
    return REPO_ROOT / ENGINE_LICENSE


def licenses_dir() -> Path | None:
    """The licence texts of a portable build, beside the executable; None when running from source."""
    folder = Path(sys.executable).resolve().parent / "licenses"
    return folder if getattr(sys, "frozen", False) and folder.is_dir() else None


def ui_demos_dir() -> Path:
    """The interface's own demo models."""
    return RESOURCES / "demos"


def repo_demos_dir() -> Path:
    """The repository's demo models, used when running from source."""
    return REPO_ROOT / ENGINE_DIRS[0]


def engine_tree_dir() -> Path:
    """The repository folder where a locally built engine executable lands."""
    return REPO_ROOT / ENGINE_BINARY_DIR


def ui_version() -> str:
    """The interface's own version: ``tools/marlim3_ui/pyproject.toml`` (a desktop build ships a copy beside
    the package), else ``0+unknown``."""
    import tomllib

    try:
        with open(PACKAGE_DIR / "pyproject.toml", "rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "0+unknown"


def marlim3_version() -> str:
    """The engine repository's version: ``_version.py`` (repository root, or the frozen bundle), else the
    installed distribution's metadata, else ``0+unknown``."""
    meipass = getattr(sys, "_MEIPASS", None)
    f = Path(meipass) / "_version.py" if meipass else REPO_ROOT / "_version.py"
    try:
        ns: dict[str, Any] = {}
        exec(compile(f.read_text(encoding="utf-8"), str(f), "exec"), ns)
        return str(ns["__version__"])
    except (OSError, KeyError, SyntaxError):
        pass
    try:
        from importlib.metadata import version

        return version("marlim3")
    except Exception:  # noqa: BLE001 - not installed as a distribution
        return "0+unknown"
