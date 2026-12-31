"""Preferências › Gráficos: the palette, the width of the curves and the grid of every chart.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_chart_prefs.py``
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QColorDialog  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.tests.test_ui_results import model, prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import chart_prefs, theme  # noqa: E402
from marlim3_ui.ui.charts import series_color  # noqa: E402
from marlim3_ui.ui.design import charts as design  # noqa: E402


@pytest.fixture(autouse=True)
def default_look(qapp):
    yield
    theme.state().charts = design.ChartLook()  # the tests of other files that open no window


@pytest.fixture
def card(window):  # noqa: F811
    window.preferences.open_section("charts")
    return window.preferences.page.charts


def test_what_was_saved_is_used_at_the_next_start(prefs):  # noqa: F811
    p = pref.Preferences.of(prefs)
    assert chart_prefs.read(p) == design.ChartLook()
    chart_prefs.choose(p, design.ChartLook(design.CUSTOM, ("#102030",) * 6, 3.0, False))
    assert chart_prefs.read(p) == theme.chart_look() == design.ChartLook(design.CUSTOM, ("#102030",) * 6, 3.0, False)


def test_what_cannot_be_used_is_left_at_the_default(prefs):  # noqa: F811
    p = pref.Preferences.of(prefs)
    p.set(pref.CHART_PALETTE, "gone")
    p.set(pref.CHART_COLORS, ["red", "#12", "#abcdef"])
    p.set(pref.CHART_LINE, 99.0)
    look = chart_prefs.read(p)
    assert (look.palette, look.custom, look.width) == (design.MARLIM, ("#abcdef",), 5.0)
    p.set(pref.CHART_PALETTE, design.CUSTOM)
    p.set(pref.CHART_COLORS, [])
    assert chart_prefs.read(p).palette == design.MARLIM  # no colours of the user's own


def test_a_palette_reaches_the_charts_that_are_open(window, model, card, qtbot):  # noqa: F811
    window.show_results([model.parent / model.stem])
    ws = window.results.folders
    ws.show_view("trends")
    plot = ws.trends.plot

    def colors() -> list[str]:
        return [QColor(c.opts["pen"].color()).name() for c in plot.named_curves()]

    qtbot.waitUntil(lambda: len(plot.named_curves()) > 0, timeout=5000)
    before = colors()
    card.choices[design.PETROBRAS].click()
    wanted = design.PALETTES[design.PETROBRAS][theme.tokens().name]
    assert series_color(0) == wanted[0] != before[0]
    qtbot.waitUntil(lambda: bool(colors()) and colors()[0] == wanted[0], timeout=5000)
    card.line_width.setValue(3.5)
    qtbot.waitUntil(lambda: bool(plot.named_curves()) and plot.named_curves()[0].opts["pen"].widthF() == 3.5, timeout=5000)
    card.grid.setChecked(False)
    assert not plot.grid_on
    plot.set_grid(True)  # this chart's own
    card.choices[design.VIVID].click()
    assert plot.grid_on


def test_the_users_own_colours_start_from_the_palette_in_use(window, card, monkeypatch):  # noqa: F811
    card.choices[design.PETROBRAS].click()
    card.choices[design.CUSTOM].click()
    name = theme.tokens().name
    assert theme.chart_look().custom == design.PALETTES[design.PETROBRAS][name] and card.custom_row.isVisibleTo(card)
    assert not card.warning.isVisibleTo(card)
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_a: QColor(theme.tokens().surface))
    card.color_buttons[1].click()
    assert series_color(1) == theme.tokens().surface
    assert card.warning.isVisibleTo(card) and "2" in card.warning.text()  # it cannot be seen on the background
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_a: QColor())  # Cancelar
    card.color_buttons[0].click()
    assert series_color(0) == design.PALETTES[design.PETROBRAS][name][0]
    card.choices[design.GRAY].click()
    assert not card.custom_row.isVisibleTo(card) and series_color(3) == series_color(0)
    card.choices[design.CUSTOM].click()
    assert series_color(1) == theme.tokens().surface  # they are kept
