"""Buttons: one way to make each kind, so they look and behave alike everywhere.

* ``button(text, role)``: a push button; ``role`` is ``secondary`` (default), ``primary``
  (the one main action of a screen), ``danger`` (destroys or stops something) or ``ghost``.
* ``icon_button`` / ``ghost_button``: borderless tool buttons (from ``ui.widgets``).
* ``SplitButton``: the main action on the left, related choices in a menu on the right.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QMenu, QPushButton, QToolButton, QWidget

from .. import icons
from ..widgets import ghost_button, icon_button

ROLES = ("secondary", "primary", "danger", "ghost")
__all__ = ["ROLES", "SplitButton", "button", "ghost_button", "icon_button"]


def button(text: str, role: str = "secondary", icon: str | None = None, tooltip: str = "",
           parent: QWidget | None = None) -> QPushButton:
    """A push button of ``role`` (see ``ROLES``) with an optional semantic ``icon``."""
    if role not in ROLES:
        raise ValueError(f"unknown button role: {role}")
    b = QPushButton(text, parent)
    b.setProperty("role", role)
    if icon:
        colour = {"primary": "accent_text", "danger": "error"}.get(role, "text")
        b.setIcon(icons.icon(icon, colour))
        b.setIconSize(QSize(16, 16))
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class SplitButton(QToolButton):
    """Clicking runs the main action; the arrow opens ``menu`` (filled on demand through ``aboutToShow``)."""

    def __init__(self, text: str = "", icon: str | None = None, parent: QWidget | None = None,
                 objectName: str = "splitButton"):  # noqa: N803 - Qt keyword
        super().__init__(parent)
        self.setObjectName(objectName)
        self.setProperty("split", True)
        self.setText(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.setIconSize(QSize(16, 16))
        if icon:
            self.setIcon(icons.icon(icon, "text"))
        self.menu_ = QMenu(self)
        self.setMenu(self.menu_)
