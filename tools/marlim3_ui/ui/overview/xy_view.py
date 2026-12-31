"""Simplified XY view of production and service.

Lines are drawn one polyline per line (vertices only at duct joints), so even
1,000,000 cells cost nothing to draw. Accessory symbols are 30×30 px items
that ignore the view transform; their *drawn* positions are re-laid out in
screen space on every zoom/resize with the 45° rule, and tooltips/hit-tests
follow the drawn symbol while the physical coordinates stay untouched.
"""

from __future__ import annotations

import html
import json
import math

import pyqtgraph as pg
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsObject, QLabel, QToolTip, QVBoxLayout, QWidget

from ..live import Retranslatable, Themed, say
from ...core import ambient, equipment, geometry, output
from ...core import jsonpointer as jp
from ...core.i18n import tr
from ...core.icon_layout import ICON_SIZE, layout
from ...core.thermal import format_sig3
from ...resources import icon_path
from ..charts import series_color
from ..controller import line as line_of
from ..plotting import PlotView, export_plot
from ..theme import tokens
from ..components.icon_label import IconLabel
from ..widgets import Panel

pg.setConfigOptions(antialias=True)

_RENDERERS: dict[str, QSvgRenderer | None] = {}
HIT_PX = 7.0  # a duct shows its tooltip / takes a click this close to its line
KEEP_PX = 28.0  # … and keeps a tooltip shown until the pointer is this far from what it describes
HIDE_MS = 350  # a tooltip goes this long after the pointer left it (crossing a gap does not close it)
ICON_HIT = ICON_SIZE / 2 + 3  # half the square that takes a symbol's clicks: the drawing and its ring
TIP_MS = 3_600_000  # tooltips stay until the pointer moves away (Qt's default hides them after a few seconds)


def _renderer(file_name: str | None) -> QSvgRenderer | None:
    if not file_name:
        return None
    if file_name not in _RENDERERS:
        p = icon_path(file_name)
        r = QSvgRenderer(str(p)) if p else None
        _RENDERERS[file_name] = r if r is not None and r.isValid() else None
    return _RENDERERS[file_name]


def _compact(value, limit: int = 600) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fmt(v, unit: str = "") -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        text = f"{v:.6g}"
    else:
        text = str(v)
    return f"{text} {unit}".strip()


def show_tip(plot, scene_pos: QPointF, text: str) -> None:
    """A tooltip that stays until the pointer leaves what it describes (no expiry after a few seconds)."""
    view = plot.mapFromScene(scene_pos)
    QToolTip.showText(plot.mapToGlobal(view), text, plot, QRect(), TIP_MS)


def _tip(rows: list[tuple[str, str]], extra: str | None = None) -> str:
    body = "".join(
        f"<tr><td style='padding-right:10px;opacity:.7'>{html.escape(k)}</td><td>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    tail = f"<p style='max-width:460px;font-family:monospace'>{html.escape(extra)}</p>" if extra else ""
    return f"<qt><table>{body}</table>{tail}</qt>"


class AccessoryIcon(QGraphicsObject):
    """A fixed-size symbol; position is in view coordinates, size in pixels."""

    def __init__(self, accessory: equipment.Accessory, on_click):
        super().__init__()
        self.accessory = accessory
        self._on_click = on_click
        self.selected = False
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        a = accessory
        title = a.key + (f" ({a.role})" if a.role else "")
        rows = [
            (tr("help.path"), jp.display(a.pointer)),
            (tr("xy.tooltip.position"),
             f"{tr('xy.production') if a.line == geometry.PRODUCTION else tr('xy.service')} · s = {_fmt(a.s, 'm')}"),
        ]
        # shown by the panel as the pointer moves (``XYPanel._on_mouse_moved``), not by Qt's item tooltip,
        # which expires after a few seconds
        self.tip = _tip([("", title)] + rows, f"{tr('xy.tooltip.requested')}: {_compact(a.requested)}")

    def boundingRect(self) -> QRectF:
        h = ICON_SIZE / 2 + 3
        return QRectF(-h, -h, 2 * h, 2 * h)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        h = ICON_SIZE / 2
        p.addRect(QRectF(-h, -h, ICON_SIZE, ICON_SIZE))
        return p

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        t = tokens()
        h = ICON_SIZE / 2
        rect = QRectF(-h, -h, ICON_SIZE, ICON_SIZE)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer = _renderer(self.accessory.icon)
        if renderer is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 235))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
            renderer.render(painter, rect.adjusted(1.5, 1.5, -1.5, -1.5))
        else:
            # Keys without a dedicated symbol use a diamond.
            path = QPainterPath()
            path.moveTo(0, -h + 3)
            path.lineTo(h - 3, 0)
            path.lineTo(0, h - 3)
            path.lineTo(-h + 3, 0)
            path.closeSubpath()
            painter.setPen(QPen(QColor(t.text), 1.4))
            painter.setBrush(QColor(t.raised))
            painter.drawPath(path)
        if self.selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.accent), 2.2))
            painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 6, 6)

    # pyqtgraph click protocol (single and double click both select)
    def mouseClickEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            self._on_click(self.accessory.pointer, ev.double())


class TrendMark(AccessoryIcon):
    """A trend point (``tendP``/``tendS``): a small chart card in the line's colour, production solid,
    service dashed, so it reads apart from the equipment symbols."""

    def paint(self, painter: QPainter, _option, _widget=None) -> None:
        t = tokens()
        production = self.accessory.line == geometry.PRODUCTION
        h = ICON_SIZE / 2 - 3
        rect = QRectF(-h, -h, 2 * h, 2 * h)
        paint_trend_card(painter, rect, QColor(t.production if production else t.service), not production)
        if self.selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.accent), 2.2))
            painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 6, 6)


def paint_trend_card(painter: QPainter, rect: QRectF, color: QColor, dashed: bool, width: float = 2.0) -> None:
    """The trend-point card: a rounded square with a small trend line, in ``color``."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, width)
    if dashed:
        pen.setStyle(Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.setBrush(QColor(255, 255, 255, 240))
    painter.drawRoundedRect(rect, rect.width() * 0.22, rect.width() * 0.22)
    pulse = QPainterPath()  # flat, a peak, a dip, flat
    w = rect.width()
    pts = [(0.12, 0.6), (0.34, 0.6), (0.46, 0.22), (0.6, 0.8), (0.7, 0.5), (0.88, 0.5)]
    pulse.moveTo(rect.left() + pts[0][0] * w, rect.top() + pts[0][1] * w)
    for fx, fy in pts[1:]:
        pulse.lineTo(rect.left() + fx * w, rect.top() + fy * w)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(color, width * 0.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(pulse)


def trend_marks_icon() -> QIcon:
    """The XY toggle's icon: a production card (solid) over a service card (dashed), in the line colours."""
    t = tokens()
    ico = QIcon()
    for size in (16, 20, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        s = size * 0.62
        w = max(1.2, size / 14)
        paint_trend_card(p, QRectF(size - s - w / 2, size - s - w / 2, s, s), QColor(t.service), True, w)
        paint_trend_card(p, QRectF(w / 2, w / 2, s, s), QColor(t.production), False, w)
        p.end()
        ico.addPixmap(pm)
    return ico


@dataclass
class XYOptions:
    """Full XY controls; the Overview uses the defaults."""

    show_production: bool = True
    show_service: bool = True
    projection: str = "xy"  # xy | md | tvd
    xref: float = 0.0
    yref: float = 0.0
    mirror_service: bool = False
    cell_bounds: bool = False
    equal_scale: bool = False
    color: str = "line"  # line | section | temperature | roughness | diameter
    trends: bool = False  # the trend points (tendP, tendS) as marks on their lines


MAX_CELL_MARKS = 20_000


def _gradient(f: float, start: tuple[int, int, int], end: tuple[int, int, int]) -> QColor:
    f = max(0.0, min(1.0, f))
    return QColor(*(round(a + (b - a) * f) for a, b in zip(start, end)))


BLUE_RED = ((60, 110, 230), (220, 50, 47))
RED_GREEN = ((220, 50, 47), (60, 180, 75))


def project(o: XYOptions, line: str, x: float, y: float, s: float) -> tuple[float, float]:
    """Where a point of ``line`` (plan x, y and measured depth s) is drawn under the options' projection."""
    if line == geometry.SERVICE and o.mirror_service and o.projection != "md":
        x = -x
    if o.projection == "md":
        return s, y
    if o.projection == "tvd":
        return x - o.xref, y - o.yref
    return x, y


def project_segment(o: XYOptions, line: geometry.Line, seg: geometry.Segment) -> tuple[float, float, float, float]:
    ax, ay = project(o, line.line, seg.start.x, seg.start.y, seg.s_start)
    bx, by = project(o, line.line, seg.end.x, seg.end.y, seg.s_end)
    return ax, ay, bx, by


def color_stats(lines: list[geometry.Line]) -> dict:
    """What the colour modes scale by: the section ids, roughness and diameter ranges, mean outer temperatures."""
    segs = [s for line in lines for s in line.segments]
    stats: dict = {"sections": [], "temp": {}}
    for sg in segs:
        if sg.section_id is not None and sg.section_id not in stats["sections"]:
            stats["sections"].append(sg.section_id)
    for key, attr in (("roughness", "roughness"), ("diameter", "inner_diameter")):
        vals = [getattr(sg, attr) for sg in segs if getattr(sg, attr) is not None]
        stats[key] = (min(vals), max(vals)) if vals else (None, None)
    for line in lines:
        series = ambient.ambient_series(line, "tempExterna")
        for sg in line.segments:
            vals = [v for x, v in zip(series.s, series.values)
                    if sg.s_start <= x <= sg.s_end and not math.isnan(v)]
            if vals:
                stats["temp"][id(sg)] = sum(vals) / len(vals)
    temps = list(stats["temp"].values())
    stats["temperature"] = (min(temps), max(temps)) if temps else (None, None)
    return stats


def segment_color(mode: str, seg: geometry.Segment, line: geometry.Line, stats: dict) -> QColor:
    """The colour of ``seg`` in colour ``mode`` (line, section, temperature, roughness or diameter)."""
    t = tokens()
    if mode == "section":
        ids = stats["sections"]
        return QColor(series_color(ids.index(seg.section_id))) if seg.section_id in ids else QColor(t.muted)
    if mode in ("roughness", "diameter", "temperature"):
        if mode == "temperature":
            v, ramp = stats["temp"].get(id(seg)), BLUE_RED
        else:
            v, ramp = (seg.roughness if mode == "roughness" else seg.inner_diameter), RED_GREEN
        lo, hi = stats[mode]
        if v is None or lo is None:
            return QColor(t.muted)
        return _gradient(0.5 if hi == lo else (v - lo) / (hi - lo), *ramp)
    return QColor(t.production if line.line == geometry.PRODUCTION else t.service)


def segments(*lines: geometry.Line | None):
    for line in lines:
        if line is not None:
            yield from line.segments


class XYPanel(Retranslatable, Themed, Panel):
    def __init__(self, controller, parent: QWidget | None = None, options: XYOptions | None = None,
                 title: str | None = None):
        super().__init__(title or tr("xy.title"), parent)
        self.controller = controller
        self.options = options or XYOptions()
        self._ends: dict[int, tuple[float, float, float, float]] = {}  # id(segment) -> drawn endpoints
        self.color_note = ""
        self.open_table = None  # Edição: double click opens the Table tab
        self.production: geometry.Line | None = None
        self.service: geometry.Line | None = None
        self.icons: list[AccessoryIcon] = []
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._highlight: pg.PlotDataItem | None = None
        self._origins: dict[str, tuple[float, float, bool]] = {}
        self._needs_autorange = True
        self._stale = True

        self.plot = PlotView(series_menu=False, export_name="xy")
        self.plot.reset_on_double_click = False  # handled here: fit to the geometry
        self.plot.reset_zoom = self.fit
        self.plot.add_menu_extender(self._extend_menu)
        self.plot.toolbar.set_tool_visible("markers", False)  # its lines are drawn in pieces, with symbols of their own
        self.menu_open_table = None  # callable(pointer): Editar na tabela
        self.menu_goto_text = None  # callable(pointer): Ir para o Texto
        self.plot.setLabel("bottom", "X", units="m")
        self.plot.setLabel("left", "Y", units="m")
        self.vb = self.plot.getPlotItem().getViewBox()
        self.legend = self.plot.addLegend(offset=(12, 10))  # top left: the geometry usually leaves it free
        say(self.plot, setAccessibleName="xy.title")
        self.plot.setToolTip("")

        self.message = QLabel(self.plot)
        self.message.setObjectName("muted")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.hide()
        self.issues = IconLabel(parent=self.plot, objectName="muted")
        self.issues.hide()

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.plot)
        self.body_layout.addWidget(content)

        self._relayout_timer = QTimer(self, singleShot=True, interval=0)
        self._relayout_timer.timeout.connect(self.relayout_icons)
        self.vb.sigRangeChanged.connect(lambda *_: self._relayout_timer.start())
        # a resize refits while the view follows the model, else only moves the symbols
        self.vb.sigResized.connect(
            lambda *_: (self._fit_timer if self._auto_fit and self._curves else self._relayout_timer).start())
        # Until the user zooms or pans, the view keeps fitting the geometry and the symbols (resizes too).
        self._auto_fit = True
        self._fit_timer = QTimer(self, singleShot=True, interval=0)
        self._fit_timer.timeout.connect(self.fit)
        self.vb.sigRangeChangedManually.connect(lambda *_: setattr(self, "_auto_fit", False))
        self.plot.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        self.hover = HoverTips(self)

        controller.changed.connect(self.rebuild)
        controller.pathChanged.connect(self._on_path)
        controller.selectionChanged.connect(lambda p, _r: self._mark_selection(p))
        self.apply_theme()

    # ---- theme / i18n

    def apply_theme(self) -> None:
        t = tokens()
        self.plot.setBackground(t.surface)
        for name in ("bottom", "left"):
            ax = self.plot.getAxis(name)
            ax.setPen(pg.mkPen(t.border_strong))
            ax.setTextPen(pg.mkPen(t.muted))
        self.legend.setLabelTextColor(t.muted)
        self.legend.setBrush(pg.mkBrush(QColor(t.raised)))
        self.legend.setPen(pg.mkPen(t.separator))
        self.rebuild()

    def retranslate(self) -> None:
        self.set_title(tr("xy.title"))
        self.rebuild()

    def set_options(self, options: XYOptions, fit: bool = False) -> None:
        old = self.options
        self.options = options
        self._needs_autorange = fit or old.projection != options.projection or old.mirror_service != options.mirror_service
        self.rebuild()

    # ---- projection

    def _axis_labels(self) -> None:
        o = self.options
        if o.projection == "md":
            self.plot.setLabel("bottom", tr("xy.axis.md"), units="m")
            self.plot.setLabel("left", "Y", units="m")
        elif o.projection == "tvd":
            self.plot.setLabel("bottom", tr("xy.axis.offset"), units="m")
            self.plot.setLabel("left", tr("xy.axis.tvd"), units="m")
        else:
            self.plot.setLabel("bottom", "X", units="m")
            self.plot.setLabel("left", "Y", units="m")
        self.vb.setAspectLocked(o.equal_scale)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_overlays()

    def _place_overlays(self) -> None:
        r = self.plot.rect()
        self.message.setGeometry(24, r.height() // 2 - 40, max(100, r.width() - 48), 80)
        self.issues.adjustSize()
        self.issues.move(64, 10)

    # ---- data

    def _on_path(self) -> None:
        self._needs_autorange = True

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        if self._stale:
            self.rebuild()

    def rebuild(self) -> None:
        """Redraw from the document; the view range is kept except for a new document.

        Hidden panels only mark themselves stale and redraw when shown again.
        """
        if not self.isVisible():
            self._stale = True
            return
        self._stale = False
        for item in list(self._curves.values()) + self.icons + ([self._highlight] if self._highlight else []):
            self.plot.removeItem(item)
        self._curves.clear()
        self.icons = []
        self._highlight = None
        self.legend.clear()
        self.message.hide()
        self.issues.hide()
        self.production = self.service = None

        c = self.controller
        if not c.has_document:
            return
        if not c.doc.visual_ok:
            self._show_message(tr("table.invalidDoc"))
            return
        value = c.model  # an English document read with Portuguese keys, as the engine reads it
        prod, serv = line_of(c, geometry.PRODUCTION), line_of(c, geometry.SERVICE)
        p_origin = prod.segments[-1].end if prod.segments else geometry.Point(0, 0)
        s_origin = serv.segments[0].start if serv.segments else geometry.Point(0, 0)
        self._origins = {geometry.PRODUCTION: (p_origin.x, p_origin.y, False),
                         geometry.SERVICE: (s_origin.x, s_origin.y, False)}
        self.production, self.service = geometry.screen_geometry(prod, serv)
        o = self.options
        if not o.show_production:
            self.production = None
        if not o.show_service:
            self.service = None
        accessories = equipment.visible_symbols(equipment.place(value, prod, serv),
                                                o.show_production, o.show_service)
        t = tokens()
        self._axis_labels()
        self._ends = {}
        drawn = [ln for ln in (self.production, self.service) if ln is not None and ln.usable]
        stats = color_stats(drawn) if o.color != "line" else {}
        # Service is dashed and drawn above production: in many models the two
        # lines share their route, and both must stay visible.
        for line in drawn:
            is_prod = line.line == geometry.PRODUCTION
            width, z = (3.4, 5) if is_prod else (2.0, 6)
            style = Qt.PenStyle.SolidLine if is_prod else Qt.PenStyle.DashLine
            name = tr("xy.production") if is_prod else tr("xy.service")
            for seg in line.segments:
                self._ends[id(seg)] = project_segment(self.options, line, seg)
            if o.color == "line":
                xs, ys = [], []
                for seg in line.segments:
                    ax, ay, bx, by = self._ends[id(seg)]
                    if xs and (xs[-1], ys[-1]) != (ax, ay):
                        xs.append(math.nan)
                        ys.append(math.nan)
                    if not xs or math.isnan(xs[-1]):
                        xs.append(ax)
                        ys.append(ay)
                    xs.append(bx)
                    ys.append(by)
                curve = pg.PlotDataItem(xs, ys, pen=pg.mkPen(t.production if is_prod else t.service, width=width,
                                                             style=style), connect="finite", name=name)
                curve.setZValue(z)
                self.plot.addItem(curve)
                self._curves[line.line] = curve
            else:
                for i, seg in enumerate(line.segments):
                    ax, ay, bx, by = self._ends[id(seg)]
                    curve = pg.PlotDataItem([ax, bx], [ay, by], pen=pg.mkPen(
                        segment_color(o.color, seg, line, stats), width=width, style=style),
                        name=name if i == 0 else None)
                    curve.setZValue(z)
                    self.plot.addItem(curve)
                    self._curves[f"{line.line}:{i}"] = curve
            if o.cell_bounds:
                self._add_cell_marks(line)
        diags = prod.diagnostics + serv.diagnostics
        if diags:
            self.issues.set_message("warning", tr("xy.issues", count=len(diags)))
            self.issues.setToolTip("<qt>" + "<br>".join(
                f"<b>{html.escape(jp.display(d.pointer))}</b>: {html.escape(d.message)}" for d in diags[:40]) + "</qt>")
            self.issues.show()
        if not self._curves:
            self._show_message(tr("xy.unavailable"))
        marks = output.trend_marks(value, prod if o.show_production else None,
                                   serv if o.show_service else None) if o.trends else []
        for a in accessories + marks:
            icon = (TrendMark if a.key in output.TRENDS.values() else AccessoryIcon)(a, self._icon_clicked)
            self.plot.addItem(icon, ignoreBounds=True)
            self.icons.append(icon)
        if self._needs_autorange and self._curves:
            self.fit()
            self._needs_autorange = False
        self._mark_selection(c.selection)
        self._place_overlays()
        self.relayout_icons()

    def _add_cell_marks(self, line: geometry.Line) -> None:
        bounds = line.boundaries()
        if len(bounds) > MAX_CELL_MARKS:
            self.color_note = tr("xy.tooManyCells", count=len(bounds))
            return
        xs, ys = [], []
        for s in bounds:
            at = line.position_at(s)
            if at is not None:
                vx, vy = project(self.options, line.line, at[0], at[1], s)
                xs.append(vx)
                ys.append(vy)
        marks = pg.ScatterPlotItem(xs, ys, size=5, symbol="o", pen=pg.mkPen(tokens().muted),
                                   brush=pg.mkBrush(tokens().surface))
        marks.setZValue(7)
        self.plot.addItem(marks)
        self._curves[f"{line.line}:cells"] = marks

    def export_image(self, path: str) -> None:
        """SVG at 1200 × 700 px, PNG at twice that (full XY and result charts only)."""
        export_plot(self.plot.getPlotItem(), path)

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self._place_overlays()
        self.message.show()

    def _screen_xy(self, a: equipment.Accessory) -> tuple[float, float]:
        x, y = equipment.screen_position(a, self._origins)
        return project(self.options, a.line, x, y, a.s)

    def relayout_icons(self) -> None:
        if not self.icons:
            return
        scene_pts = []
        for icon in self.icons:
            x, y = self._screen_xy(icon.accessory)
            sp = self.vb.mapViewToScene(QPointF(x, y))
            scene_pts.append((sp.x(), sp.y()))
        for icon, (px, py) in zip(self.icons, layout(scene_pts)):
            icon.setPos(self.vb.mapSceneToView(QPointF(px, py)))

    # ---- selection sync

    def _icon_clicked(self, pointer: str, double: bool = False) -> None:
        self.controller.select(pointer, reveal=True)  # a single click keeps the XY tab
        if double and self.open_table is not None:
            self.open_table(pointer)

    def _mark_selection(self, pointer: str) -> None:
        to_model = getattr(self.controller, "model_pointer", None)
        pointer = to_model(pointer) if to_model is not None else pointer  # the drawing has Portuguese keys
        for icon in self.icons:
            sel = pointer == icon.accessory.pointer or jp.is_ancestor(icon.accessory.pointer, pointer)
            if sel != icon.selected:
                icon.selected = sel
                icon.update()
        if self._highlight is not None:
            self.plot.removeItem(self._highlight)
            self._highlight = None
        seg = self._segment_for(pointer)
        if seg is not None and id(seg) in self._ends:
            ax, ay, bx, by = self._ends[id(seg)]
            self._highlight = pg.PlotDataItem([ax, bx], [ay, by], pen=pg.mkPen(tokens().accent, width=5))
            self._highlight.setZValue(6)
            self.plot.addItem(self._highlight)

    def _segment_for(self, pointer: str):
        for seg in segments(self.production, self.service):
            if pointer == seg.pointer or jp.is_ancestor(seg.pointer, pointer):
                return seg
        return None

    # ---- duct hover / click

    def _nearest_segment(self, scene_pos: QPointF, limit: float = HIT_PX):
        return nearest_segment(self, scene_pos, limit)

    def _icon_under(self, scene_pos: QPointF) -> AccessoryIcon | None:
        return icon_at(self, scene_pos)

    def _on_mouse_moved(self, scene_pos: QPointF) -> None:
        self.hover.moved(scene_pos)

    def _on_mouse_clicked(self, ev) -> None:
        if ev.isAccepted() or ev.button() != Qt.MouseButton.LeftButton:
            return
        pos = ev.scenePos()
        icon = self._icon_under(pos)
        if icon is not None:  # on the symbol's square, even where pyqtgraph's own item hit test missed it
            icon.mouseClickEvent(ev)
            return
        seg = self._nearest_segment(pos)
        if seg is not None:
            self.controller.select(seg.pointer, reveal=True)
            if ev.double() and self.open_table is not None:
                self.open_table(seg.pointer)
        elif ev.double():
            self.fit()  # double-click on empty space: fit

    def fit(self) -> None:
        """The whole geometry and every symbol in view (a symbol pushed off a line by its neighbours too)."""
        self._auto_fit = True
        self.vb.enableAutoRange()
        self.vb.autoRange(padding=0.08)
        fit_icons(self)

    def pointer_at(self, scene_pos: QPointF) -> str | None:
        """The equipment or duct under the pointer, if any."""
        for item in self.plot.scene().items(scene_pos):
            if isinstance(item, AccessoryIcon):
                return item.accessory.pointer
        seg = self._nearest_segment(scene_pos) if self._curves else None
        return seg.pointer if seg is not None else None

    def _extend_menu(self, menu, scene_pos: QPointF) -> None:
        pointer = self.pointer_at(scene_pos)
        if pointer is not None:
            title = menu.addAction(jp.display(pointer))
            title.setEnabled(False)
            if self.menu_open_table is not None:
                menu.addAction(tr("xy.menu.editTable"), lambda: self.menu_open_table(pointer))
            menu.addAction(tr("xy.menu.reveal"), lambda: self.controller.select(pointer, reveal=True))
            if self.menu_goto_text is not None:
                menu.addAction(tr("xy.menu.gotoText"), lambda: self.menu_goto_text(pointer))
            menu.addSeparator()
        menu.addAction(tr("xy.menu.fit"), self.fit).setEnabled(bool(self._curves))


def icon_at(panel, scene_pos: QPointF):
    """The symbol whose drawn square (in screen pixels, whatever the zoom and display scaling) holds the
    pointer; the nearest one when squares overlap."""
    plot = panel.plot
    p = plot.mapFromScene(scene_pos)
    best, best_d = None, None
    for icon in panel.icons:
        if not icon.isVisible():
            continue
        c = plot.mapFromScene(icon.scenePos())
        dx, dy = abs(p.x() - c.x()), abs(p.y() - c.y())
        if dx <= ICON_HIT and dy <= ICON_HIT and (best_d is None or dx + dy < best_d):
            best, best_d = icon, dx + dy
    return best


def nearest_segment(panel, scene_pos: QPointF, limit: float = HIT_PX):
    """The duct whose drawn line passes within ``limit`` pixels of the pointer, the closest one."""
    if not panel._curves:
        return None
    best, best_d = None, limit
    p = (scene_pos.x(), scene_pos.y())
    for seg in segments(panel.production, panel.service):
        if id(seg) not in panel._ends:
            continue
        ax, ay, bx, by = panel._ends[id(seg)]
        a = panel.vb.mapViewToScene(QPointF(ax, ay))
        b = panel.vb.mapViewToScene(QPointF(bx, by))
        d = _dist_point_segment(p, (a.x(), a.y()), (b.x(), b.y()))
        if d < best_d:
            best, best_d = seg, d
    return best


def segment_tip(seg) -> str:
    rows = [
        ("", seg.label),
        (tr("help.path"), jp.display(seg.pointer)),
        (tr("xy.tooltip.id"), _fmt(seg.id)),
        (tr("xy.tooltip.innerDiameter"), _fmt(seg.inner_diameter, "m")),
        (tr("xy.tooltip.roughness"), _fmt(seg.roughness, "m")),
        (tr("xy.tooltip.tec"), (format_sig3(seg.tec) + " W/(m·K)") if seg.tec is not None else "—"),
        (tr("xy.tooltip.section"), _fmt(seg.section_id)),
        (tr("xy.tooltip.length"), _fmt(seg.length, "m")),
    ]
    return _tip(rows, f"{tr('xy.tooltip.requested')}: {_compact(seg.config, 400)}")


class HoverTips(QObject):
    """The XY's tooltips: a symbol's or a duct's, shown at once, kept while the pointer stays near what it
    describes (``KEEP_PX``) and closed a moment after it leaves; never on a timer while it stays."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.target = None  # the symbol or duct whose tooltip is shown
        self.timer = QTimer(self, singleShot=True, interval=HIDE_MS)
        self.timer.timeout.connect(self.hide)
        panel.plot.viewport().installEventFilter(self)

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 - Qt API
        # Qt's own tooltip request when the pointer rests: the scene finds no item tooltip and asks for an
        # empty one, which closed ours a moment later (Windows: after 2-3 s). These tooltips are ours alone.
        return e.type() == QEvent.Type.ToolTip

    def moved(self, scene_pos: QPointF) -> None:
        panel = self.panel
        icon = icon_at(panel, scene_pos)
        target = icon if icon is not None else nearest_segment(panel, scene_pos)
        if target is not None:
            self.timer.stop()
            self.target = target
            show_tip(panel.plot, scene_pos, icon.tip if icon is not None else segment_tip(target))
            return
        if self.target is not None and self._near(scene_pos):
            self.timer.stop()  # between the line and its tooltip, or past the symbol's edge: it stays
            return
        if self.target is not None and not self.timer.isActive():
            self.timer.start()
        elif self.target is None:
            QToolTip.hideText()

    def _near(self, scene_pos: QPointF) -> bool:
        panel, target = self.panel, self.target
        if isinstance(target, AccessoryIcon):
            p, c = panel.plot.mapFromScene(scene_pos), panel.plot.mapFromScene(target.scenePos())
            return max(abs(p.x() - c.x()), abs(p.y() - c.y())) <= ICON_HIT + KEEP_PX
        return nearest_segment(panel, scene_pos, KEEP_PX) is target

    def hide(self) -> None:
        self.target = None
        QToolTip.hideText()


def _dist_point_segment(p, a, b) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def fit_icons(panel: XYPanel) -> None:
    """Widen the range until no symbol sticks out of the plot. Symbols keep their size in pixels, so
    widening moves them relative to the lines: a few rounds settle it."""
    half = ICON_SIZE / 2 + 4  # the symbol, its selection ring and a margin
    for _ in range(6):
        panel.relayout_icons()
        area = panel.vb.sceneBoundingRect()
        if not panel.icons or area.width() <= 2 * half or area.height() <= 2 * half:
            return
        xs: list[float] = [i.scenePos().x() for i in panel.icons]
        ys: list[float] = [i.scenePos().y() for i in panel.icons]
        left = max(0.0, area.left() - (min(xs) - half))
        right = max(0.0, max(xs) + half - area.right())
        top = max(0.0, area.top() - (min(ys) - half))
        bottom = max(0.0, max(ys) + half - area.bottom())
        if left + right + top + bottom < 0.5:
            return
        (x0, x1), (y0, y1) = panel.vb.viewRange()
        sx = (x1 - x0) / max(1.0, area.width() - left - right)  # view units per pixel once widened
        sy = (y1 - y0) / max(1.0, area.height() - top - bottom)
        if panel.vb.state["yInverted"]:
            top, bottom = bottom, top
        panel.vb.setRange(xRange=(x0 - left * sx, x1 + right * sx), yRange=(y0 - bottom * sy, y1 + top * sy),
                          padding=0)
