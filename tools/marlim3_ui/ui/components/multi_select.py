"""``MultiSelect``: choose several items from a menu; the chosen ones show as removable chips.

::

    [Séries ▾] (Temperatura externa ×) (Velocidade externa ×)

The menu stays open while items are ticked, so several can be chosen in one go. ``groups``
separates the items in the menu (ambient conditions, then walls).
"""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QMenu, QToolButton, QWidget

from .. import icons
from ..widgets import FlowLayout, plain_tip


class StayOpenMenu(QMenu):
    """A menu whose checkable items toggle without closing it."""

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt API
        action = self.actionAt(e.position().toPoint())
        if action is not None and action.isCheckable() and action.isEnabled():
            action.trigger()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        action = self.activeAction()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and action is not None and action.isCheckable():
            action.trigger()
            return
        super().keyPressEvent(e)


class MultiSelect(QWidget):
    changed = Signal(object)  # the set of chosen keys

    def __init__(self, title: str, groups: Iterable[Iterable[tuple[str, str]]], selected: Iterable[str] = (),
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.flow = FlowLayout(self)
        self.flow.setContentsMargins(0, 0, 0, 0)
        self.button = QToolButton(objectName="multiSelect")
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.menu = StayOpenMenu(self.button)
        self.button.setMenu(self.menu)
        self.flow.addWidget(self.button)
        self.actions_: dict[str, object] = {}
        self.order: list[str] = []
        chosen = set(selected)
        for n, group in enumerate(groups):
            if n:
                self.menu.addSeparator()
            for key, text in group:
                a = self.menu.addAction(text)
                a.setCheckable(True)
                a.setChecked(key in chosen)
                a.toggled.connect(self._toggled)
                self.actions_[key] = a
                self.order.append(key)
        self.chips: dict[str, QToolButton] = {}
        self.set_title(title)
        self._rebuild()

    # ---- state

    def selected(self) -> set[str]:
        return {k for k, a in self.actions_.items() if a.isChecked()}

    def set_selected(self, keys: Iterable[str]) -> None:
        keys = set(keys)
        for k, a in self.actions_.items():
            a.blockSignals(True)
            a.setChecked(k in keys)
            a.blockSignals(False)
        self._rebuild()
        self.changed.emit(self.selected())

    def set_title(self, title: str) -> None:
        self.title = title
        self.button.setText(f"{title} ▾")
        self.button.setAccessibleName(title)

    def set_text(self, key: str, text: str) -> None:
        self.actions_[key].setText(text)
        if key in self.chips:
            self._label_chip(self.chips[key], key)

    # ---- chips

    def _toggled(self, _on: bool) -> None:
        self._rebuild()
        self.changed.emit(self.selected())

    def _label_chip(self, chip: QToolButton, key: str) -> None:
        text = self.actions_[key].text()
        chip.setText(text)
        chip.setToolTip(plain_tip(text))
        chip.setAccessibleName(text)

    def _rebuild(self) -> None:
        chosen = [k for k in self.order if self.actions_[k].isChecked()]
        for key in list(self.chips):
            if key not in chosen:
                chip = self.chips.pop(key)
                self.flow.removeWidget(chip)
                chip.deleteLater()
        for key in chosen:
            if key not in self.chips:
                chip = QToolButton(objectName="chip")
                chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                chip.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the × after the text
                chip.setIcon(icons.icon("close", "muted", active="text"))
                chip.setIconSize(QSize(12, 12))
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.clicked.connect(lambda _c=False, k=key: self.actions_[k].setChecked(False))
                self._label_chip(chip, key)
                self.chips[key] = chip
        for key in chosen:  # keep the menu's order
            self.flow.removeWidget(self.chips[key])
        for key in chosen:
            self.flow.addWidget(self.chips[key])
            self.chips[key].show()
        self.flow.invalidate()
