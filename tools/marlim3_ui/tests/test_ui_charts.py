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

@pytest.mark.parametrize("name", charts.PALETTES)
@pytest.mark.parametrize("theme", [DARK, LIGHT])
def test_series_colours_reach_3_to_1_on_the_chart_background(theme, name):
    surface = tokens_for(theme).surface
    for colour in charts.palette(theme, charts.ChartLook(name)):
        assert charts.contrast(colour, surface) == pytest.approx(_contrast(colour, surface))
        assert _contrast(colour, surface) >= 3.0, f"{theme} {colour}: {_contrast(colour, surface):.2f}"


@pytest.mark.parametrize("name", charts.PALETTES)
@pytest.mark.parametrize("theme", [DARK, LIGHT])
@pytest.mark.parametrize("deficiency", ["normal", *CVD])
def test_series_colours_stay_apart_with_colour_vision_deficiencies(theme, deficiency, name):
    identity = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    matrix = CVD.get(deficiency, identity)
    seen = {c: _lab(_seen_with(c, matrix)) for c in charts.palette(theme, charts.ChartLook(name))}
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


def test_a_palette_of_three_colours_changes_the_line_sooner():
    gray = charts.ChartLook(charts.GRAY)
    styles = [charts.series(n, LIGHT, gray) for n in range(12)]
    assert len(charts.palette(LIGHT, gray)) == 3 and styles[3].dash == "dash" and styles[3].color == styles[0].color
    assert len({(s.color, s.dash, s.symbol) for s in styles}) == 12


def test_the_users_own_colours_are_the_same_in_both_themes():
    own = charts.ChartLook(charts.CUSTOM, ("#112233", "#445566"))
    assert charts.palette(DARK, own) == charts.palette(LIGHT, own) == own.custom
    assert charts.palette(DARK, charts.ChartLook(charts.CUSTOM)) == charts.palette(DARK)  # none chosen yet
    assert charts.first_custom(LIGHT, charts.ChartLook(charts.PETROBRAS)) == charts.PALETTES[charts.PETROBRAS][LIGHT]
    assert charts.first_custom(LIGHT, charts.ChartLook(charts.GRAY)) == charts.palette(LIGHT)  # it has only three


def test_no_module_keeps_a_palette_of_its_own():
    """Three or more hex colours in one statement outside the design system is a local palette."""
    allowed = {UI / "design" / "tokens.py", UI / "design" / "charts.py", UI / "design" / "flow.py", UI / "theme.py",
               UI / "icons.py"}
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


def test_kept_curves_take_new_data_and_names_in_place_until_the_chart_is_cleared(request):
    """A profile's next instant replaces the curves' data and names (in the legend too) without building the
    chart again; the extra axes build no pyqtgraph menu (5 ms each, never shown: the chart has its own)."""
    _qt()
    request.getfixturevalue("app")
    qtbot = request.getfixturevalue("qtbot")
    from marlim3_ui.ui.charts import KeptCurves, MultiAxisPlot

    plot = MultiAxisPlot(legend_top=True)
    qtbot.addWidget(plot)
    kept = KeptCurves(plot)
    p = plot.add_curve([0, 1], [5, 6], "bar", "P", "#000000")
    t = plot.add_curve([0, 1], [50, 60], "C", "T", "#000000")
    plot.finish()
    assert plot._extra and all(vb.menu is None for vb in plot._extra)
    kept.keep(("bar", "C"), [(plot, p), (plot, t)])
    assert kept.same(("bar", "C")) and not kept.same(("bar",))
    axes = list(plot._axes)
    kept.update([([0, 1], [7, 8], "P · t=2.0 s"), ([0, 1], [70, 80], "T")])
    assert list(p.getData()[1]) == [7, 8] and list(t.getData()[1]) == [70, 80]
    assert p.name() == "P · t=2.0 s" and plot.legend.getLabel(p).text == "P · t=2.0 s"
    assert plot._axes == axes and plot.named_curves() == [p, t]  # the same chart, the same axes
    plot.reset()
    assert not kept.same(("bar", "C"))  # cleared: those curves are gone


def _oscillating(n: int) -> tuple[list[float], list[float]]:
    """``n`` records, a slug every 25."""
    return [10.0 * i for i in range(n)], [50 + 10 * math.sin(2 * math.pi * i / 25) for i in range(n)]


@pytest.mark.parametrize("n", [5001, 100_000])
def test_long_series_are_drawn_reduced_on_every_axis_and_kept_whole(request, n):
    """pyqtgraph needs the curve in its view box before it can reduce it; the values read stay the file's."""
    _qt()
    request.getfixturevalue("app")
    qtbot = request.getfixturevalue("qtbot")
    from marlim3_ui.ui.charts import MultiAxisPlot

    plot = MultiAxisPlot()
    qtbot.addWidget(plot)
    plot.resize(1000, 600)
    plot.show()
    xs, ys = _oscillating(n)
    curves = [plot.add_curve(xs, ys, unit, name, "#000000") for unit, name in (("bar", "P"), ("C", "T"))]
    plot.finish()
    qtbot.wait(20)
    assert plot.named_curves() == curves
    for curve in curves:
        assert len(curve.xData) == n
        assert 0 < len(curve.getData()[0]) <= max(5001, 10_000)
    assert len(plot.table()) == n + 1
    k = n - 7
    plot.set_crosshair(True)
    assert f"P: {ys[k]:.6g} bar" in plot.crosshair.readout(xs[k] + 1)


def test_oscillating_curves_paint_fast_and_smooth_ones_keep_their_line(request):
    """Qt outlines a wide line that turns often as one shape: 0.5 s for 5,000 records, more with dashes."""
    _qt()
    request.getfixturevalue("app")
    qtbot = request.getfixturevalue("qtbot")
    import time

    from marlim3_ui.ui.charts import KeptCurves, MultiAxisPlot

    plot = MultiAxisPlot()
    qtbot.addWidget(plot)
    plot.resize(1000, 600)
    plot.show()
    xs, ys = _oscillating(5000)
    solid = plot.add_curve(xs, ys, "bar", "solid", "#000000")
    dashed = plot.add_curve(xs, ys, "bar", "dash", "#000000", dashed="dash")
    smooth = plot.add_curve(xs, xs, "bar", "smooth", "#000000", dashed="dash")
    assert solid.curve.opts["segmentedLineMode"] == "on" and solid.opts["pen"].widthF() == charts.LINE_WIDTH
    assert dashed.opts["pen"].widthF() == 1 and dashed.opts["pen"].style() == smooth.opts["pen"].style()
    assert smooth.opts["pen"].widthF() == charts.LINE_WIDTH
    plot.finish()
    plot.grab()
    t0 = time.perf_counter()
    plot.grab()
    assert time.perf_counter() - t0 < 0.5  # about 0.05 s here; 1.5 s as one outline each
    kept = KeptCurves(plot)
    kept.keep("layout", [(plot, smooth)])
    kept.update([(xs, ys, "smooth")])  # the same curve takes data that turns
    assert smooth.opts["pen"].widthF() == 1
