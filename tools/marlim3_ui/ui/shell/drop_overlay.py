"""The highlight over the window while files are dragged over it (the window opens what is dropped)."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ...core.i18n import tr
from .. import icons
from ..theme import tokens


class DropOverlay(QWidget):
    """A dashed frame over the window while files are dragged over it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def cover(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()

    def paintEvent(self, e) -> None:  # noqa: N802 - Qt API
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        backdrop = QColor(t.bg)
        backdrop.setAlpha(225)  # the page shows through, faintly; the message reads clearly
        p.fillRect(self.rect(), backdrop)
        fill = QColor(t.accent)
        fill.setAlpha(24)
        p.setBrush(fill)
        pen = QPen(QColor(t.accent), 2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(self.rect().adjusted(12, 12, -12, -12), 12, 12)
        icon = QRect(self.width() // 2 - 20, self.height() // 2 - 44, 40, 40)
        icons.icon("drop", "accent").paint(p, icon)
        p.setPen(QColor(t.text))
        p.drawText(QRect(0, icon.bottom() + 12, self.width(), 30), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   tr("start.drop"))
