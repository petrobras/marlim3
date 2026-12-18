"""Arquivo › Recentes and Arquivo › Demos, filled each time they open."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMenu

from ...core.i18n import tr


def fill_recent(menu: QMenu, window) -> None:
    menu.clear()
    recent = [p for p in window.recent_files() if Path(p).exists()]
    if not recent:
        menu.addAction(tr("menu.recent.empty")).setEnabled(False)
    for p in recent:
        menu.addAction(p, lambda _c=False, path=p: window.open_path(path))


def fill_demos(menu: QMenu, window) -> None:
    """Every demo model in ``<UI folder>/demos``: one submenu per demo folder."""
    from ...core import demos

    menu.clear()
    groups = demos.list_demos()
    if not groups:
        folder = demos.demos_folder()
        menu.addAction(tr("menu.demos.empty", folder=str(folder or demos.DEMOS_DIR))).setEnabled(False)
        return
    for group, files in groups:
        target = menu
        if group:  # an explicit parent keeps the submenu alive once this loop moves on
            target = QMenu(group, menu)
            menu.addMenu(target)
        for p in files:
            act = target.addAction(p.name, lambda _c=False, path=p: window.open_path(path))
            act.setToolTip(str(p))
        target.setToolTipsVisible(True)
    menu.addSeparator()
    folder = demos.demos_folder()
    menu.addAction(tr("menu.demos.openFolder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
