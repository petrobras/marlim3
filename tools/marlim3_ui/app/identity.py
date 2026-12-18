"""The application's identity (organization, name, desktop file id, version) and its one-time migration.

Earlier versions were named "Marlim3 UI". The name decides where QSettings, ``settings.json`` (the
engines) and the user data folder live, so on the first start under the current name the old settings
are copied once (the old copies are left in place, for an older version still installed).
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings

ORGANIZATION = "Marlim3"
APPLICATION = "Marlim 3"
DISPLAY_NAME = "Marlim 3"
DESKTOP_FILE = "marlim3-ui"  # Linux .desktop file id; also the Windows installer's AppId stem
EXECUTABLE = "Marlim3-UI"
PREVIOUS_NAMES = ("Marlim3 UI",)  # application names of earlier versions, same organization
MIGRATED_KEY = "meta/migratedFrom"

log = logging.getLogger(__name__)


def apply(app: QCoreApplication) -> None:
    """Set the identity on ``app`` before anything reads settings or standard paths."""
    from .. import __version__

    app.setOrganizationName(ORGANIZATION)
    app.setApplicationName(APPLICATION)
    app.setApplicationVersion(__version__)
    if hasattr(app, "setApplicationDisplayName"):
        app.setApplicationDisplayName(DISPLAY_NAME)
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName(DESKTOP_FILE)


def is_development() -> bool:
    """True when run from source (not a frozen build): the About box says so."""
    return not getattr(sys, "frozen", False)


def _sibling(folder: Path, name: str) -> Path:
    """``…/<organization>/<name>`` beside ``folder`` (``…/<organization>/<application>``)."""
    return folder.parent / name


def migrate(settings: QSettings, folders: list[Path],
            previous: tuple[QSettings, ...] | None = None, names: tuple[str, ...] = PREVIOUS_NAMES) -> str | None:
    """Copy the settings and folders of an earlier name, once; return that name, or None.

    ``settings`` are the current QSettings; ``folders`` the current config and data folders, each
    ``…/<organization>/<application>``. Nothing happens when the current settings already hold anything.
    """
    if settings.allKeys():
        return None
    olds = previous if previous is not None else tuple(QSettings(ORGANIZATION, n) for n in names)
    for name, old in zip(names, olds):
        keys = old.allKeys()
        old_folders = [_sibling(f, name) for f in folders]
        if not keys and not any(f.is_dir() for f in old_folders):
            continue
        for key in keys:
            settings.setValue(key, old.value(key))
        for src, dest in zip(old_folders, folders):
            if src.is_dir() and not (dest.is_dir() and any(dest.iterdir())):
                try:
                    shutil.copytree(src, dest, dirs_exist_ok=True)
                except OSError as e:  # never fatal: the user starts with defaults for that folder
                    log.warning("could not copy %s to %s: %s", src, dest, e)
        settings.setValue(MIGRATED_KEY, name)
        settings.sync()
        log.info("settings migrated from %r", name)
        return name
    return None
