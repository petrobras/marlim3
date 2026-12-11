"""Parts of ``PlotView``: the crosshair readout, the axis units it remembers, and its right-click menu."""

from __future__ import annotations

import csv
import io

import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QFileDialog, QMenu

from ..core import units as units_mod
from ..core.i18n import tr
from .theme import tokens

MAX_READOUT_CURVES = 8


def write_csv(path: str, rows: list[list[str]]) -> None:
    buf = io.StringIO()
    csv.writer(buf, delimiter=";", lineterminator="\n").writerows(rows)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(buf.getvalue())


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
    legend = view.getPlotItem().legend
    if legend is not None:
        legend.setVisible(on)


def check_action(menu: QMenu, text: str, checked: bool, slot) -> QAction:
    a = QAction(text, menu, checkable=True, checked=checked)
    a.toggled.connect(slot)
    menu.addAction(a)
    return a


class Crosshair:
    """Dashed lines under the pointer and the value of each visible curve there."""

    def __init__(self, view):
        self.view = view
        self.on = False
        self.items = ()  # vertical line, horizontal line, readout text

    def set(self, on: bool) -> None:
        self.on = on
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
        """Value of each visible curve at the point nearest to ``x``."""
        lines = [f"x = {x:.6g}"]
        for c in self.view.named_curves()[:MAX_READOUT_CURVES]:
            xs, ys = c.getData()
            if xs is None or not len(xs):
                continue
            i = min(range(len(xs)), key=lambda k: abs(float(xs[k]) - x))
            lines.append(f"{c.name()}: {float(ys[i]):.6g}")
        return "\n".join(lines)

    def moved(self, scene_pos: QPointF) -> None:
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

        if not units_mod.choices(axis.source_unit):
            return None
        value = services().prefs.get(self._pref(axis))
        return value if value in units_mod.choices(axis.source_unit) else None

    def set(self, axis, unit: str | None) -> None:
        from ..app.services import services

        axis.set_display(unit)
        services().prefs.set(self._pref(axis), axis.display_unit or "")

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
            _a, b = units_mod.transform(axis.source_unit, unit)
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
    check_action(menu, tr("plot.crosshair"), view.crosshair.on, view.set_crosshair)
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
