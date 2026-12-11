"""``SegmentedControl``: two to five mutually exclusive choices shown side by side."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QToolButton, QWidget

from .. import icons


class SegmentedControl(QWidget):
    """``options`` are ``(key, text)`` or ``(key, text, icon)``; ``changed(key)`` fires on a user choice."""

    changed = Signal(str)

    def __init__(self, options, value: str | None = None, parent: QWidget | None = None, accessible: str = ""):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        options = list(options)
        for i, option in enumerate(options):
            key, text, *rest = option
            b = QToolButton(objectName="segment")
            b.setText(text)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAccessibleName(f"{accessible}: {text}" if accessible else text)
            if rest and rest[0]:
                b.setIcon(icons.icon(rest[0], "muted", active="text"))
                b.setIconSize(QSize(16, 16))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text
                                     else Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setProperty("position", "first" if i == 0 else "last" if i == len(options) - 1 else "middle")
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
        if options:
            self.set_value(value if value in self.buttons else options[0][0])

    def value(self) -> str | None:
        return next((k for k, b in self.buttons.items() if b.isChecked()), None)

    def set_value(self, key: str) -> None:
        """Select ``key`` without emitting ``changed``."""
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def set_text(self, key: str, text: str) -> None:
        self.buttons[key].setText(text)
        self.buttons[key].setAccessibleName(text)
