"""PlotView: the base of every chart, with one consistent toolbar and right-click menu.

A small toolbar in the top-right corner (``plot_toolbar``), shown while the pointer is over the chart: fit to
the window, track values (the nearest curve point with its X and Y), markers, copy as image, copy as data.

pyqtgraph's own menus stay off. Right-click (without dragging) opens:

* Copiar imagem · Copiar dados · Salvar imagem… · Exportar CSV…
* Redefinir zoom (also double-click on empty space and the Home key)
* Ajustar eixo Y aos dados visíveis
* Modo › Arrastar / Zoom por retângulo
* Grade · Legenda · Acompanhar valores · Cursor com leitura · Marcadores
* Escala log (Y) — only on charts that allow it
* for the curve under the pointer: Ocultar esta série · Mostrar só esta série ·
  Copiar valores da série · Mostrar todas as séries

Owners add their own items with ``add_menu_extender(fn(menu, scene_pos))``.
"""

from __future__ import annotations

import html
import math
from collections.abc import Callable
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QWidget

from ..core import unit_system as us
from ..core import units as units_mod
from ..core.i18n import tr
from . import plot_menu
from .plot_toolbar import ChartToolbar
from .theme import tokens

HIT_PX = 8  # how close (in pixels) the pointer must be to a curve point
MenuExtender = Callable[[QMenu, QPointF], None]


def _fmt(v: float) -> str:
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.10g}"


def export_plot(item, path: str, width: int = 1200, height: int = 700) -> None:
    """Export a pyqtgraph plot item at ``width`` × ``height``: SVG as vectors, PNG at twice that
    (``design.charts.EXPORT_SCALE``) so the image stays sharp in reports and on HiDPI screens.

    Both are drawn here rather than by pyqtgraph's exporters: its SVG exporter cannot read the
    path data recent Qt versions write (it fails on every chart), and its image exporter scales
    the axis text but not the lines and the legend."""
    from PySide6.QtCore import QRect, QSize
    from PySide6.QtGui import QImage
    from PySide6.QtSvg import QSvgGenerator

    from .design.charts import EXPORT_SCALE

    if path.lower().endswith(".svg"):
        device = QSvgGenerator()
        device.setFileName(path)
        device.setSize(QSize(width, height))
        device.setViewBox(QRect(0, 0, width, height))
        device.setResolution(96)  # CSS pixels: the file says width × height px at the standard 96 dpi
        device.setTitle(Path(path).stem)
        _paint_plot(item, device, width, height)
        return
    device = QImage(width * EXPORT_SCALE, height * EXPORT_SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    device.setDevicePixelRatio(EXPORT_SCALE)
    _paint_plot(item, device, width, height)
    if not device.save(path):
        raise OSError(tr("export.failed", path=path))


def _paint_plot(item, device, width: int, height: int) -> None:
    """Lay ``item`` out at ``width`` × ``height`` for a moment and draw its scene region on ``device``."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter

    scene = item.scene()
    old = item.geometry()
    painter = QPainter(device)
    items = [i for i in scene.items() if hasattr(i, "setExportMode")]
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        target = QRectF(0, 0, width, height)
        painter.fillRect(target, QColor(tokens().surface))
        item.setGeometry(QRectF(old.topLeft(), target.size()))
        for i in items:  # markers as vectors, not cached pixmaps
            i.setExportMode(True, {"painter": painter, "antialias": True, "background": tokens().surface})
        scene.render(painter, target, item.sceneBoundingRect())
    finally:
        for i in items:
            i.setExportMode(False, {})
        painter.end()
        item.setGeometry(old)


def report(parent: QWidget, message: str) -> None:
    win = parent.window()
    if hasattr(win, "notify"):
        win.notify(message)  # a toast over the window
    elif hasattr(win, "statusBar"):
        win.statusBar().showMessage(message, 8000)


def save_image_dialog(parent: QWidget, item, name: str) -> None:
    path, _ = QFileDialog.getSaveFileName(parent, tr("export.image"), name, "PNG (*.png);;SVG (*.svg)")
    if path:
        if not path.lower().endswith((".png", ".svg")):
            path += ".png"
        try:
            export_plot(item, path)
        except Exception as e:  # noqa: BLE001 - reported to the user
            report(parent, str(e))


def submenu(menu, title: str) -> QMenu:
    """A menu owned by ``menu`` (a QMenu or QMenuBar).

    ``addMenu(title)`` can lose its C++ object in PySide6 once the Python name goes away.
    """
    sub = QMenu(title, menu)
    menu.addMenu(sub)
    return sub


def _loose_menus() -> set:
    return {w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu)}


# Units that would take pyqtgraph's automatic prefix (m → km by range) without a chosen unit: none. The unit
# menu shows the source unit checked, so the axis shows it too; km, min… are chosen from that menu.
AUTO_PREFIX_UNITS: tuple[str, ...] = ()


class UnitAxis(pg.AxisItem):
    """Axis whose tick labels can be shown in another unit of the same quantity (m → ft, kgf/cm2 → bar).

    Only the labels change (``display = a * value + b``); the plotted data keep
    the source unit. Works in log mode for units without offset.
    """

    def __init__(self, orientation: str, role: str = "", **kwargs):
        self.title = ""
        self.source_unit: str | None = None
        self.display_unit: str | None = None  # None: as the source says
        self.role = role or ("x" if orientation in ("bottom", "top") else "y")
        self.owner = None  # the PlotView that remembers the choice
        self.hint = ""  # the name of what the axis measures: gas or liquid, a temperature or a difference
        super().__init__(orientation, **kwargs)

    @property
    def difference(self) -> bool:
        """The axis measures temperature differences (subcooling): converted without the offset."""
        return us.is_difference(self.source_unit, self.hint or self.title)

    @property
    def _ab(self) -> tuple[float, float]:
        if not self.display_unit:
            return 1.0, 0.0
        return units_mod.transform(self.source_unit, self.display_unit, self.difference)

    def choices(self) -> list[str]:
        return units_mod.choices(self.source_unit)

    def setLabel(self, text=None, units=None, unitPrefix=None, **kwargs):  # noqa: N802 - pyqtgraph API
        if not hasattr(self, "role"):  # called by AxisItem.__init__
            return super().setLabel(text, units, unitPrefix, **kwargs)
        self.title = text or ""
        if units != self.source_unit:
            self.source_unit = units or None
            self.display_unit = self.owner.units.saved(self) if self.owner is not None else None
        self._apply_label(**kwargs)

    def set_display(self, unit: str | None) -> None:
        self.display_unit = unit or None  # choosing the source unit too: it turns the automatic prefix off
        self._apply_label()
        self.picture = None
        self.update()

    def shown_unit(self) -> str | None:
        return self.display_unit or self.source_unit

    def _apply_label(self, **kwargs) -> None:
        unit = self.shown_unit()
        self.autoSIPrefix = self.display_unit is None and self.source_unit in AUTO_PREFIX_UNITS
        # °F, not F; as it is written: pyqtgraph would read HTML in a column's name
        super().setLabel(html.escape(self.title, quote=False),
                         html.escape(units_mod.label(unit), quote=False) if unit else unit, **kwargs)
        self.updateAutoSIPrefix()

    def updateAutoSIPrefix(self) -> None:  # noqa: N802 - pyqtgraph API
        """pyqtgraph applies the prefix (k, m, µ…) here even when ``autoSIPrefix`` is off: a chosen unit
        would read "km" for m and "kcm" for cm. Off means no prefix and no scaling."""
        if self.autoSIPrefix:
            return super().updateAutoSIPrefix()
        self.autoSIPrefixScale = 1.0
        self.labelUnitPrefix = ""
        self._updateLabel()

    def tickValues(self, minVal, maxVal, size):  # noqa: N802,N803 - pyqtgraph API
        a, b = self._ab
        if (a, b) == (1.0, 0.0) or a <= 0:
            return super().tickValues(minVal, maxVal, size)
        if self.logMode:
            s = math.log10(a)
            return [(sp, [v - s for v in vals]) for sp, vals in super().tickValues(minVal + s, maxVal + s, size)]
        levels = super().tickValues(a * minVal + b, a * maxVal + b, size)
        return [(sp / a if sp else sp, [(v - b) / a for v in vals]) for sp, vals in levels]

    def tickStrings(self, values, scale, spacing):  # noqa: N802 - pyqtgraph API
        a, b = self._ab
        if (a, b) == (1.0, 0.0) or a <= 0:
            return super().tickStrings(values, scale, spacing)
        if self.logMode:
            s = math.log10(a)
            return super().tickStrings([v + s for v in values], scale, spacing)
        return super().tickStrings([a * v + b for v in values], scale, spacing * a if spacing else spacing)


def _axis_of(view, curve) -> pg.AxisItem | None:
    """The Y axis ``curve`` is read on: the left one, or the extra axis linked to its view box."""
    vb = curve.getViewBox()
    pi = view.getPlotItem()
    if vb is None or vb is pi.getViewBox():
        return pi.getAxis("left")
    return next((a for a in getattr(view, "_axes", []) if a.linkedView() is vb), None)


def _shown(axis, value: float) -> float:
    """``value`` (in the source unit, never its log) as the axis shows it."""
    if not isinstance(axis, UnitAxis):
        return value
    a, b = axis._ab
    return a * value + b


def _unit_suffix(axis) -> str:
    unit = axis.shown_unit() if isinstance(axis, UnitAxis) else None
    return f" ({units_mod.label(unit)})" if unit else ""


class PlotView(pg.PlotWidget):
    def __init__(self, parent: QWidget | None = None, *, log_y: bool = False, series_menu: bool = True,
                 export_name: str = "grafico", units_key: str | None = None):
        before = _loose_menus()
        super().__init__(parent)
        self.units_key = units_key or export_name  # each chart remembers its own axis units
        axes = {"left": UnitAxis("left", "y"), "bottom": UnitAxis("bottom", "x")}
        for ax in axes.values():
            ax.owner = self
        self.getPlotItem().setAxisItems(axes)
        # pyqtgraph creates its own option menus (Plot Options, axes, mouse mode) without a parent; they are
        # never shown here (the chart has its own menu) and would outlive the chart: the chart owns them.
        for menu in _loose_menus() - before:
            menu.setParent(self, menu.windowFlags())
        self.setMenuEnabled(False)
        self.hideButtons()
        self.log_y_allowed = log_y
        self.series_menu = series_menu
        self.export_name = export_name
        self.extenders: list[MenuExtender] = []
        self.grid_on = True
        self.log_y = False
        self.markers = False  # a dot on every point of the named curves
        self.on_markers: Callable[[bool], None] | None = None  # an owner that draws its curves with markers itself
        self.reset_on_double_click = True  # False: the owner handles double clicks
        self.crosshair = plot_menu.Crosshair(self)
        self.tracker = plot_menu.Tracker(self)
        self.units = plot_menu.AxisUnits(self)
        self._hidden: set[int] = set()  # id() of curves hidden from the menu
        self.showGrid(x=True, y=True, alpha=0.18)
        self.scene().sigMouseClicked.connect(self._scene_clicked)
        self.scene().sigMouseMoved.connect(self.crosshair.moved)
        self.scene().sigMouseMoved.connect(self.tracker.moved)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toolbar = ChartToolbar(self)

    # ---- data access

    def viewboxes(self) -> list[pg.ViewBox]:
        """Main view box first, then the extra (right-axis) ones of multi-axis charts."""
        return [self.getPlotItem().getViewBox()]

    def curves(self, visible_only: bool = False) -> list[pg.PlotDataItem]:
        items = []
        for vb in self.viewboxes():
            for it in vb.addedItems:
                if isinstance(it, pg.PlotDataItem) and (not visible_only or it.isVisible()):
                    items.append(it)
        return items

    def named_curves(self, visible_only: bool = True) -> list[pg.PlotDataItem]:
        return [c for c in self.curves(visible_only) if c.name()]

    def curve_at(self, scene_pos: QPointF) -> pg.PlotDataItem | None:
        best, best_d = None, HIT_PX
        for curve in self.named_curves():
            vb = curve.getViewBox()
            xs, ys = curve.getData()
            if vb is None or xs is None or not len(xs):
                continue
            step = max(1, len(xs) // 4000)  # keep the search cheap on long series
            for x, y in zip(xs[::step], ys[::step]):
                if x is None or y is None or math.isnan(x) or math.isnan(y):
                    continue
                p = vb.mapViewToScene(QPointF(float(x), float(y)))
                d = math.hypot(p.x() - scene_pos.x(), p.y() - scene_pos.y())
                if d < best_d:
                    best, best_d = curve, d
        return best

    def table(self, curves: list[pg.PlotDataItem] | None = None) -> list[list[str]]:
        """Rows of ``x, y`` column pairs, one pair per curve, with the curve names on top."""
        curves = self.named_curves() if curves is None else curves
        if not curves:
            return []
        data = [(c.xData, c.yData) for c in curves]  # the source data: never the log10 of a log axis
        x_axis = self.getPlotItem().getAxis("bottom")
        y_axes = [_axis_of(self, c) for c in curves]  # the values as the axes show them (unit chosen)
        header = []
        for c, y_axis in zip(curves, y_axes):
            header += [f"{c.name()} · x" + _unit_suffix(x_axis), f"{c.name()} · y" + _unit_suffix(y_axis)]
        rows = [header]
        n = max((len(xs) if xs is not None else 0) for xs, _ys in data)
        for i in range(n):
            row = []
            for (xs, ys), y_axis in zip(data, y_axes):
                if xs is not None and i < len(xs):
                    row += [_fmt(_shown(x_axis, float(xs[i]))), _fmt(_shown(y_axis, float(ys[i])))]
                else:
                    row += ["", ""]
            rows.append(row)
        return rows

    # ---- commands

    def copy_image(self) -> None:
        """The chart as shown, without its toolbar."""
        shown = self.toolbar.isVisible()
        self.toolbar.hide()
        QGuiApplication.clipboard().setImage(self.grab().toImage())
        self.toolbar.setVisible(shown)

    def copy_data(self, curves: list[pg.PlotDataItem] | None = None) -> None:
        QGuiApplication.clipboard().setText("\n".join("\t".join(r) for r in self.table(curves)))

    def save_image(self) -> None:
        save_image_dialog(self, self.getPlotItem(), self.export_name + ".png")

    def reset_zoom(self) -> None:
        for vb in self.viewboxes():
            vb.enableAutoRange()
            vb.autoRange()

    def set_mouse_mode(self, rect: bool) -> None:
        for vb in self.viewboxes():
            vb.setMouseMode(pg.ViewBox.RectMode if rect else pg.ViewBox.PanMode)

    def mouse_mode_rect(self) -> bool:
        return self.viewboxes()[0].state["mouseMode"] == pg.ViewBox.RectMode

    def set_grid(self, on: bool) -> None:
        self.grid_on = on
        self.showGrid(x=on, y=on, alpha=0.18)

    def set_log_y(self, on: bool) -> None:
        self.log_y = on
        pi = self.getPlotItem()
        pi.setLogMode(x=False, y=on)
        for vb in self.viewboxes()[1:]:
            for it in vb.addedItems:
                if isinstance(it, pg.PlotDataItem):
                    it.setLogMode(False, on)
        for ax in getattr(self, "_axes", []):
            ax.setLogMode(False, on)
        self.reset_zoom()

    def set_series_visible(self, curve: pg.PlotDataItem, visible: bool) -> None:
        curve.setVisible(visible)
        (self._hidden.discard if visible else self._hidden.add)(id(curve))

    def only_series(self, curve: pg.PlotDataItem) -> None:
        for c in self.named_curves(visible_only=False):
            self.set_series_visible(c, c is curve)

    def show_all_series(self) -> None:
        for c in self.named_curves(visible_only=False):
            self.set_series_visible(c, True)

    def set_crosshair(self, on: bool) -> None:
        self.crosshair.set(on)
        self.toolbar.sync()

    def set_tracking(self, on: bool) -> None:
        """Track values: the curve point nearest to the pointer, with its X and Y (turns the crosshair off)."""
        self.tracker.set(on)
        self.toolbar.sync()

    def set_markers(self, on: bool) -> None:
        """A dot on every point of the curves; an owner with ``on_markers`` redraws them its own way."""
        self.markers = on
        plot_menu.apply_markers(self, on)
        if self.on_markers is not None:
            self.on_markers(on)
        self.toolbar.sync()

    def set_axis_unit(self, axis: UnitAxis, unit: str | None) -> None:
        """Show ``axis`` in ``unit`` (None: the source unit) and remember it for this chart."""
        self.units.set(axis, unit)

    def build_menu(self, scene_pos: QPointF | None = None) -> QMenu:
        return plot_menu.build_menu(self, scene_pos if scene_pos is not None else QPointF(-1e9, -1e9))

    def add_menu_extender(self, fn: MenuExtender) -> None:
        self.extenders.append(fn)

    def _scene_clicked(self, ev) -> None:
        if ev.button() == Qt.MouseButton.RightButton and not ev.isAccepted():
            ev.accept()
            self.build_menu(ev.scenePos()).exec(ev.screenPos().toPoint())
        elif ev.button() == Qt.MouseButton.LeftButton and ev.double() and not ev.isAccepted() and self.reset_on_double_click:
            self.reset_zoom()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.key() == Qt.Key.Key_Home:
            self.reset_zoom()
            return
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy_image()
            return
        super().keyPressEvent(e)
