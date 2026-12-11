"""Dados salvos (Preferências): what the interface keeps between sessions, and erasing it.

Everything is kept outside the program folder, so a new (portable) version finds it:

* the preferences (``QSettings``: the registry on Windows, a ``.conf`` file on Linux): the tabs to reopen,
  recent files and result folders, panel sizes, the window position, appearance;
* the run history in the data folder (``jobs/``); the engines in ``settings.json`` (never erased here).

Open windows save their tabs and their position when they close: ``Workspace.forgotten`` and
``Workspace.layout_reset`` stop them from writing back what was just erased.
"""

from __future__ import annotations

from pathlib import Path

from . import identity
from . import preferences as pref
from .preferences import Preferences
from .workspace import Workspace

HISTORY_KEYS = (pref.SESSION_FILES, pref.RECENT_FILES, pref.RESULTS_RECENT)
LAYOUT_GROUPS = ("layout", "window")  # panel sizes and hidden panels; the window's position


def clear_history(prefs: Preferences, workspace: Workspace, keep_pinned: bool = True) -> None:
    """Forget the tabs to reopen, the recent files and the recent result folders (pinned files stay
    unless ``keep_pinned`` is False). The tabs open now are not written back when the window closes."""
    for key in HISTORY_KEYS:
        prefs.remove(key)
    if not keep_pinned:
        prefs.remove(pref.PINNED_FILES)
    workspace.forgotten.update(workspace.session_paths())
    workspace.recentChanged.emit()


def reset_layout(prefs: Preferences, workspace: Workspace) -> None:
    """Panel sizes, hidden panels and the window position back to the defaults (on the next start)."""
    for group in LAYOUT_GROUPS:
        prefs.settings.remove(group)
    workspace.layout_reset = True


def reset_all(prefs: Preferences, workspace: Workspace) -> None:
    """Every preference back to its default (history and layout included); the engines are kept."""
    clear_history(prefs, workspace, keep_pinned=False)
    prefs.settings.clear()
    prefs.settings.setValue(identity.MIGRATED_KEY, "reset")  # not empty: an older version's settings stay out
    workspace.layout_reset = True


def preferences_location(prefs: Preferences) -> str:
    """Where the preferences are: a registry key on Windows, a file elsewhere."""
    return prefs.settings.fileName()


def data_location(storage: Path) -> Path:
    """The data folder: run history and drafts (``Services.storage``)."""
    return Path(storage)
