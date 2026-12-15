"""Multi-axis line chart: one Y axis per unit, never mixing incompatible quantities."""

from __future__ import annotations

import math

import numpy as np

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from ..core import unit_system as us
from .live import Themed, UnitAware
from .design import charts as design
from .plotting import PlotView, UnitAxis
from .theme import tokens

PEN_STYLES = {"solid": Qt.PenStyle.SolidLine, "dash": Qt.PenStyle.DashLine, "dot": Qt.PenStyle.DotLine,
              "dashdot": Qt.PenStyle.DashDotLine}


def series_style(n: int) -> design.SeriesStyle:
    """The style of the ``n``-th series in the current theme (``design.charts.series``)."""
    return design.series(n, tokens().name)


def series_color(n: int) -> str:
    """The colour of the ``n``-th category in the current theme."""
    return design.color(n, tokens().name)


DOWNSAMPLE_FROM = 5000  # points; fewer are drawn as they are


def _ascending(xs) -> bool:
    d = np.diff(np.asarray(xs, dtype=float))
    return bool(len(d)) and bool(np.all(d[np.isfinite(d)] >= 0))


def pen_style(dash: str | bool) -> Qt.PenStyle:
    """A dash name of ``design.charts.DASHES`` (``True`` means ``"dash"``) as a Qt pen style."""
    if isinstance(dash, bool):
        dash = "dash" if dash else "solid"
    return PEN_STYLES.get(dash, Qt.PenStyle.SolidLine)


class MultiAxisPlot(Themed, UnitAware, PlotView):
    def __init__(self, parent: QWidget | None = None, legend_top: bool = False, log_y: bool = False,
                 export_name: str = "grafico", units_key: str | None = None):
        super().__init__(parent, log_y=log_y, export_name=export_name, units_key=units_key)
        pi = self.getPlotItem()
        if legend_top:
            self.legend = pi.addLegend(offset=(10, 5), colCount=4)
        else:
            self.legend = pi.addLegend(offset=(-10, 10))
        self._views: dict[str, pg.ViewBox] = {}
        self._axes: list[pg.AxisItem] = []
        self._extra: list[pg.ViewBox] = []
        pi.getViewBox().sigResized.connect(self._sync)
        self.apply_theme()

    def viewboxes(self) -> list[pg.ViewBox]:
        return [self.getPlotItem().getViewBox()] + list(self._extra)

    def apply_units(self) -> None:
        self.units.follow()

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

    def _sync(self) -> None:
        main = self.getPlotItem().getViewBox()
        for vb in self._extra:
            vb.setGeometry(main.sceneBoundingRect())
            vb.linkedViewChanged(main, vb.XAxis)

    def reset(self, x_label: str = "", x_unit: str = "") -> None:
        pi = self.getPlotItem()
        for vb in self._extra:
            for item in list(vb.addedItems):
                vb.removeItem(item)
            pi.scene().removeItem(vb)
            if getattr(vb, "menu", None) is not None:
                vb.menu.deleteLater()  # pyqtgraph's menu of an extra axis: gone with the axis
        for ax in self._axes:
            pi.layout.removeItem(ax)
            pi.scene().removeItem(ax)
        pi.clear()
        self.legend.clear()
        self._views, self._axes, self._extra = {}, [], []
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
        vb = pg.ViewBox()
        if getattr(vb, "menu", None) is not None:
            vb.menu.setParent(self, vb.menu.windowFlags())  # never shown; owned by the chart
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
        the curve measures (its name by default), for the axis it goes on."""
        vb = self.view_for(unit, name if hint is None else hint)
        own, symbol = symbol, symbol or ("o" if self.markers else None)
        curve = pg.PlotDataItem(list(xs), list(ys), pen=pg.mkPen(color, width=design.LINE_WIDTH,
                                                                 style=pen_style(dashed)),
                                name=name, connect="finite", symbol=symbol, symbolSize=5,
                                symbolBrush=color if symbol else None, symbolPen=color if symbol else None)
        curve.own_symbol = own  # the markers button adds and takes away only its own dots
        if len(curve.xData) > DOWNSAMPLE_FROM and _ascending(curve.xData):
            # a time series: draw only what is in view, at most a few points per pixel (peaks kept);
            # copies and exports still take every sample (``xData``/``yData``)
            curve.setDownsampling(auto=True, method="peak")
            curve.setClipToView(True)
        if vb is self.getPlotItem().getViewBox():
            self.getPlotItem().addItem(curve)  # registers the named curve in the legend
        else:
            vb.addItem(curve)
            self.legend.addItem(curve, name)
        if self.log_y:
            curve.setLogMode(False, True)
        return curve

    def fix_y(self, ranges: dict[str, tuple[float, float]]) -> None:
        """Hold each unit's Y axis at ``ranges[unit]`` (min, max), padded a little, instead of fitting the
        curves shown. On a log axis only positive ranges can be held."""
        for key, vb in self._views.items():
            unit = key.split("|")[0]
            if unit not in ranges:
                continue
            lo, hi = ranges[unit]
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

    def finish(self) -> None:
        for vb in self._extra:
            vb.enableAutoRange()
        self.getPlotItem().getViewBox().enableAutoRange()
        self._sync()
