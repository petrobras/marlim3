"""The labels over the picture of the 3D view, drawn with QPainter at the size of the window's text.

A label names a place of the line and gives its pressure, in bold, and its temperature, on a dark plate beside it,
with a dot on the place itself; a piece of equipment says what it does, with a dot of its colour. Plates never cover
one another: each takes the first free side of its place, in the order the labels are given, and one that finds none
leaves only its dot.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QApplication

from ..design.flow import SceneColors
from ..design.tokens import type_points
from .camera import Camera

PAD_X, PAD_Y = 8.0, 4.0  # around the text of a plate, in pixels
RADIUS = 5.0
APART = 5.0  # pixels kept free between two plates
MARGIN = 6.0  # between a plate and the edge of the picture
WIDEST = 24  # characters of a name
DOT = 3.5
SWATCH = 13.0  # the room of a coloured dot before the text of a plate
OPACITY, OVER = 225, 248  # of a plate, up to 255, and of one that goes over others

ABOVE, RIGHT, LEFT = "above", "right", "left"
_SIDES = {ABOVE: ("above", "right", "left", "below"), RIGHT: ("right", "left", "above", "below"),
          LEFT: ("left", "below", "above", "right")}


@dataclass(frozen=True)
class Label:
    at: tuple[float, float, float]  # in the scene
    name: str
    strong: str = ""  # its pressure
    plain: str = ""  # its temperature
    side: str = ABOVE  # where it goes when it can
    reach: float = 0.0  # how far from the place it goes there, in the scene: past what is drawn on that side
    near: float = 0.0  # and on the other sides
    color: str = ""  # of its dot: what a piece of equipment does
    clear: float = 0.0  # around the place, in the scene: kept free of the other plates


@dataclass(frozen=True)
class Placed:
    label: Label
    anchor: QPointF
    plate: QRectF | None  # None: there was no room


@dataclass(frozen=True)
class Fonts:
    plain: QFont
    strong: QFont

    @classmethod
    def of_window(cls) -> Fonts:
        plain = QApplication.font()
        plain.setPointSizeF(type_points("caption", plain.pointSizeF()))
        strong = QFont(plain)
        strong.setWeight(QFont.Weight.Bold)
        return cls(plain, strong)


def _parts(label: Label, fonts: Fonts) -> list[tuple[str, QFont]]:
    name = QFontMetricsF(fonts.plain).elidedText(label.name, Qt.TextElideMode.ElideRight,
                                                 QFontMetricsF(fonts.plain).averageCharWidth() * WIDEST)
    return [(text, font) for text, font in ((name, fonts.plain), (label.strong, fonts.strong),
                                            (label.plain, fonts.plain)) if text]


def _width(parts: Sequence[tuple[str, QFont]]) -> float:
    space = QFontMetricsF(parts[0][1]).horizontalAdvance(" ") * 1.4 if parts else 0.0
    return sum(QFontMetricsF(font).horizontalAdvance(text) for text, font in parts) + space * (len(parts) - 1)


def _candidates(label: Label, anchor: QPointF, wide: float, tall: float, pixel: float,
                room: QRectF) -> Iterable[QRectF]:
    """Where the plate can go: at each side, a little aside to fit in ``room``, then farther above."""
    x, y = anchor.x(), anchor.y()
    left = min(max(x - wide / 2, room.left()), room.right() - wide)
    top = min(max(y - tall / 2, room.top()), room.bottom() - tall)
    for side in _SIDES[label.side]:
        away = (label.reach if side == label.side else label.near) / pixel + 10.0
        yield {"above": QRectF(left, y - away - tall, wide, tall), "below": QRectF(left, y + away, wide, tall),
               "right": QRectF(x + away, top, wide, tall), "left": QRectF(x - away - wide, top, wide, tall)}[side]
    for step in (1, 2, 3):
        yield QRectF(left, y - label.near / pixel - 10.0 - tall - step * (tall + APART), wide, tall)


def place(labels: Sequence[Label], camera: Camera, width: int, height: int, fonts: Fonts,
          taken: Sequence[QRectF] = ()) -> list[Placed]:
    """Where each of ``labels`` goes in a picture of ``width`` x ``height``, besides what is ``taken`` already.
    Those whose place is out of the picture are left out."""
    if not labels:
        return []
    at = camera.project(np.array([label.at for label in labels], dtype=float), width, height)
    out: list[Placed] = []
    used = list(taken)
    line = QFontMetricsF(fonts.strong).height() + 2 * PAD_Y
    room = QRectF(0, 0, width, height).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
    kept = {}
    for label, (x, y, depth) in zip(labels, at):
        if label.clear and depth > 0:
            free = label.clear / (camera.pixel(height) * float(depth))
            kept[label] = QRectF(float(x) - free, float(y) - free, 2 * free, 2 * free)
    for label, (x, y, depth) in zip(labels, at):
        if depth <= 0 or not (0 <= x <= width and 0 <= y <= height):
            continue
        anchor = QPointF(float(x), float(y))
        wide = _width(_parts(label, fonts)) + 2 * PAD_X + (SWATCH if label.color else 0.0)
        pixel = camera.pixel(height) * float(depth)
        blocked = [*used, *(rect for other, rect in kept.items() if other is not label)]
        plate = next((rect for rect in _candidates(label, anchor, wide, line, pixel, room) if room.contains(rect)
                      and not any(rect.adjusted(-APART, -APART, APART, APART).intersects(u) for u in blocked)), None)
        if plate is not None:
            used.append(plate)
        out.append(Placed(label, anchor, plate))
    return out


def _plate(p: QPainter, rect: QRectF, colors: SceneColors, opacity: int = OPACITY) -> None:
    fill = QColor(colors.label)
    fill.setAlpha(opacity)
    edge = QColor(colors.label_text)
    edge.setAlpha(60)
    p.setPen(QPen(edge, 1.0))
    p.setBrush(fill)
    p.drawRoundedRect(rect, RADIUS, RADIUS)


def _dot(p: QPainter, at: QPointF, colors: SceneColors, size: float = DOT, color: str = "") -> None:
    p.setPen(QPen(QColor(colors.label), 1.5))
    p.setBrush(QColor(color or colors.label_text))
    p.drawEllipse(at, size, size)


def paint(p: QPainter, placed: Sequence[Placed], colors: SceneColors, fonts: Fonts) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for item in placed:  # the lines and the dots under every plate
        if item.plate is not None:
            near = QPointF(min(max(item.anchor.x(), item.plate.left()), item.plate.right()),
                           min(max(item.anchor.y(), item.plate.top()), item.plate.bottom()))
            for color, wide in ((colors.label, 3.0), (colors.label_text, 1.2)):
                p.setPen(QPen(QColor(color), wide))
                p.drawLine(item.anchor, near)
        if not item.label.color:
            _dot(p, item.anchor, colors)
    for item in placed:
        if item.plate is None:
            continue
        _plate(p, item.plate, colors)
        x = item.plate.left() + PAD_X
        if item.label.color:  # on the plate, for the equipment itself to be seen
            _dot(p, QPointF(x + DOT, item.plate.center().y()), colors, DOT + 0.5, item.label.color)
            x += SWATCH
        p.setPen(QColor(colors.label_text))
        for text, font in _parts(item.label, fonts):
            p.setFont(font)
            p.drawText(QRectF(x, item.plate.top(), item.plate.width(), item.plate.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            x += QFontMetricsF(font).horizontalAdvance(text) + QFontMetricsF(fonts.plain).horizontalAdvance(" ") * 1.4


def lines_size(lines: Sequence[str], fonts: Fonts) -> tuple[float, float]:
    """The size of a plate with ``lines``, the first of them in bold."""
    metrics = [QFontMetricsF(fonts.strong if i == 0 else fonts.plain) for i in range(len(lines))]
    wide = max(m.horizontalAdvance(text) for m, text in zip(metrics, lines))
    return wide + 2 * PAD_X, sum(m.height() for m in metrics) + 2 * PAD_Y


def paint_lines(p: QPainter, lines: Sequence[str], rect: QRectF, colors: SceneColors, fonts: Fonts) -> None:
    """A plate with several lines of text in ``rect`` (``lines_size``)."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _plate(p, rect, colors, OVER)
    y = rect.top() + PAD_Y
    p.setPen(QColor(colors.label_text))
    for i, text in enumerate(lines):
        font = fonts.strong if i == 0 else fonts.plain
        height = QFontMetricsF(font).height()
        p.setFont(font)
        p.drawText(QRectF(rect.left() + PAD_X, y, rect.width(), height),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        y += height


def beside(at: QPointF, size: tuple[float, float], width: int, height: int) -> QRectF:
    """A plate of ``size`` beside the point ``at``, inside the picture: at its right and above, when it fits."""
    wide, tall = size
    x = at.x() + 16 if at.x() + 16 + wide + MARGIN <= width else at.x() - 16 - wide
    y = at.y() - 12 - tall if at.y() - 12 - tall >= MARGIN else at.y() + 16
    return QRectF(min(max(x, MARGIN), max(width - wide - MARGIN, MARGIN)),
                  min(max(y, MARGIN), max(height - tall - MARGIN, MARGIN)), wide, tall)


def paint_mark(p: QPainter, at: QPointF, colors: SceneColors) -> None:
    """The place on the pipe a readout is about."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _dot(p, at, colors, DOT + 1)


def paint_caption(p: QPainter, text: str, width: int, height: int, colors: SceneColors, fonts: Fonts) -> QRectF:
    """``text`` in the lower left corner (the scales of the drawing), on a plate clearer than the labels'; returns
    the room it takes."""
    metrics = QFontMetricsF(fonts.plain)
    text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(width - 2 * MARGIN - 2 * PAD_X, 0.0))
    rect = QRectF(MARGIN, height - MARGIN - metrics.height() - PAD_Y, metrics.horizontalAdvance(text) + 2 * PAD_X,
                  metrics.height() + PAD_Y)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QColor(colors.label)
    fill.setAlpha(150)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(rect, RADIUS, RADIUS)
    p.setPen(QColor(colors.label_text))
    p.setFont(fonts.plain)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    return rect
