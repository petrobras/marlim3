"""Parts of ``PlotView``: the crosshair readout, the value tracker, markers, the axis units it remembers, and
its right-click menu."""

from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QFileDialog, QMenu

from ..core import unit_system as us
from ..core import units as units_mod
from ..core.dat import write_csv
from ..core.i18n import tr
from .theme import tokens

MAX_READOUT_CURVES = 8


def export_csv(view) -> None:
    from .plotting import report

    path, _ = QFileDialog.getSaveFileName(view, tr("plot.exportCsv"), view.export_name + ".csv", "CSV (*.csv)")
    if path:
        try:
            write_csv(path, view.table())
        except OSError as e:
            report(view, str(e))


def fit_y_visible(view) -> None:
    for vb in view.viewboxes():
        vb.setAutoVisible(y=True)
        vb.enableAutoRange(axis=pg.ViewBox.YAxis)


def set_legend(view, on: bool) -> None:
    """The legend of the curves, and the one of the flow patterns under the chart."""
    for legend in (view.getPlotItem().legend, getattr(view, "patterns", None)):
        if legend is not None:
            legend.setVisible(on)


def check_action(menu: QMenu, text: str, checked: bool, slot) -> QAction:
    a = QAction(text, menu, checkable=True, checked=checked)
    a.toggled.connect(slot)
    menu.addAction(a)
    return a


def apply_markers(view, on: bool) -> None:
    """A dot on every point of the named curves (``on``), in each curve's colour. Curves drawn with markers of
    their own (series past the twelfth, the owner's choice) keep them."""
    for c in view.named_curves(visible_only=False):
        if not hasattr(c, "own_symbol"):
            c.own_symbol = c.opts.get("symbol")
        if c.own_symbol is not None:
            continue
        if on:
            color = pg.mkPen(c.opts.get("pen")).color()
            c.setSymbol("o")
            c.setSymbolSize(5)
            c.setSymbolBrush(color)
            c.setSymbolPen(color)
        else:
            c.setSymbol(None)


def _axis_for(view, vb):
    """The unit axis that shows ``vb``'s Y (the left one for the main view box)."""
    pi = view.getPlotItem()
    if vb is pi.getViewBox():
        return pi.getAxis("left")
    return next((a for a in view.units.axes() if a.linkedView() is vb), None)


def _shown(axis, value: float) -> tuple[str, str]:
    """``value`` (in the source unit) as the axis shows it: the title and the number with its unit."""
    if axis is None:
        return "", f"{value:.6g}"
    a, b = axis._ab if hasattr(axis, "_ab") else (1.0, 0.0)
    unit = axis.shown_unit() if hasattr(axis, "shown_unit") else ""
    text = f"{a * value + b:.6g}"
    return getattr(axis, "title", "") or "", f"{text} {unit}" if unit and unit != "-" else text


def _samples(curve) -> tuple:
    """Every sample of ``curve`` in the coordinates of its view (``getData`` gives a long curve reduced)."""
    xs, ys = curve.getOriginalDataset()
    if xs is None or not len(xs):
        return None, None
    log_x, log_y = curve.opts.get("logMode", (False, False))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.log10(xs) if log_x else xs, np.log10(ys) if log_y else ys


class Tracker:
    """Track values: the point of the curve nearest to the pointer gets a dot and a label with its X and Y,
    in the units the axes show."""

    def __init__(self, view):
        self.view = view
        self.on = False
        self.items: tuple = ()  # dot, label
        self.host = None  # the view box the items are in

    def set(self, on: bool) -> None:
        self.on = on
        if on:
            self.view.crosshair.set(False)
        else:
            self.hide()

    def hide(self) -> None:
        if self.host is not None:
            for it in self.items:
                try:
                    if it.scene() is not None:
                        self.host.removeItem(it)
                except RuntimeError:  # the view box went with a redraw (an extra axis of MultiAxisPlot)
                    pass
        self.items, self.host = (), None

    def nearest(self, scene_pos: QPointF):
        """``(curve, x, y)`` of the visible point nearest to ``scene_pos`` (in pixels), or None."""
        best, best_d = None, math.inf
        for c in self.view.named_curves():
            vb = c.getViewBox()
            xs, ys = _samples(c)
            if vb is None or xs is None:
                continue
            pw, ph = vb.viewPixelSize()
            if not pw or not ph:
                continue
            p = vb.mapSceneToView(scene_pos)
            with np.errstate(invalid="ignore"):
                d = np.hypot((np.asarray(xs, float) - p.x()) / pw, (np.asarray(ys, float) - p.y()) / ph)
            if not np.isfinite(d).any():
                continue
            i = int(np.nanargmin(d))
            if d[i] < best_d:
                best, best_d = (c, float(xs[i]), float(ys[i])), float(d[i])
        return best

    def text(self, curve, x: float, y: float) -> str:
        log_x, log_y = curve.opts.get("logMode", (False, False))
        x_value = 10 ** x if log_x else x
        y_value = 10 ** y if log_y else y
        x_title, x_text = _shown(self.view.getPlotItem().getAxis("bottom"), x_value)
        y_title, y_text = _shown(_axis_for(self.view, curve.getViewBox()), y_value)
        return "\n".join([curve.name(), f"{x_title or 'x'} = {x_text}", f"{y_title or 'y'} = {y_text}"])

    def moved(self, scene_pos: QPointF) -> None:
        if not self.on:
            return
        main = self.view.getPlotItem().getViewBox()
        found = self.nearest(scene_pos) if main.sceneBoundingRect().contains(scene_pos) else None
        if found is None:
            self.hide()
            return
        curve, x, y = found
        vb = curve.getViewBox()
        if vb is not self.host or not self.items or any(it.scene() is None for it in self.items):
            self.hide()
            t = tokens()
            dot = pg.ScatterPlotItem(size=10, pen=pg.mkPen(t.surface, width=2))
            label = pg.TextItem(color=t.text, fill=pg.mkBrush(t.raised), border=pg.mkPen(t.separator))
            for it in (dot, label):
                it.setZValue(60)
                vb.addItem(it, ignoreBounds=True)
            self.items, self.host = (dot, label), vb
        dot, label = self.items
        color = pg.mkPen(curve.opts.get("pen")).color()
        dot.setData([x], [y], brush=pg.mkBrush(color))
        label.setText(self.text(curve, x, y))
        (x0, x1), (y0, y1) = vb.viewRange()
        label.setAnchor((1.05 if x > (x0 + x1) / 2 else -0.05, -0.1 if y > (y0 + y1) / 2 else 1.1))
        label.setPos(x, y)


class Crosshair:
    """Dashed lines under the pointer and the value of each visible curve there."""

    def __init__(self, view):
        self.view = view
        self.on = False
        self.items = ()  # vertical line, horizontal line, readout text
        self.at: QPointF | None = None  # where the pointer was last, in the scene

    def restore(self) -> None:
        """The chart was drawn again, which took the cursor away with the curves: put it back, with the values
        of the new ones."""
        if not self.on:
            return
        for it in self.items:
            if it.scene() is None:
                self.view.getPlotItem().addItem(it, ignoreBounds=True)
        if self.at is not None:
            self.moved(self.at)

    def set(self, on: bool) -> None:
        self.on = on
        if on:
            self.view.tracker.set(False)
        pi = self.view.getPlotItem()
        if on and not self.items:
            pen = pg.mkPen(tokens().text_subtle, width=1, style=Qt.PenStyle.DashLine)
            self.items = (pg.InfiniteLine(angle=90, movable=False, pen=pen),
                          pg.InfiniteLine(angle=0, movable=False, pen=pen),
                          pg.TextItem(color=tokens().text, anchor=(0, 1), fill=pg.mkBrush(tokens().raised)))
            for it in self.items:
                it.setZValue(50)
                pi.addItem(it, ignoreBounds=True)
        elif not on and self.items:
            for it in self.items:
                pi.removeItem(it)
            self.items = ()

    def readout(self, x: float) -> str:
        """Value of each visible curve at the point nearest to ``x``, in the units the axes show."""
        x_axis = self.view.getPlotItem().getAxis("bottom")
        lines = [f"{x_axis.title or 'x' if hasattr(x_axis, 'title') else 'x'} = {_shown(x_axis, x)[1]}"]
        for c in self.view.named_curves()[:MAX_READOUT_CURVES]:
            xs, ys = _samples(c)
            if xs is None or not np.isfinite(xs).any():
                continue
            i = int(np.nanargmin(np.abs(xs - x)))
            log_y = c.opts.get("logMode", (False, False))[1]
            y = 10 ** float(ys[i]) if log_y else float(ys[i])
            lines.append(f"{c.name()}: {_shown(_axis_for(self.view, c.getViewBox()), y)[1]}")
        return "\n".join(lines)

    def moved(self, scene_pos: QPointF) -> None:
        self.at = scene_pos
        if not self.on or not self.items:
            return
        vb = self.view.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(scene_pos):
            return
        p = vb.mapSceneToView(scene_pos)
        vline, hline, text = self.items
        vline.setPos(p.x())
        hline.setPos(p.y())
        text.setText(self.readout(p.x()))
        text.setPos(p.x(), p.y())


class AxisUnits:
    """The unit each axis of a chart is shown in, remembered per chart (``units_key``) and axis role."""

    def __init__(self, view):
        self.view = view

    def axes(self) -> list:
        from .plotting import UnitAxis

        pi = self.view.getPlotItem()
        found = [pi.getAxis("bottom"), pi.getAxis("left")] + list(getattr(self.view, "_axes", []))
        return [a for a in found if isinstance(a, UnitAxis)]

    def _pref(self, axis):
        from ..app import preferences as pref

        return pref.AXIS_UNIT.of(self.view.units_key, axis.role or "y",
                                 units_mod.canonical(axis.source_unit) or axis.source_unit or "-")

    def saved(self, axis) -> str | None:
        from ..app.services import services

        choices = units_mod.choices(axis.source_unit)
        if not choices:
            return None
        value = services().prefs.get(self._pref(axis))
        if value not in choices:  # else Preferências › Unidades
            value = us.current().display_unit(axis.source_unit, getattr(axis, "hint", "") or axis.title)
        if value not in choices:
            return None
        if axis.logMode and units_mod.transform(axis.source_unit, value, axis.difference)[1]:
            return None  # an offset (°F of °C) cannot be shown on a log axis
        return value

    def set(self, axis, unit: str | None) -> None:
        from ..app.services import services

        axis.set_display(unit)  # the source unit, chosen, is saved too: it wins over the unit system
        services().prefs.set(self._pref(axis), axis.display_unit or units_mod.canonical(axis.source_unit) or "")

    def follow(self) -> None:
        """The units shown changed: every axis not chosen for this chart follows them."""
        for axis in self.axes():
            if axis.source_unit:
                axis.set_display(self.saved(axis))

    def at(self, scene_pos: QPointF):
        return next((a for a in self.axes() if a.isVisible() and a.sceneBoundingRect().contains(scene_pos)), None)

    def items(self, menu: QMenu, axis) -> None:
        group = QActionGroup(menu)
        current = units_mod.canonical(axis.shown_unit())
        log_offset = axis.logMode  # temperatures (with an offset) cannot be shown on a log axis
        for unit in axis.choices():
            act = menu.addAction(unit)
            act.setCheckable(True)
            act.setChecked(unit == current)
            _a, b = units_mod.transform(axis.source_unit, unit, axis.difference)
            act.setEnabled(not (log_offset and b))
            group.addAction(act)
            act.triggered.connect(lambda _c=False, u=unit: self.set(axis, u))

    @staticmethod
    def name(axis) -> str:
        return f"{axis.title} ({axis.shown_unit()})" if axis.title else str(axis.shown_unit())


def _series_items(view, menu: QMenu, scene_pos: QPointF) -> None:
    curve = view.curve_at(scene_pos) if view.series_menu else None
    if curve is not None:
        title = menu.addAction(curve.name())
        title.setEnabled(False)
        menu.addAction(tr("plot.hideSeries"), lambda: view.set_series_visible(curve, False))
        menu.addAction(tr("plot.onlySeries"), lambda: view.only_series(curve))
        menu.addAction(tr("plot.copySeries"), lambda: view.copy_data([curve]))
        menu.addSeparator()
    if view.series_menu and view._hidden:
        menu.addAction(tr("plot.showAll"), view.show_all_series)
        menu.addSeparator()


def build_menu(view, scene_pos: QPointF) -> QMenu:
    """The chart's right-click menu at ``scene_pos``: axis units, the owner's items, the series, the chart."""
    from .plotting import submenu

    menu = QMenu(view)
    units = view.units
    axis = units.at(scene_pos)
    if axis is not None and axis.choices():  # right-click on an axis: its units first
        title = menu.addAction(tr("plot.axisUnit", axis=units.name(axis)))
        title.setEnabled(False)
        units.items(menu, axis)
        menu.addSeparator()
    for fn in view.extenders:
        before = len(menu.actions())
        fn(menu, scene_pos)
        if len(menu.actions()) > before:
            menu.addSeparator()
    _series_items(view, menu, scene_pos)

    has_data = bool(view.named_curves())
    menu.addAction(tr("plot.copyImage"), view.copy_image)
    menu.addAction(tr("plot.copyData"), view.copy_data).setEnabled(has_data)
    menu.addAction(tr("plot.saveImage"), view.save_image)
    menu.addAction(tr("plot.exportCsv"), lambda: export_csv(view)).setEnabled(has_data)
    menu.addSeparator()
    menu.addAction(tr("plot.resetZoom"), view.reset_zoom)
    menu.addAction(tr("plot.fitY"), lambda: fit_y_visible(view))
    mode = submenu(menu, tr("plot.mode"))
    group = QActionGroup(mode)
    for rect, key in ((False, "plot.mode.pan"), (True, "plot.mode.rect")):
        a = QAction(tr(key), mode, checkable=True, checked=view.mouse_mode_rect() == rect)
        a.triggered.connect(lambda _c=False, r=rect: view.set_mouse_mode(r))
        group.addAction(a)
        mode.addAction(a)
    menu.addSeparator()
    check_action(menu, tr("plot.grid"), view.grid_on, view.set_grid)
    legend = view.getPlotItem().legend
    if legend is not None:
        check_action(menu, tr("plot.legend"), legend.isVisible(), lambda on: set_legend(view, on))
    check_action(menu, tr("plot.track"), view.tracker.on, view.set_tracking)
    check_action(menu, tr("plot.crosshair"), view.crosshair.on, view.set_crosshair)
    if view.toolbar.has("markers"):
        check_action(menu, tr("plot.markers"), view.markers, view.set_markers)
    if view.log_y_allowed:
        check_action(menu, tr("plot.logY"), view.log_y, view.set_log_y)
    convertible = [a for a in units.axes() if a.isVisible() and a.choices()]
    if convertible:  # every axis, also reachable by right-clicking the axis itself
        sub = submenu(menu, tr("plot.units"))
        for a in convertible:
            units.items(submenu(sub, units.name(a)), a)
        sub.addSeparator()
        sub.addAction(tr("plot.units.reset"), lambda: [units.set(a, None) for a in convertible])
    return menu
