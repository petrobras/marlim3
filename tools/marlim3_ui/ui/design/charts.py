"""Chart styling (no Qt): the categorical palettes, the look of the charts and the style of the n-th series.

**Palettes.** The user chooses one in Preferências › Gráficos (``ChartLook``), or six colours of their own. Each
palette has a set per theme, where every colour reaches 3:1 against the chart background (``surface``) and any two stay
apart for the three common colour-vision deficiencies (checked by ``tests/test_ui_charts.py``). Every chart takes its
series colours from here: no module keeps a palette of its own.

* ``marlim``, the default: after Okabe & Ito.
* ``petrobras``: the colours of the company's wheel (greens, yellows, blues and neutrals), as they are where they are
  seen well on the background, else the same hue lighter or darker.
* ``vivid``: strong colours, for slides. ``muted``: soft ones, for reports.
* ``gray``: three greys, for printing without colour; the dashes tell the series apart sooner.

**More series than colours.** Colours repeat, so the line changes instead: with six colours, series 7–12 are
dashed with a marker, 13–18 dotted with another marker, and so on. Two series in one
chart never share colour, dash and marker.

**Export.** Images are written at twice the on-screen size (``EXPORT_SCALE``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .tokens import DARK, LIGHT

MARLIM, PETROBRAS, VIVID, MUTED, GRAY, CUSTOM = "marlim", "petrobras", "vivid", "muted", "gray", "custom"

#: palette → theme → its series colours, most distinct first
PALETTES: dict[str, dict[str, tuple[str, ...]]] = {
    MARLIM: {DARK: ("#56b4e9", "#e69f00", "#2fbf8f", "#cc79a7", "#f0e442", "#e37b40"),
             LIGHT: ("#0072b2", "#c26a00", "#00845f", "#b0417f", "#6a4fc4", "#4b5563")},
    PETROBRAS: {DARK: ("#008043", "#e9b52e", "#0080ad", "#ce7000", "#00a098", "#71685b"),
                LIGHT: ("#008043", "#b98b13", "#006285", "#ad5e00", "#00a098", "#655d52")},
    VIVID: {DARK: ("#1f77e0", "#f2542d", "#12a150", "#e6a700", "#0fb5c4", "#e0358c"),
            LIGHT: ("#1f77e0", "#f2542d", "#12a150", "#8129b7", "#0b838e", "#e0358c")},
    MUTED: {DARK: ("#4a6fa5", "#ad5b3e", "#5f8a5b", "#b08a3c", "#8a5a83", "#5a9aa0"),
            LIGHT: ("#4a6fa5", "#ad5b3e", "#5f8a5b", "#b08a3c", "#8a5a83", "#5a9aa0")},
    GRAY: {DARK: ("#ffffff", "#b0b0b0", "#767676"),
           LIGHT: ("#141414", "#5a5a5a", "#909090")},
}
#: theme → the colours of the default palette
CATEGORICAL = PALETTES[MARLIM]
CHOICES = (*PALETTES, CUSTOM)
CUSTOM_COLORS = 6
DASHES = ("solid", "dash", "dot", "dashdot")
SYMBOLS = (None, "o", "s", "t", "d")
EXPORT_SCALE = 2
LINE_WIDTH = 2.0
LINE_WIDTHS = (1.0, 5.0)  # the thinnest and the widest a line can be chosen
SEEN = 3.0  # contrast with the background (WCAG 2.2) below which a line is hard to see


@dataclass(frozen=True)
class ChartLook:
    """What the user chose for every chart."""

    palette: str = MARLIM
    custom: tuple[str, ...] = ()  # the user's own colours, for ``CUSTOM``: the same in both themes
    width: float = LINE_WIDTH  # of the curves, in pixels
    grid: bool = True


DEFAULT_LOOK = ChartLook()


@dataclass(frozen=True)
class SeriesStyle:
    color: str
    dash: str  # one of DASHES
    symbol: str | None  # a pyqtgraph symbol, or None for a plain line


def palette(theme: str, look: ChartLook = DEFAULT_LOOK) -> tuple[str, ...]:
    """The categorical colours of ``theme`` (dark for an unknown name)."""
    if look.palette == CUSTOM and look.custom:
        return look.custom
    sets = PALETTES.get(look.palette, CATEGORICAL)
    return sets.get(theme, sets[DARK])


def color(n: int, theme: str, look: ChartLook = DEFAULT_LOOK) -> str:
    """The colour of the ``n``-th category (0-based), cycling through the palette."""
    colors = palette(theme, look)
    return colors[n % len(colors)]


def series(n: int, theme: str, look: ChartLook = DEFAULT_LOOK) -> SeriesStyle:
    """The style of the ``n``-th series (0-based): colour first, then dash and marker past the palette."""
    colors = palette(theme, look)
    turn = n // len(colors)
    return SeriesStyle(colors[n % len(colors)], DASHES[turn % len(DASHES)], SYMBOLS[turn % len(SYMBOLS)])


def first_custom(theme: str, look: ChartLook) -> tuple[str, ...]:
    """What the user's own colours start from: the palette in use, or the default one when it has too few."""
    colors = palette(theme, look)
    return colors if len(colors) >= CUSTOM_COLORS else CATEGORICAL.get(theme, CATEGORICAL[DARK])


def valid_color(text: object) -> bool:
    return isinstance(text, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", text) is not None


def contrast(a: str, b: str) -> float:
    """The contrast ratio of two colours (WCAG 2.2): from 1, the same, to 21."""
    def luminance(color: str) -> float:
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)
