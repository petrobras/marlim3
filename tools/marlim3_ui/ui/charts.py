"""Multi-axis line chart: one Y axis per unit, never mixing incompatible quantities."""

from __future__ import annotations

import html
import math

import numpy as np

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ..core import unit_system as us
from ..core.flow_patterns import Block
from .live import Themed, UnitAware
from .design import charts as design
from .pattern_legend import PatternLegend
from .plotting import PlotView, UnitAxis
from .theme import chart_look, tokens

PEN_STYLES = {"solid": Qt.PenStyle.SolidLine, "dash": Qt.PenStyle.DashLine, "dot": Qt.PenStyle.DotLine,
              "dashdot": Qt.PenStyle.DashDotLine, "none": Qt.PenStyle.NoPen}


def series_style(n: int) -> design.SeriesStyle:
    """The style of the ``n``-th series in the current theme (``design.charts.series``)."""
    return design.series(n, tokens().name, chart_look())


def series_color(n: int) -> str:
    """The colour of the ``n``-th category in the current theme."""
    return design.color(n, tokens().name, chart_look())


def series_colors() -> int:
    """How many colours the palette has: past them the dash changes."""
    return len(design.palette(tokens().name, chart_look()))


DOWNSAMPLE_FROM = 5000  # points; fewer are drawn as they are
SAMPLES_PER_PIXEL = 2.0  # of a reduced curve, each a minimum and a maximum
MANY_TURNS = 50  # Qt takes about 1 ms per turn (slugs, valve cycles) to outline one wide antialiased line


def _ascending(xs) -> bool:
    d = np.diff(np.asarray(xs, dtype=float))
    return bool(len(d)) and bool(np.all(d[np.isfinite(d)] >= 0))


def _turns(values) -> int:
    """How many times ``values`` change direction."""
    d = np.diff(np.asarray(values, dtype=float))
    d = np.sign(d[np.isfinite(d) & (d != 0)])
    return int(np.count_nonzero(d[1:] != d[:-1]))


def draw_fast(curve: pg.PlotDataItem) -> None:
    """Keep a long or an oscillating curve cheap to paint. To call with the curve already in its chart: pyqtgraph
    asks its view box for the visible range at once.

    A long time series is reduced to what is in view, a few points per pixel with the peaks kept; copies and
    exports still take every sample (``xData``/``yData``). A line with many turns is drawn segment by segment
    when solid, and thin otherwise (a dash pattern would start again at each segment)."""
    xs, ys = curve.xData, curve.yData
    if xs is None or len(xs) < 2:
        return
    if len(xs) > DOWNSAMPLE_FROM and _ascending(xs):
        curve.opts["autoDownsampleFactor"] = SAMPLES_PER_PIXEL
        curve.setDownsampling(auto=True, method="peak")
        curve.setClipToView(True)
    pen = pg.mkPen(curve.opts["pen"])
    if _turns(ys) + _turns(xs) <= MANY_TURNS:
        return
    if pen.style() == Qt.PenStyle.SolidLine:
        curve.curve.setSegmentedLineMode("on")
    elif pen.widthF() > 1:
        pen.setWidthF(1)
        curve.setPen(pen)


def pen_style(dash: str | bool) -> Qt.PenStyle:
    """A dash name of ``design.charts.DASHES`` (``True`` means ``"dash"``) as a Qt pen style."""
    if isinstance(dash, bool):
        dash = "dash" if dash else "solid"
    return PEN_STYLES.get(dash, Qt.PenStyle.SolidLine)


class PlainLegend(pg.LegendItem):
    """pyqtgraph reads a curve's name as HTML; ours have texts of the files, shown as they are."""

    def addItem(self, item, name) -> None:  # noqa: N802 - pyqtgraph API
        super().addItem(item, html.escape(name, quote=False))

    def rename(self, item, name: str) -> None:
        label = self.getLabel(item)
        if label is not None:
            label.setText(html.escape(name, quote=False))
            self.updateSize()


class MultiAxisPlot(Themed, UnitAware, PlotView):
    def __init__(self, parent: QWidget | None = None, legend_top: bool = False, log_y: bool = False,
                 export_name: str = "grafico", units_key: str | None = None):
        super().__init__(parent, log_y=log_y, export_name=export_name, units_key=units_key)
        pi = self.getPlotItem()
        self.legend = PlainLegend(offset=(10, 5), colCount=4) if legend_top else PlainLegend(offset=(-10, 10))
        self.legend.setParentItem(pi.vb)
        pi.legend = self.legend  # as ``pi.addLegend`` does
        self._views: dict[str, pg.ViewBox] = {}
        self._axes: list[pg.AxisItem] = []
        self._extra: list[pg.ViewBox] = []
        self.patterns: PatternLegend | None = None  # under the chart while it draws flow patterns
        self.grid_choice = True  # what Preferências › Gráficos says, as last applied
        self.generation = 0  # counts the clearings (``reset``): curves kept from before one are gone
        pi.getViewBox().sigResized.connect(self._sync)
        self.apply_theme()

    def viewboxes(self) -> list[pg.ViewBox]:
        return [self.getPlotItem().getViewBox()] + list(self._extra)

    def apply_units(self) -> None:
        self.units.follow()
        if self.patterns is not None:
            self.patterns.refresh()

    def apply_theme(self) -> None:
        t = tokens()
        self.setBackground(t.surface)
        for name in ("bottom", "left"):
            ax = self.getAxis(name)
            ax.setPen(pg.mkPen(t.border_strong))
            ax.setTextPen(pg.mkPen(t.muted))
        self.legend.setLabelTextColor(t.muted)
        self.legend.setBrush(pg.mkBrush(t.raised))
        self.legend.setPen(pg.mkPen(t.separator))
        if self.patterns is not None:
            self.patterns.refresh()
        if self.grid_choice != (grid := chart_look().grid):  # a chart's own grid stays until the choice for all changes
            self.grid_choice = grid
            self.set_grid(grid)

    def _sync(self) -> None:
        main = self.getPlotItem().getViewBox()
        for vb in self._extra:
            vb.setGeometry(main.sceneBoundingRect())
            vb.linkedViewChanged(main, vb.XAxis)

    def reset(self, x_label: str = "", x_unit: str = "") -> None:
        pi = self.getPlotItem()
        self.generation += 1
        for vb in self._extra:
            for item in list(vb.addedItems):
                vb.removeItem(item)
            pi.scene().removeItem(vb)
        for ax in self._axes:
            pi.layout.removeItem(ax)
            pi.scene().removeItem(ax)
        pi.clear()
        self.legend.clear()
        self._views, self._axes, self._extra = {}, [], []
        self.set_patterns(())
        pi.setLabel("bottom", x_label, units=x_unit or None)
        pi.setLabel("left", "", units=None)

    @staticmethod
    def axis_key(unit: str, hint: str = "") -> str:
        """Curves share an axis when they share its key: the unit, and for a unit that measures two things,
        which (temperatures and temperature differences, gas and liquid standard rates)."""
        if us.is_difference(unit, hint):
            return unit + "|Δ"
        if us.quantity_of(unit, hint) == "stdgas":
            return unit + "|gas"
        return unit

    def view_for(self, unit: str, hint: str = "") -> pg.ViewBox:
        key = self.axis_key(unit, hint)
        if key in self._views:
            return self._views[key]
        pi = self.getPlotItem()
        if not self._views:
            self._views[key] = pi.getViewBox()
            left = pi.getAxis("left")
            left.hint = hint
            pi.setLabel("left", "", units=None)  # the unit set again below: its display unit follows the hint
            pi.setLabel("left", "", units=unit or None)
            return self._views[key]
        vb = pg.ViewBox(enableMenu=False)  # the chart has its own menu: pyqtgraph's (5 ms an axis) is never built
        ax = UnitAxis("right", "y")
        ax.owner = self
        ax.hint = hint  # Mscf/d for a gas rate, not STB/d
        ax.setLabel("", units=unit or None)
        ax.setPen(pg.mkPen(tokens().border_strong))
        ax.setTextPen(pg.mkPen(tokens().muted))
        pi.layout.addItem(ax, 2, 3 + len(self._axes))  # column 2 holds the built-in right axis
        pi.scene().addItem(vb)
        ax.linkToView(vb)
        vb.setXLink(pi)
        self._axes.append(ax)
        self._extra.append(vb)
        self._views[key] = vb
        self._sync()
        return vb

    def add_curve(self, xs, ys, unit: str, name: str, color: str, dashed: bool | str = False,
                  symbol: str | None = None, hint: str | None = None) -> pg.PlotDataItem:
        """``dashed``: ``True`` or a dash name (``"dot"``…); colours come from ``series_style``. ``hint``: what
        the curve measures (its name by default), for the axis it goes on. ``"none"`` gives points and no line, hollow
        and larger than the dots of a curve."""
        vb = self.view_for(unit, name if hint is None else hint)
        own, symbol = symbol, symbol or ("o" if self.markers else None)
        curve = pg.PlotDataItem(list(xs), list(ys), pen=pg.mkPen(color, width=chart_look().width,
                                                                 style=pen_style(dashed)),
                                name=name, connect="finite", symbol=symbol, symbolSize=9 if dashed == "none" else 5,
                                symbolBrush=color if symbol and dashed != "none" else None,
                                symbolPen=pg.mkPen(color, width=1.5) if symbol else None)
        curve.own_symbol = own  # the markers button adds and takes away only its own dots
        if vb is self.getPlotItem().getViewBox():
            self.getPlotItem().addItem(curve)  # registers the named curve in the legend
        else:
            vb.addItem(curve)
            self.legend.addItem(curve, name)
        if self.log_y:
            curve.setLogMode(False, True)
        draw_fast(curve)
        return curve

    def rename(self, curve: pg.PlotDataItem, name: str) -> None:
        """Give ``curve`` another name, in the legend too."""
        if curve.name() == name:
            return
        curve.opts["name"] = name
        self.legend.rename(curve, name)

    def fix_y(self, ranges: dict[str, tuple[float, float]]) -> None:
        """Hold each Y axis at the range of its key (``axis_key``), or else of its unit, padded a little, instead of
        fitting the curves shown. On a log axis only positive ranges can be held."""
        for key, vb in self._views.items():
            span = ranges.get(key, ranges.get(key.split("|")[0]))
            if span is None:
                continue
            lo, hi = span
            if not (math.isfinite(lo) and math.isfinite(hi)):
                continue
            if self.log_y:
                if lo <= 0:
                    continue
                lo, hi = math.log10(lo), math.log10(hi)
            if hi <= lo:
                lo, hi = lo - 0.5, hi + 0.5
            vb.disableAutoRange(pg.ViewBox.YAxis)
            vb.setYRange(lo, hi, padding=0.05)

    def set_patterns(self, blocks: tuple[Block, ...]) -> None:
        """What the flow pattern numbers drawn mean, under the chart; without ``blocks`` there is no legend."""
        pi = self.getPlotItem()
        if self.patterns is not None:
            pi.layout.removeItem(self.patterns)
            pi.scene().removeItem(self.patterns)
            self.patterns = None
        if blocks:
            self.patterns = PatternLegend()
            self.patterns.set_blocks(blocks)
            self.patterns.setVisible(self.legend.isVisible())  # Legenda, in the chart's menu, shows or hides both
            pi.layout.addItem(self.patterns, 4, 0, 1, 3 + len(self._axes))

    def finish(self) -> None:
        for vb in self._extra:
            vb.enableAutoRange()
        self.getPlotItem().getViewBox().enableAutoRange()
        self._sync()
        self.crosshair.restore()


class KeptCurves:
    """The curves a chart tab drew last, and what they were drawn for (``layout``: the charts, axes, colours,
    dashes and markers of each curve, and whatever else changes the drawing).

    When the next drawing has the same layout (only the instant moved, the usual case of a time slider), the
    curves take the new data and names in place: the axes, the legend and the zoom stay, and nothing is built
    again (10 curves on 7 axes: about a quarter of the time). Clearing a chart (``MultiAxisPlot.reset``)
    forgets them.
    """

    def __init__(self, *plots: MultiAxisPlot):
        self.plots = plots
        self.layout: object = None
        self.curves: list[tuple[MultiAxisPlot, pg.PlotDataItem]] = []
        self.generations: tuple[int, ...] = ()
        self.look = chart_look()

    def same(self, layout: object) -> bool:
        return (self.look == chart_look() and self.layout is not None and layout == self.layout
                and tuple(p.generation for p in self.plots) == self.generations)

    def keep(self, layout: object, curves: list[tuple[MultiAxisPlot, pg.PlotDataItem]]) -> None:
        self.layout, self.curves, self.look = layout, curves, chart_look()
        self.generations = tuple(p.generation for p in self.plots)

    def update(self, data: list[tuple[object, object, str]]) -> None:
        """``(xs, ys, name)`` per kept curve, in the order they were drawn."""
        for (plot, curve), (xs, ys, name) in zip(self.curves, data):
            curve.setData(xs, ys)
            draw_fast(curve)
            plot.rename(curve, name)
        for p in self.plots:
            p.crosshair.restore()  # with the new values
