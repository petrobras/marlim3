"""``Breadcrumb``: where you are, one button per level; clicking a level goes there."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from .. import icons
from .icon_label import IconView


class Breadcrumb(QWidget):
    """``set_parts(labels)`` shows the levels; ``activated(index)`` fires when level ``index`` is clicked
    (the last level is where you are, shown as text)."""

    activated = Signal(int)

    def __init__(self, parent: QWidget | None = None, accessible: str = ""):
        super().__init__(parent)
        self.setObjectName("breadcrumb")
        self.setAccessibleName(accessible)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self._parts: list[str] = []

    def parts(self) -> list[str]:
        return list(self._parts)

    def text(self) -> str:
        return " › ".join(self._parts)

    def set_parts(self, labels: list[str]) -> None:
        if labels == self._parts:
            return
        self._parts = list(labels)
        while self._lay.count():
            w = self._lay.takeAt(0).widget()
            if w is not None:
                w.hide()  # until it goes, it would show under the new ones
                w.deleteLater()
        for i, label in enumerate(labels):
            if i:
                self._lay.addWidget(IconView(icons.icon("collapsed", "text_subtle"), 12))
            if i == len(labels) - 1:
                current = QLabel(label, objectName="breadcrumbCurrent")
                current.setTextFormat(Qt.TextFormat.PlainText)
                current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self._lay.addWidget(current)
            else:
                b = QToolButton(objectName="breadcrumbLink")
                b.setText(label)
                b.setAutoRaise(True)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setAccessibleName(label)
                b.clicked.connect(lambda _c=False, n=i: self.activated.emit(n))
                self._lay.addWidget(b)
        self._lay.addStretch(1)
        self.setToolTip(self.text())
