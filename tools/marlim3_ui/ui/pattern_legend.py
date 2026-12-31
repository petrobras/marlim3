"""The flow pattern legend, under what draws the patterns: the criterion that gave them, as its title, then what
each number means beside a small drawing of the pattern. Criteria that number the patterns alike share one list.

``PatternLegend`` is part of a chart, so images of the chart have it; ``PatternLegendBar`` is the same under the 3D
view. Both show a ``LegendSheet``.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsWidget, QSizePolicy, QWidget

from ..core import flow_patterns as fp
from ..core import unit_system as us
from ..core.i18n import tr
from .design.tokens import type_points
from .flow_art import ASPECT, paint_pattern
from .live import Themed, UnitAware
from .theme import tokens

MARGIN = 8.0  # at its sides
BELOW = 18.0  # under it: the button that opens the pane below the chart sits on the chart's bottom edge
GAP = 14.0  # between two entries
NEAR = 6.0  # between a drawing and its text, a title and its note


@dataclass(frozen=True)
class _Part:
    """A piece that is never split: a title, its note, or an entry (with ``pattern``)."""

    text: str
    title: bool = False
    pattern: str = ""
    gap: float = GAP  # after it


@dataclass(frozen=True)
class _Placed:
    part: _Part
    text: str  # shortened when it is wider than the legend
    x: float
    line: int


def _length(value: float) -> str:
    return f"{us.current().to_display(value, 'm', 'length'):.6g}"


def source_note(source: fp.Source) -> str:
    """Where a criterion holds when that is not everywhere: its cases, its stretches of the line."""
    unit = us.current().shown("m", "length")
    parts = list(source.cases) + [tr("pattern.range", start=_length(a), end=_length(b), unit=unit)
                                  for a, b in source.ranges]
    return ", ".join(parts + ([tr("pattern.changed")] if source.changed else []))


def entry_text(number: int, pattern: str) -> str:
    return f"{number}".replace("-", "−") + f" {fp.name(pattern)}"


class LegendSheet:
    """The text and the drawings of a legend, laid out in the width there is."""

    def __init__(self, blocks: tuple[fp.Block, ...] = ()):
        self.blocks = blocks

    def text(self) -> str:
        """What it says, one line per block (for tests and screen readers)."""
        return "\n".join(" · ".join(p.text for p in parts) for parts in self._parts())

    def tip(self) -> str:
        """What each criterion is."""
        tips = []
        for source in (s for b in self.blocks for s in b.sources):
            note = source_note(source)
            tips.append(f"{source.criterion.title}{f' ({note})' if note else ''}: {source.criterion.tip}")
        return "\n".join(tips)

    def _parts(self) -> Iterator[list[_Part]]:
        for block in self.blocks:
            parts = []
            for source in block.sources:
                note = source_note(source)
                parts.append(_Part(source.criterion.title, title=True, gap=NEAR if note else GAP))
                if note:
                    parts.append(_Part(note))
            yield parts + [_Part(entry_text(n, p), pattern=p) for n, p in block.codes]

    @staticmethod
    def _fonts() -> tuple[QFont, QFont]:
        plain = QApplication.font()
        plain.setPointSizeF(type_points("caption", plain.pointSizeF()))
        title = QFont(plain)
        title.setWeight(QFont.Weight.DemiBold)
        return plain, title

    def _line_height(self) -> float:
        return QFontMetricsF(self._fonts()[0]).height() + 4

    def _place(self, width: float) -> tuple[list[_Placed], int]:
        """Every part in its place in ``width``, and how many lines they take: a block starts on a new line, and
        a part that does not fit goes to the next."""
        plain, title = (QFontMetricsF(f) for f in self._fonts())
        art = plain.ascent() * ASPECT + NEAR
        room = max(width - 2 * MARGIN, 80.0)
        placed: list[_Placed] = []
        line = 0
        for parts in self._parts():
            x = 0.0
            for part in parts:
                metrics = title if part.title else plain
                before = art if part.pattern else 0.0
                text = metrics.elidedText(part.text, Qt.TextElideMode.ElideRight, room - before)
                needed = before + metrics.horizontalAdvance(text)
                if x and x + needed > room:
                    line, x = line + 1, 0.0
                placed.append(_Placed(part, text, MARGIN + x, line))
                x += needed + part.gap
            line += 1
        return placed, line

    def height(self, width: float) -> float:
        return self._place(width)[1] * self._line_height() if self.blocks else 0.0

    def least_height(self) -> float:
        """Its height when it is wide enough for each block to take one line."""
        return len(self.blocks) * self._line_height()

    def paint(self, p: QPainter, width: float) -> None:
        t = tokens()
        plain, title = self._fonts()
        height = self._line_height()
        ascent = QFontMetricsF(plain).ascent()
        for item in self._place(width)[0]:
            x, top = item.x, item.line * height
            if item.part.pattern:
                paint_pattern(p, x, top + (height - ascent) / 2, ascent, item.part.pattern)
                x += ascent * ASPECT + NEAR
            p.setFont(title if item.part.title else plain)
            p.setPen(QColor(t.text if item.part.title else t.muted))
            p.drawText(QRectF(x, top, width, height), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       item.text)


class PatternLegend(QGraphicsWidget):
    """Under a chart."""

    def __init__(self) -> None:
        super().__init__()
        self.sheet = LegendSheet()
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)  # the entries wrap: a narrower chart gives them more lines
        self.setSizePolicy(policy)

    @property
    def blocks(self) -> tuple[fp.Block, ...]:
        return self.sheet.blocks

    def set_blocks(self, blocks: tuple[fp.Block, ...]) -> None:
        self.sheet = LegendSheet(blocks)
        self.refresh()

    def refresh(self) -> None:
        """What it shows, the font, the units or the theme changed."""
        self.setToolTip(self.sheet.tip())
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self.sheet.text()

    def height_for(self, width: float) -> float:
        return self.sheet.height(width) + BELOW if self.blocks else 0.0

    def sizeHint(self, which, constraint=None):  # noqa: N802 - Qt API
        if which == Qt.SizeHint.MaximumSize:
            return QSizeF(16777215, 16777215)
        if constraint is not None and constraint.width() > 0:
            return QSizeF(constraint.width(), self.height_for(constraint.width()))
        # asked without a width, the layout keeps the answer as a minimum: the height of the widest legend
        return QSizeF(0, self.sheet.least_height() + BELOW if self.blocks else 0)

    def paint(self, p, option, widget=None) -> None:
        self.sheet.paint(p, self.size().width())


class PatternLegendBar(Themed, UnitAware, QWidget):
    """Under a view that is not a chart; it hides when there is nothing to tell."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.sheet = LegendSheet()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.hide()

    def set_blocks(self, blocks: tuple[fp.Block, ...]) -> None:
        if blocks != self.sheet.blocks:
            self.sheet = LegendSheet(blocks)
            self.refresh()

    def refresh(self) -> None:
        self.setToolTip(self.sheet.tip())
        self.setAccessibleName(self.sheet.text())
        self.setVisible(bool(self.sheet.blocks))
        self._fit()
        self.update()

    apply_theme = apply_units = refresh  # the colours of the drawings, the ranges in the unit shown

    def _fit(self) -> None:
        self.setFixedHeight(round(self.sheet.height(self.width()) + MARGIN / 2))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.LanguageChange):
            self.refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._fit()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        p = QPainter(self)
        p.translate(0, MARGIN / 4)
        self.sheet.paint(p, self.width())
        p.end()
