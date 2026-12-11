"""``Switch``: an on/off setting that applies at once (a checkbox is for choices confirmed later)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from ..theme import tokens

TRACK_W, TRACK_H, GAP = 32, 18, 8


class Switch(QAbstractButton):
    """A checkable button drawn as a track and a thumb, with its label on the right."""

    def __init__(self, text: str = "", checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("switch")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text()) + GAP if self.text() else 0
        return QSize(TRACK_W + text_w + 4, max(TRACK_H + 4, fm.height() + 4))

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt API: the label toggles too
        return self.rect().contains(pos)

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        track = QRectF(2, (self.height() - TRACK_H) / 2, TRACK_W, TRACK_H)
        if on:
            fill, edge = (t.accent, t.accent) if enabled else (t.disabled, t.disabled)
        else:
            fill, edge = t.sunken, (t.control_border if enabled else t.separator)
        if self.hasFocus():
            p.setPen(QPen(QColor(t.accent), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-2, -2, 2, 2), TRACK_H / 2 + 2, TRACK_H / 2 + 2)
        p.setPen(QPen(QColor(edge), 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(track, TRACK_H / 2, TRACK_H / 2)
        d = TRACK_H - 6
        x = track.right() - d - 3 if on else track.left() + 3
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent_text if on else (t.muted if enabled else t.disabled)))
        p.drawEllipse(QRectF(x, track.top() + 3, d, d))
        if self.text():
            p.setPen(QColor(t.text if enabled else t.disabled))
            text_rect = self.rect().adjusted(int(track.right()) + GAP, 0, 0, 0)
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()
