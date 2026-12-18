"""Charts: the single categorical palette (contrast, colour-vision deficiencies), series styles, export.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_charts.py``
"""

from __future__ import annotations

import itertools
import math
import os
import re
from pathlib import Path

import pytest

from marlim3_ui.ui.design import charts
from marlim3_ui.ui.design.tokens import DARK, LIGHT, tokens_for

UI = Path(charts.__file__).resolve().parents[1]

# ---- colour science (WCAG relative luminance; Machado et al. 2009 CVD matrices at full severity) ----

CVD = {
    "deuteranopia": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    "protanopia": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
    "tritanopia": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
                   (0.004733, 0.691367, 0.303900)),
}
MIN_DISTANCE = 10.0  # CIE76 ΔE between any two series colours, as seen with each deficiency


def _linear(hex_colour: str) -> list[float]:
    out = []
    for i in (1, 3, 5):
        c = int(hex_colour[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return out


def _luminance(rgb: list[float]) -> float:
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(_linear(a)), _luminance(_linear(b))))
    return (lb + 0.05) / (la + 0.05)


def _lab(rgb: list[float]) -> tuple[float, float, float]:
    r, g, b = rgb
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def _seen_with(hex_colour: str, matrix) -> list[float]:
    rgb = _linear(hex_colour)
    return [min(1.0, max(0.0, sum(m * c for m, c in zip(row, rgb)))) for row in matrix]


# ---- palette --------------------------------------------------------------------------------------

@pytest.mark.parametrize("theme", [DARK, LIGHT])
def test_series_colours_reach_3_to_1_on_the_chart_background(theme):
    surface = tokens_for(theme).surface
    for colour in charts.palette(theme):
        assert _contrast(colour, surface) >= 3.0, f"{theme} {colour}: {_contrast(colour, surface):.2f}"


@pytest.mark.parametrize("theme", [DARK, LIGHT])
@pytest.mark.parametrize("deficiency", ["normal", *CVD])
def test_series_colours_stay_apart_with_colour_vision_deficiencies(theme, deficiency):
    identity = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    matrix = CVD.get(deficiency, identity)
    seen = {c: _lab(_seen_with(c, matrix)) for c in charts.palette(theme)}
    for a, b in itertools.combinations(seen, 2):
        assert math.dist(seen[a], seen[b]) >= MIN_DISTANCE, f"{theme}, {deficiency}: {a} and {b} look alike"


def test_both_themes_have_six_distinct_colours():
    for theme in (DARK, LIGHT):
        assert len(set(charts.palette(theme))) == len(charts.palette(theme)) == 6
    assert charts.palette("nonsense") == charts.palette(DARK)


def test_past_six_series_the_line_changes_and_no_two_series_look_the_same():
    styles = [charts.series(n, DARK) for n in range(24)]
    assert all(s.dash == "solid" and s.symbol is None for s in styles[:6])
    assert all(s.dash != "solid" and s.symbol for s in styles[6:12])
    assert len({(s.color, s.dash, s.symbol) for s in styles}) == 24
    assert styles[6].color == styles[0].color  # the colours repeat: the line tells them apart


def test_no_module_keeps_a_palette_of_its_own():
    """Three or more hex colours in one statement outside the design system is a local palette."""
    allowed = {UI / "design" / "tokens.py", UI / "design" / "charts.py", UI / "theme.py", UI / "icons.py"}
    found = []
    for path in sorted(UI.rglob("*.py")):
        if path in allowed:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if len(re.findall(r"[\"']#[0-9a-fA-F]{6}[\"']", line)) >= 3:
                found.append(f"{path.relative_to(UI)}:{n}")
    assert not found, found


# ---- Qt: theme following and export --------------------------------------------------------------

@pytest.fixture
def app(qapp):
    from marlim3_ui.ui import theme

    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)
    yield qapp
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)


def _qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    pytest.importorskip("pytestqt")
    pytest.importorskip("pyqtgraph")


def test_series_style_follows_the_theme(request):
    _qt()
    app = request.getfixturevalue("app")
    from marlim3_ui.ui import theme
    from marlim3_ui.ui.charts import series_color, series_style

    assert series_style(0).color == charts.palette(DARK)[0]
    theme.apply(app, theme.LIGHT)
    assert series_style(0).color == series_color(0) == charts.palette(LIGHT)[0]


def test_png_export_is_twice_the_size_and_svg_is_not(request, tmp_path):
    _qt()
    request.getfixturevalue("app")
    qtbot = request.getfixturevalue("qtbot")
    from PySide6.QtGui import QImage

    from marlim3_ui.ui.charts import MultiAxisPlot, series_style
    from marlim3_ui.ui.plotting import export_plot

    plot = MultiAxisPlot()
    qtbot.addWidget(plot)
    plot.resize(600, 350)
    plot.show()
    for n in range(8):
        style = series_style(n)
        plot.add_curve([0, 1, 2], [n, n + 1, n], "m", f"s{n}", style.color, dashed=style.dash, symbol=style.symbol)
    plot.finish()
    png = tmp_path / "chart.png"
    export_plot(plot.getPlotItem(), str(png))
    image = QImage(str(png))
    assert (image.width(), image.height()) == (1200 * charts.EXPORT_SCALE, 700 * charts.EXPORT_SCALE)
    svg = tmp_path / "chart.svg"
    export_plot(plot.getPlotItem(), str(svg))
    assert "<svg" in svg.read_text(encoding="utf-8")
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(svg))
    assert renderer.isValid() and renderer.viewBoxF().size().toTuple() == (1200, 700)
