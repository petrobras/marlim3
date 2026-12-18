"""Chart styling (no Qt): one categorical palette per theme and the style of the n-th series.

**Palette.** Six colours per theme, after Okabe & Ito, adjusted so that each one reaches
3:1 against the chart background (``surface``) and any two stay apart for the three common
colour-vision deficiencies (checked by ``tests/test_ui_charts.py``). Every chart takes its
series colours from here: no module keeps a palette of its own.

**More than six series.** Colours repeat, so the line changes instead: series 7–12 are
dashed with a marker, 13–18 dotted with another marker, and so on. Two series in one
chart never share colour, dash and marker.

**Export.** Images are written at twice the on-screen size (``EXPORT_SCALE``).
"""

from __future__ import annotations

from dataclasses import dataclass

from .tokens import DARK, LIGHT

#: theme → six series colours, most distinct first
CATEGORICAL: dict[str, tuple[str, ...]] = {
    DARK: ("#56b4e9", "#e69f00", "#2fbf8f", "#cc79a7", "#f0e442", "#e37b40"),
    LIGHT: ("#0072b2", "#c26a00", "#00845f", "#b0417f", "#6a4fc4", "#4b5563"),
}
DASHES = ("solid", "dash", "dot", "dashdot")
SYMBOLS = (None, "o", "s", "t", "d")
EXPORT_SCALE = 2
LINE_WIDTH = 2


@dataclass(frozen=True)
class SeriesStyle:
    color: str
    dash: str  # one of DASHES
    symbol: str | None  # a pyqtgraph symbol, or None for a plain line


def palette(theme: str) -> tuple[str, ...]:
    """The categorical colours of ``theme`` (dark for an unknown name)."""
    return CATEGORICAL.get(theme, CATEGORICAL[DARK])


def color(n: int, theme: str) -> str:
    """The colour of the ``n``-th category (0-based), cycling through the palette."""
    colors = palette(theme)
    return colors[n % len(colors)]


def series(n: int, theme: str) -> SeriesStyle:
    """The style of the ``n``-th series (0-based): colour first, then dash and marker past the palette."""
    colors = palette(theme)
    turn = n // len(colors)
    return SeriesStyle(colors[n % len(colors)], DASHES[turn % len(DASHES)], SYMBOLS[turn % len(SYMBOLS)])
