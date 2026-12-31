"""Small drawings of the flow patterns: a stretch of horizontal pipe, flowing to the right, with the liquid and
the gas as each pattern arranges them (``flow_patterns.DRAWN``)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen

from ..core import flow_patterns as fp
from .design.flow import FlowColors, flow_colors
from .theme import tokens

ASPECT = 2.7  # width of a drawing over its height

# Circles as (x, y, radius), of a pipe 2.7 wide and 1 high.
_BUBBLES = ((0.30, 0.34, 0.10), (0.58, 0.66, 0.08), (0.86, 0.30, 0.09), (1.12, 0.58, 0.11), (1.42, 0.30, 0.08),
            (1.66, 0.70, 0.09), (1.92, 0.40, 0.11), (2.20, 0.66, 0.08), (2.42, 0.32, 0.09))
_WAKE = ((0.24, 0.36, 0.07), (0.38, 0.62, 0.06), (0.52, 0.40, 0.07), (2.44, 0.58, 0.06))  # behind a long bubble
_DROPS = ((0.50, 0.46, 0.055), (1.16, 0.56, 0.06), (1.82, 0.44, 0.055), (2.30, 0.55, 0.05))
_MIST = ((0.24, 0.30, 0.06), (0.50, 0.68, 0.05), (0.74, 0.40, 0.06), (1.00, 0.74, 0.06), (1.22, 0.28, 0.05),
         (1.46, 0.54, 0.06), (1.72, 0.76, 0.05), (1.94, 0.34, 0.06), (2.18, 0.60, 0.05), (2.44, 0.30, 0.06))


def long_bubble(tail: float, nose: float, top: float, bottom: float) -> QPainterPath:
    """A Taylor bubble from ``tail`` to ``nose``: a round nose downstream and a nearly flat tail."""
    r = (bottom - top) / 2
    mid = (top + bottom) / 2
    path = QPainterPath(QPointF(tail + 0.3 * r, top))
    path.lineTo(nose - 1.5 * r, top)
    path.cubicTo(nose - 0.5 * r, top, nose, mid - 0.6 * r, nose, mid)
    path.cubicTo(nose, mid + 0.6 * r, nose - 0.5 * r, bottom, nose - 1.5 * r, bottom)
    path.lineTo(tail + 0.3 * r, bottom)
    path.quadTo(tail, bottom, tail, bottom - 0.4 * r)
    path.lineTo(tail, top + 0.4 * r)
    path.quadTo(tail, top, tail + 0.3 * r, top)
    return path


def _dots(p: QPainter, dots, color: QColor) -> None:
    p.setBrush(color)
    for x, y, r in dots:
        p.drawEllipse(QPointF(x, y), r, r)


def _bubble(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), liquid)
    _dots(p, _BUBBLES, gas)


def _slug(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), liquid)
    p.fillPath(long_bubble(0.72, 2.26, 0.14, 0.78), gas)
    _dots(p, _WAKE, gas)


def _stratified(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), gas)
    path = QPainterPath(QPointF(0, 1))
    path.lineTo(0, 0.54)
    for i in range(3):  # a slightly wavy interface
        x = i * ASPECT / 3
        path.cubicTo(x + ASPECT / 9, 0.48, x + ASPECT * 2 / 9, 0.60, x + ASPECT / 3, 0.54)
    path.lineTo(ASPECT, 1)
    path.closeSubpath()
    p.fillPath(path, liquid)


def _annular(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), liquid)
    path = QPainterPath(QPointF(0, 0.24))
    for i in range(3):
        x = i * ASPECT / 3
        path.cubicTo(x + ASPECT / 9, 0.17, x + ASPECT * 2 / 9, 0.31, x + ASPECT / 3, 0.24)
    path.lineTo(ASPECT, 0.76)
    for i in range(3):
        x = ASPECT - i * ASPECT / 3
        path.cubicTo(x - ASPECT / 9, 0.83, x - ASPECT * 2 / 9, 0.69, x - ASPECT / 3, 0.76)
    path.closeSubpath()
    p.fillPath(path, gas)
    _dots(p, _DROPS, liquid)


def _mist(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), gas)
    _dots(p, _MIST, liquid)


def _transition(p: QPainter, liquid: QColor, gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), liquid)
    for x in (0.12, 1.42):  # torn pockets instead of bullet-shaped bubbles
        path = QPainterPath(QPointF(x, 0.52))
        path.cubicTo(x + 0.05, 0.10, x + 0.35, 0.34, x + 0.50, 0.16)
        path.cubicTo(x + 0.72, 0.02, x + 0.90, 0.26, x + 1.10, 0.40)
        path.cubicTo(x + 1.00, 0.62, x + 0.82, 0.54, x + 0.66, 0.78)
        path.cubicTo(x + 0.46, 0.96, x + 0.30, 0.62, x, 0.52)
        p.fillPath(path, gas)
    _dots(p, ((1.30, 0.74, 0.07), (0.86, 0.86, 0.05), (2.18, 0.86, 0.06)), gas)


def _single(p: QPainter, liquid: QColor, gas: QColor) -> None:
    """One phase only, either: the liquid at one side and the gas at the other."""
    p.fillRect(QRectF(0, 0, ASPECT, 1), gas)
    path = QPainterPath(QPointF(0, 0))
    path.lineTo(ASPECT * 0.60, 0)
    path.lineTo(ASPECT * 0.40, 1)
    path.lineTo(0, 1)
    path.closeSubpath()
    p.fillPath(path, liquid)


def _unknown(p: QPainter, _liquid: QColor, _gas: QColor) -> None:
    p.fillRect(QRectF(0, 0, ASPECT, 1), QColor(tokens().raised))
    p.setPen(QPen(QColor(tokens().text_subtle), 0.07))
    for i in range(-1, 6):
        p.drawLine(QPointF(i * 0.5, 1), QPointF(i * 0.5 + 0.5, 0))
    p.setPen(Qt.PenStyle.NoPen)


_PAINTERS: dict[str, Callable[[QPainter, QColor, QColor], None]] = {
    fp.LIQUID: lambda p, liquid, _gas: p.fillRect(QRectF(0, 0, ASPECT, 1), liquid),
    fp.GAS: lambda p, _liquid, gas: p.fillRect(QRectF(0, 0, ASPECT, 1), gas),
    fp.SINGLE: _single, fp.BUBBLE: _bubble, fp.SLUG: _slug, fp.STRATIFIED: _stratified, fp.ANNULAR: _annular,
    fp.MIST: _mist, fp.TRANSITION: _transition, fp.UNKNOWN: _unknown,
}


def paint_pattern(p: QPainter, x: float, y: float, height: float, pattern: str,
                  colors: FlowColors | None = None) -> None:
    """``pattern`` (a pattern of ``flow_patterns``) drawn ``height`` tall and ``ASPECT`` times as wide."""
    colors = colors or flow_colors(tokens().name)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.scale(height, height)
    pipe = QPainterPath()
    pipe.addRoundedRect(QRectF(0, 0, ASPECT, 1), 0.18, 0.18)
    p.save()
    p.setClipPath(pipe)
    p.setPen(Qt.PenStyle.NoPen)
    _PAINTERS[fp.DRAWN.get(pattern, fp.UNKNOWN)](p, QColor(colors.liquid), QColor(colors.gas))
    p.restore()
    p.setPen(QPen(QColor(colors.wall), 1 / height))
    p.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    p.drawPath(pipe)
    p.restore()
