"""The activity bar: one icon per page down the left edge, Preferências at the bottom."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QToolButton, QVBoxLayout, QWidget

from ...core.i18n import tr
from ..icons import icon
from ..live import Retranslatable, Themed

# (page name, icon, label key)
PAGES = (
    ("models", "home", "nav.models"),
    ("simulation", "simulation", "app.tab.simulation"),
    ("results", "results", "app.tab.results"),
    ("generator", "generator", "app.tab.generator"),
    ("library", "library", "app.tab.library"),
    ("tools", "tools", "app.tab.tools"),
)
SETTINGS_PAGE = ("settings", "preferences", "prefs.title")  # opens the Preferências dialog


class ActivityBar(Retranslatable, Themed, QFrame):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("activityBar")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        self.icons: dict[str, str] = {}
        for name, ico, _key in PAGES:
            self._add(name, ico)
        self.lay.addStretch(1)
        self._add(*SETTINGS_PAGE[:2], page=False)
        self.apply_theme()
        self.retranslate()

    def _add(self, name: str, ico: str, page: bool = True) -> None:
        b = QToolButton(objectName="activity", checkable=page)
        b.setIconSize(QSize(24, 24))
        b.setFixedSize(QSize(44, 44))
        b.setAutoRaise(True)
        if page:
            self.group.addButton(b)
        self.buttons[name] = b
        self.icons[name] = ico
        self.lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)

    def retranslate(self) -> None:
        for name, _ico, key in PAGES + (SETTINGS_PAGE,):
            self.buttons[name].setToolTip(tr(key))
            self.buttons[name].setAccessibleName(tr(key))

    def apply_theme(self) -> None:
        for name, b in self.buttons.items():
            b.setIcon(icon(self.icons[name], color="text_subtle", active="text"))
