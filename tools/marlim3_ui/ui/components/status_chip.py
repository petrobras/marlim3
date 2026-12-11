"""``StatusChip``: the state of a simulation as an icon, a word and a colour (never colour alone).

The icon spins while the run is being prepared or is running. Colours come from the
stylesheet (``QFrame#statusChip[role="…"]`` in ``theme.py``), so a theme switch restyles
the chip at once.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ...core import results as results_mod
from ...core.i18n import tr
from .. import icons
from .icon_label import IconView

SPINNING = ("preparing", "running")


class Spinner(IconView):
    """An ``IconView`` that turns its icon while ``spinning`` (about one turn a second)."""

    def __init__(self, icon: QIcon | None = None, size: int = 16, parent: QWidget | None = None):
        super().__init__(icon, size, parent)
        self.angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._turn)

    def set_spinning(self, on: bool) -> None:
        if on and not self._timer.isActive():
            self._timer.start()
        elif not on:
            self._timer.stop()
            self.angle = 0
            self.update()

    def spinning(self) -> bool:
        return self._timer.isActive()

    def _turn(self) -> None:
        self.angle = (self.angle + 18) % 360
        self.update()

    def hideEvent(self, e) -> None:  # noqa: N802 - Qt API: no timer while nobody sees it
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, e) -> None:  # noqa: N802 - Qt API
        if not self.angle:
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c = QRectF(self.rect()).center()
        p.translate(c)
        p.rotate(self.angle)
        p.translate(-c)
        self.icon().paint(p, self.rect(), Qt.AlignmentFlag.AlignCenter)
        p.end()


class StatusChip(QFrame):
    """``set_state(state, error)`` with a state of ``core.results.DISPLAY`` (``pending`` when unknown).
    A click emits ``clicked`` (the bar opens the run and its log)."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("statusChip")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 10, 2)
        lay.setSpacing(6)
        self.spinner = Spinner(size=14)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.spinner)
        lay.addWidget(self.label)
        self._state = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_state("pending")

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def set_state(self, state: str, error: str | None = None) -> None:
        if state not in results_mod.DISPLAY:
            state = "pending"
        name, role, key = results_mod.DISPLAY[state]
        self._state = state
        self.spinner.setIcon(icons.icon(name, role))
        self.spinner.set_spinning(state in SPINNING and self.isVisible())
        self.label.setText(tr(key))
        self.setAccessibleName(tr(key))
        self.setToolTip(tr(key) + (f"\n{tr('status.error', error=error)}" if error else ""))
        if self.property("role") != role:
            self.setProperty("role", role)
            self.style().unpolish(self)  # the stylesheet picks the colour from the role
            self.style().polish(self)
            self.label.style().unpolish(self.label)
            self.label.style().polish(self.label)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self.spinner.set_spinning(self._state in SPINNING)

    def state(self) -> str:
        return self._state

    def text(self) -> str:
        return self.label.text()

    def icon_name(self) -> str:
        return results_mod.DISPLAY[self._state][0]
