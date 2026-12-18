"""Optional ``.mr3`` file association.

Offered once; applied only with consent; other associations (``.json``
included) are never touched. Declining is remembered and never asked again.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QWidget

from ..app import preferences as pref
from ..app.preferences import Preferences
from ..core.i18n import tr

PROG_ID = "Marlim3.Model"


def launch_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = Path(sys.executable)
    if sys.platform.startswith("win") and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"
    return [str(exe), "-m", "marlim3_ui"]


def _associate_windows() -> None:
    if sys.platform != "win32":  # also tells type checkers that winreg exists below
        return
    import winreg

    cmd = " ".join(f'"{c}"' if " " in c else c for c in launch_command()) + ' "%1"'
    base = r"Software\Classes"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\.mr3") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, PROG_ID)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\.mr3\OpenWithProgids") as k:
        winreg.SetValueEx(k, PROG_ID, 0, winreg.REG_NONE, b"")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{PROG_ID}") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Marlim 3 model")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{PROG_ID}\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
    try:
        import ctypes

        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:  # noqa: BLE001 - refresh is best effort
        pass


def _associate_linux() -> None:
    from ..resources import app_icon_path

    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    (data / "mime" / "packages").mkdir(parents=True, exist_ok=True)
    (data / "applications").mkdir(parents=True, exist_ok=True)
    (data / "mime" / "packages" / "marlim3-mr3.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
        '  <mime-type type="application/x-marlim3">\n'
        '    <comment>Marlim 3 model</comment>\n'
        '    <sub-class-of type="application/json"/>\n'
        '    <glob pattern="*.mr3"/>\n'
        '  </mime-type>\n</mime-info>\n', encoding="utf-8")
    exec_line = " ".join(f'"{c}"' if " " in c else c for c in launch_command()) + " %f"
    (data / "applications" / "marlim3-ui.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Marlim 3\n"
        f"Exec={exec_line}\nIcon={app_icon_path()}\nMimeType=application/x-marlim3;\n"
        "Categories=Science;Engineering;\nTerminal=false\n", encoding="utf-8")
    for cmd in (["update-mime-database", str(data / "mime")],
                ["update-desktop-database", str(data / "applications")],
                ["xdg-mime", "default", "marlim3-ui.desktop", "application/x-marlim3"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True, timeout=30)


def associate() -> None:
    if sys.platform.startswith("win"):
        _associate_windows()
    elif sys.platform.startswith("linux"):
        _associate_linux()
    else:
        raise OSError(tr("assoc.unsupported"))


def offer_once(parent: QWidget, prefs: Preferences) -> None:
    if prefs.get(pref.ASSOCIATION_OFFERED):
        return
    prefs.set(pref.ASSOCIATION_OFFERED, True)  # recorded before asking: never insist
    answer = QMessageBox.question(parent, tr("assoc.title"), tr("assoc.text"),
                                  QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                  QMessageBox.StandardButton.No)
    if answer == QMessageBox.StandardButton.Yes:
        apply(parent)


def apply(parent: QWidget) -> None:
    try:
        associate()
    except Exception as e:  # noqa: BLE001 - reported to the user
        QMessageBox.warning(parent, tr("assoc.title"), tr("assoc.failed", error=e))
        return
    QMessageBox.information(parent, tr("assoc.title"), tr("assoc.done"))
