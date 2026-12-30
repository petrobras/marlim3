"""The timeline strip at the top of a model tab: every change over simulated time, on one line.

All the changes of the model (``core.timeline``) sit on a single line as wide as the tab: each
one is the XY symbol of its object at the instant the change begins, over a bar for the ramp the
engine follows to the next row of the schedule. Symbols closer than their size merge into one
with a count. Hovering a symbol shows at once (no tooltip delay) the whole schedule of each
object in it, the rows of the hovered change marked; a click selects the object. The wheel
zooms the time axis around the pointer, Shift+wheel or a drag pans it, a double click fits.

While the case runs, the time the engine has reached (read from its standard output) fills
the line up to a mark, and the time and percentage show at the right; after the run the mark
stays where it stopped, with the outcome (read from the run's ``stdout.log`` when its output is
no longer in memory).
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QSizePolicy, QToolTip, QWidget

from ..live import Retranslatable, Themed, UnitAware
from ...core import results as results_mod
from ...core import timeline as tl
from ...core import translation, units
from ...core.i18n import tr
from ...core.schema import detect_language
from .. import icons
from ..components.icon_label import IconLabel
from ..overview.xy_view import TIP_MS, _renderer  # the XY's symbol cache: the same drawings
from ..theme import tokens
from ..services import services
from ..widgets import LazyRefresh, PaneSplitter, Panel, alive, connect_while, icon_button

HEIGHT = 36  # the whole strip: tick labels above, the line and its symbols below
TICKS_H = 12
LINE_Y = 24
ICON = 18
PAD = 12
MAX_TIP_ROWS = 24
MAX_TIP_OBJECTS = 4
THROTTLE_MS = 250
STDOUT_LOG = "stdout.log"  # written by the job service in the output folder


def _num(v) -> str:
    if isinstance(v, bool) or v is None:
        return "—" if v is None else str(v).lower()
    if isinstance(v, float):
        return f"{v:.6g}"
    return html.escape(str(v))


def _seconds(t: float) -> str:
    clock = tl.format_clock(t)
    return f"{t:g} s" + (f" ({clock})" if clock and t >= 60 else "")


def nice_step(span: float, target: int) -> float:
    """A round tick step (1, 2 or 5 × 10ⁿ) giving about ``target`` ticks over ``span``."""
    if span <= 0 or target < 1:
        return 1.0
    raw = span / target
    base = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * base:
            return m * base
    return 10 * base


@dataclass
class Marker:
    """One drawn symbol: a change, or several close together (of one object or of several)."""

    x: float
    items: list[tuple[int, tl.Change]]  # (track index, change)

    def tracks(self) -> list[int]:
        """The objects in the symbol, each once, in order."""
        return list(dict.fromkeys(i for i, _c in self.items))


@dataclass
class RunMark:
    time: float | None  # simulated time reached; None while nothing was printed yet
    state: str  # a job state


def track_html(track: tl.Track, hovered: list[tl.Change] | None = None) -> str:
    """The object's schedule as rich text; the rows of ``hovered`` marked and the changed cells bold."""
    t = tokens()
    title = f"<b>{html.escape(track.label)}</b>"
    if track.event:
        rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{_num(v)}</td></tr>" for k, v in track.details)
        return (f"{title}<br>{html.escape(tr('timeline.tip.event', time=_seconds(track.times[0])))}"
                f"{'<table cellspacing=0 cellpadding=2>' + rows + '</table>' if rows else ''}")
    marked = {i for c in hovered or () for i in (c.index - 1, c.index) if i >= 0}  # from and to
    lines = []
    for c in hovered or ():
        what = ", ".join(f"{html.escape(f)}: {_num(a)} → {_num(b)}" for f, a, b in c.fields)
        when = (tr("timeline.tip.ramp", start=_seconds(c.start), end=_seconds(c.end)) if c.ramp
                else tr("timeline.tip.step", time=_seconds(c.end)))
        lines.append(f"{html.escape(when)}: {what}")
    changed = {(c.index, f) for c in track.changes for f, _a, _b in c.fields}
    n = len(track.times)
    keep = set(range(n))
    if n > MAX_TIP_ROWS:  # the rows around the hovered changes, then the first ones
        keep = {j for i in marked for j in (i - 1, i, i + 1) if 0 <= j < n}
        for j in range(n):
            if len(keep) >= MAX_TIP_ROWS:
                break
            keep.add(j)
    head = "".join(f"<th align=right>{html.escape(c)}</th>" for c in (tr("timeline.tip.time"),) + track.columns)
    gap = f"<tr><td colspan={len(track.columns) + 1}>…</td></tr>"
    body = []
    previous = -1
    for i in sorted(keep):
        if i != previous + 1:
            body.append(gap)
        previous = i
        style = f" style='background:{t.selection}'" if i in marked else ""
        cells = [f"<td align=right>{track.times[i]:g}</td>"]
        for j, col in enumerate(track.columns):
            v = _num(track.rows[i][j])
            cells.append(f"<td align=right>{f'<b>{v}</b>' if (i, col) in changed else v}</td>")
        body.append(f"<tr{style}>{''.join(cells)}</tr>")
    if previous != n - 1:
        body.append(gap)
    summary = tr("timeline.tip.count", count=len(track.changes))
    return (f"{title} · {html.escape(summary)}{'<br>' + '<br>'.join(lines) if lines else ''}"
            f"<table cellspacing=0 cellpadding=2><tr>{head}</tr>{''.join(body)}</table>")


def track_tooltip(track: tl.Track, hovered: list[tl.Change] | None = None) -> str:
    return f"<qt>{track_html(track, hovered)}</qt>"


class TimelineCanvas(QWidget):
    """The line, its time ticks, the symbols and the run mark; zoom and pan on the time axis."""

    activated = Signal(str)  # pointer of the object whose symbol was clicked

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(HEIGHT)
        self.timeline = tl.Timeline(None)
        self.run: RunMark | None = None
        self.cursor_time: float | None = None  # an instant marked on the line (the Perfis instant)
        self.time_unit: Callable[[], str] = lambda: "s"  # of the ticks; in Resultados, that of the instants
        self.message = ""  # shown on the line when there is nothing to draw
        self.summary = ""  # tooltip of the line away from the symbols
        self.view = (0.0, 1.0)  # visible time window
        self.markers: list[Marker] = []
        self.hover: int | None = None  # index of the marker under the pointer
        self._drag: tuple[float, tuple[float, float]] | None = None
        self._moved = False
        self.setAccessibleName(tr("timeline.title"))

    # ---- data

    def set_timeline(self, timeline: tl.Timeline) -> None:
        refit = self.timeline.span != timeline.span or not self.timeline.tracks
        self.timeline = timeline
        if refit:
            self.fit()
        self._layout()

    def set_run(self, run: RunMark | None) -> None:
        if run != self.run:
            self.run = run
            self.update()

    def set_cursor(self, time: float | None) -> None:
        if time != self.cursor_time:
            self.cursor_time = time
            self.update()

    def full_span(self) -> float:
        span = self.timeline.span
        if self.run is not None and self.run.time is not None:
            span = max(span, self.run.time)
        return span if span > 0 else 1.0

    def fit(self) -> None:
        span = self.full_span()
        margin = span * 0.015
        self.view = (-margin, span + margin)
        self._layout()

    def zoom(self, factor: float, at_x: float | None = None) -> None:
        a, b = self.view
        pivot = self.t_at(at_x) if at_x is not None else (a + b) / 2
        width = min(max((b - a) * factor, 1e-3), self.full_span() * 1.5)
        ratio = (pivot - a) / (b - a) if b > a else 0.5
        self.view = (pivot - ratio * width, pivot + (1 - ratio) * width)
        self._layout()

    def pan(self, dt: float) -> None:
        a, b = self.view
        self.view = (a + dt, b + dt)
        self._layout()

    # ---- geometry

    def line_rect(self) -> QRectF:
        return QRectF(PAD, 0, max(1.0, self.width() - 2 * PAD), HEIGHT)

    def x_at(self, t: float) -> float:
        r = self.line_rect()
        a, b = self.view
        return r.left() + (t - a) / (b - a) * r.width() if b > a else r.left()

    def t_at(self, x: float) -> float:
        r = self.line_rect()
        a, b = self.view
        return a + (x - r.left()) / r.width() * (b - a)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(600, HEIGHT)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(120, HEIGHT)

    def _layout(self) -> None:
        """Symbols in screen space: changes closer than a symbol merge into one, whatever their object."""
        self.markers = []
        left, right = -ICON, self.width() + ICON
        items = sorted(((c.start, i, c) for i, track in enumerate(self.timeline.tracks) for c in track.changes),
                       key=lambda e: (e[0], e[1]))
        current: Marker | None = None
        for start, i, change in items:
            x = self.x_at(start)
            if x < left or x > right:
                current = None
                continue
            if current is not None and x - current.x < ICON + 2:
                current.items.append((i, change))
                continue
            current = Marker(x, [(i, change)])
            self.markers.append(current)
        if self.hover is not None and self.hover >= len(self.markers):
            self.hover = None
        self.update()

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self._layout()

    def hit(self, pos: QPointF) -> int | None:
        if abs(pos.y() - LINE_Y) > ICON / 2 + 2:
            return None
        for i, m in enumerate(self.markers):
            if abs(pos.x() - m.x) <= ICON / 2 + 1:
                return i
        return None

    def tooltip_at(self, pos: QPointF) -> str:
        """The schedules of the objects in the symbol under ``pos``; elsewhere the summary."""
        i = self.hit(pos)
        if i is None:
            return self.summary
        m = self.markers[i]
        objects = m.tracks()
        parts = [track_html(self.timeline.tracks[k], [c for j, c in m.items if j == k])
                 for k in objects[:MAX_TIP_OBJECTS]]
        if len(objects) > MAX_TIP_OBJECTS:
            parts.append(html.escape(tr("timeline.tip.more", count=len(objects) - MAX_TIP_OBJECTS)))
        if len(objects) > 1:  # overlapping symbols: any of them can still be chosen
            parts.append(f"<i>{html.escape(tr('timeline.tip.choose', count=len(objects)))}</i>")
        return "<qt>" + "<hr>".join(parts) + "</qt>"

    # ---- painting

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = QFont(self.font())
        small.setPointSizeF(max(6.5, small.pointSizeF() * 0.8))
        p.setFont(small)
        if not self.timeline.tracks and self.run is None:
            p.setPen(QColor(t.muted))
            p.drawText(self.line_rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.message)
            p.end()
            return
        draw_axis(self, p)
        draw_run(self, p)
        for track in self.timeline.tracks:  # the ramps on the line
            for c in track.changes:
                if c.ramp:
                    x0, x1 = self.x_at(c.start), self.x_at(c.end)
                    p.fillRect(QRectF(x0, LINE_Y - 2.5, max(1.0, x1 - x0), 5), QColor(t.accent))
        for i, m in enumerate(self.markers):
            draw_marker(self, p, m, self.hover == i)
        if self.cursor_time is not None:  # the Perfis instant, dashed over everything
            x = self.x_at(self.cursor_time)
            p.setPen(QPen(QColor(tokens().text), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, 0), QPointF(x, HEIGHT))
        p.end()

    # ---- interaction

    def mouseMoveEvent(self, e) -> None:  # noqa: N802 - Qt API
        pos = e.position()
        if self._drag is not None:
            x0, (a, b) = self._drag
            if abs(pos.x() - x0) > 3:
                self._moved = True
            dt = (pos.x() - x0) / self.line_rect().width() * (b - a)
            self.view = (a - dt, b - dt)
            self._layout()
            return
        h = self.hit(pos)
        if h != self.hover:
            self.hover = h
            self.update()
        text = self.tooltip_at(pos)
        if text:  # at once, not after the usual tooltip delay
            QToolTip.showText(e.globalPosition().toPoint(), text, self, QRect(), TIP_MS)  # until the pointer moves
        else:
            QToolTip.hideText()
        self.setCursor(Qt.CursorShape.PointingHandCursor if h is not None else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, e) -> None:  # noqa: N802 - Qt API
        if self.rect().contains(self.mapFromGlobal(QCursor.pos())):  # the tooltip opened under the pointer
            return super().leaveEvent(e)
        self.hover = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = (e.position().x(), self.view)
            self._moved = False
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802 - Qt API
        drag, self._drag = self._drag, None
        if e.button() == Qt.MouseButton.LeftButton and drag is not None and not self._moved:
            h = self.hit(e.position())
            if h is not None:
                m = self.markers[h]
                if len(m.tracks()) > 1:  # symbols on top of each other: a list to pick any of them
                    QToolTip.hideText()
                    marker_menu(self, m).popup(self.mapToGlobal(QPoint(int(m.x - ICON / 2), HEIGHT)))
                else:
                    self.activated.emit(self.timeline.tracks[m.items[0][0]].pointer)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802 - Qt API
        if self.hit(e.position()) is None:
            self.fit()
        super().mouseDoubleClickEvent(e)

    def wheelEvent(self, e) -> None:  # noqa: N802 - Qt API
        steps = e.angleDelta().y() / 120 or e.angleDelta().x() / 120
        if not steps:
            return super().wheelEvent(e)
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            a, b = self.view
            self.pan(-steps * (b - a) * 0.1)
        else:
            self.zoom(0.8 ** steps, e.position().x())
        e.accept()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        a, b = self.view
        key = e.key()
        if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(0.8)
        elif key == Qt.Key.Key_Minus:
            self.zoom(1.25)
        elif key == Qt.Key.Key_0:
            self.fit()
        elif key == Qt.Key.Key_Left:
            self.pan(-(b - a) * 0.1)
        elif key == Qt.Key.Key_Right:
            self.pan((b - a) * 0.1)
        else:
            super().keyPressEvent(e)


def draw_axis(canvas: TimelineCanvas, p: QPainter) -> None:
    """The line, its tick times above it, and the final time as a dashed tick."""
    t = tokens()
    a, b = canvas.view
    rect = canvas.line_rect()
    unit = canvas.time_unit()
    one = units.transform(unit, "s")[0]
    step = nice_step((b - a) / one, max(2, int(rect.width() // 110))) * one
    first = math.ceil(a / step) * step
    p.setPen(QPen(QColor(t.border_strong), 1))
    x0, x1 = max(rect.left(), canvas.x_at(0.0)), min(rect.right(), canvas.x_at(canvas.full_span()))
    p.drawLine(QPointF(x0, LINE_Y), QPointF(max(x0, x1), LINE_Y))
    n = 0
    tick = first
    while tick <= b and n < 200:
        x = canvas.x_at(tick)
        p.setPen(QPen(QColor(t.grid), 1))
        p.drawLine(QPointF(x, TICKS_H), QPointF(x, LINE_Y + 4))
        p.setPen(QColor(t.muted))
        text = f"{tick / one:g}" + ("" if unit == "s" else f" {unit}")
        p.drawText(QRectF(x - 50, 0, 100, TICKS_H), Qt.AlignmentFlag.AlignCenter, text)
        n += 1
        tick = first + n * step
    final = canvas.timeline.final_time
    if final is not None:
        p.setPen(QPen(QColor(t.muted), 1, Qt.PenStyle.DashLine))
        x = canvas.x_at(final)
        p.drawLine(QPointF(x, TICKS_H), QPointF(x, HEIGHT))


def draw_run(canvas: TimelineCanvas, p: QPainter) -> None:
    """The line filled up to the time the run reached, a mark and a flag there."""
    run = canvas.run
    if run is None:
        return
    t = tokens()
    color = QColor(t.error if run.state == "failed" else t.success if run.state == "completed" else t.accent)
    reached = run.time if run.time is not None else 0.0
    x0, x = canvas.x_at(0.0), canvas.x_at(reached)
    fill = QColor(color)
    fill.setAlpha(40)
    p.fillRect(QRectF(x0, LINE_Y - ICON / 2, max(0.0, x - x0), ICON), fill)
    p.setPen(QPen(color, 2))
    p.drawLine(QPointF(x, TICKS_H - 2), QPointF(x, HEIGHT))
    path = QPainterPath()
    path.moveTo(x - 4, TICKS_H - 6)
    path.lineTo(x + 4, TICKS_H - 6)
    path.lineTo(x, TICKS_H - 1)
    path.closeSubpath()
    p.fillPath(path, color)


def draw_symbol(p: QPainter, track: tl.Track, box: QRectF) -> None:
    """The object's XY symbol; the time step gets the Árvore's clock, anything else a ring."""
    renderer = _renderer(track.icon)
    if renderer is not None:
        renderer.render(p, box)
        return
    ico = icons.icon("tempo") if track.key == tl.TIME_KEY else None
    if ico is not None and not ico.isNull():
        ico.paint(p, box.toRect())
        return
    t = tokens()
    p.setPen(QPen(QColor(t.accent), 2))
    p.setBrush(QColor(t.surface))
    p.drawEllipse(box.adjusted(3, 3, -3, -3))


def marker_menu(canvas: TimelineCanvas, m: Marker) -> QMenu:
    """Every object of a symbol that stands for several (they would overlap): its symbol, name and when it
    changes there; choosing one selects it, as a click on a lone symbol does."""
    menu = QMenu(canvas)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    for k in m.tracks():
        track = canvas.timeline.tracks[k]
        changes = [c for j, c in m.items if j == k]
        first = changes[0]
        when = (tr("timeline.tip.ramp", start=_seconds(first.start), end=_seconds(first.end)) if first.ramp
                else tr("timeline.tip.step", time=_seconds(first.end)))
        if track.event:
            when = tr("timeline.tip.event", time=_seconds(track.times[0]))
        more = f" (+{len(changes) - 1})" if len(changes) > 1 else ""
        pix = QPixmap(icons.icon_size(16) * 2)
        pix.setDevicePixelRatio(2)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_symbol(painter, track, QRectF(0, 0, 16, 16))
        painter.end()
        action = menu.addAction(QIcon(pix), f"{track.label} · {when}{more}")
        action.setData(track.pointer)
        action.triggered.connect(lambda _checked=False, ptr=track.pointer: canvas.activated.emit(ptr))
    return menu


def draw_marker(canvas: TimelineCanvas, p: QPainter, m: Marker, hovered: bool) -> None:
    """A symbol on the line, framed. Several objects in one place: a stack of cards and their count (a click
    lists them); one object changing several times there: the count of its changes."""
    t = tokens()
    box = QRectF(m.x - ICON / 2, LINE_Y - ICON / 2, ICON, ICON)
    objects = m.tracks()
    if len(objects) > 1:  # the cards behind: more than one symbol here
        p.setPen(QPen(QColor(t.border_strong), 1))
        p.setBrush(QColor(t.surface))
        p.drawRoundedRect(box.adjusted(2, -4, 4, -2), 4, 4)
    p.setPen(QPen(QColor(t.accent if hovered else t.border_strong), 2 if hovered else 1))
    p.setBrush(QColor(t.raised))
    p.drawRoundedRect(box.adjusted(-1, -1, 1, 1), 4, 4)
    draw_symbol(p, canvas.timeline.tracks[m.items[0][0]], box.adjusted(2, 2, -2, -2))
    count = len(objects) if len(objects) > 1 else len(m.items)
    if count > 1:
        badge = QRectF(box.right() - 6, box.top() - 3, 13, 11)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent))
        p.drawRoundedRect(badge, 5, 5)
        p.setPen(QColor(t.accent_text))
        f = QFont(p.font())
        f.setPointSizeF(max(6.0, f.pointSizeF() * 0.85))
        p.setFont(f)
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(count))


def _in_portuguese(value: Any) -> Any:
    """A model's value as the engine reads it: English keys translated, any other value as it is."""
    return translation.to_pt(value) if isinstance(value, dict) and detect_language(value) == "en" else value


class StaticModel(QObject):
    """A model read from its file, for a timeline that only shows it (Resultados › Pastas e casos):
    what ``TimelineBar`` asks of a document controller, and nothing to edit."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.path: Path | None = None
        self.value = None
        self.visual_ok = True

    @property
    def has_document(self) -> bool:
        return self.value is not None

    @property
    def model(self) -> Any:
        """The value with Portuguese keys (an English model translated, as the engine reads it)."""
        return _in_portuguese(self.value)

    @property
    def doc(self) -> StaticModel:
        return self

    def load(self, path: Path | None) -> None:
        """The model at ``path`` (``None``: none); unreadable files show as no model."""
        if path == self.path:
            return
        self.path = path
        try:
            self.value = json.loads(path.read_text(encoding="utf-8")) if path is not None else None
        except (OSError, ValueError):
            self.value = None
        self.changed.emit()

    def select(self, pointer: str, reveal: bool = True) -> None:
        """Nothing to select: the model is not open here."""


class TimelineBar(Retranslatable, UnitAware, Themed, LazyRefresh, QFrame):
    """The strip at the top of a model tab: the line, the run of the case at its right, fit."""

    def __init__(self, controller, runs=None, parent: QWidget | None = None):
        """``controller``: the model (a ``DocumentController``, the window's active document, or a
        ``StaticModel``). ``runs``: whose run to follow: a ``RunController``, or a callable giving the
        object with ``current_job()`` to ask now (the current tab's, a result folder's job)."""
        super().__init__(parent, objectName="timelineBar")
        self.controller = controller
        self.runs = runs
        self._runs_of = runs if callable(runs) and not hasattr(runs, "current_job") else (lambda: runs)
        self.canvas = TimelineCanvas()
        self.canvas.activated.connect(lambda ptr: self.controller.select(ptr, reveal=True))
        self.progress = IconLabel(objectName="muted")
        self.fit_btn = icon_button("fit", tr("timeline.fit"), size=14)
        self.fit_btn.clicked.connect(self.canvas.fit)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.progress)
        lay.addWidget(self.fit_btn)
        self.setFixedHeight(HEIGHT)
        self._job_id: str | None = None
        self._run_timer = QTimer(self, singleShot=True, interval=THROTTLE_MS)
        self._run_timer.timeout.connect(self.update_run)
        controller.changed.connect(self.request_refresh)
        if hasattr(controller, "activeChanged"):  # the window's active document: another tab
            controller.activeChanged.connect(self.request_refresh)
        self._run_final: dict[str, float | None] = {}  # job id -> its model's tempoFinal on disk
        svc = services()
        connect_while(self, svc.jobsChanged, lambda _job: self.update_run())
        svc.jobOutput.connect(self._output)
        if hasattr(runs, "statusChanged"):
            runs.statusChanged.connect(self.update_run)

    def retranslate(self) -> None:
        self.fit_btn.setToolTip(tr("timeline.fit"))
        self.fit_btn.setAccessibleName(tr("timeline.fit"))
        self.canvas.setAccessibleName(tr("timeline.title"))
        self.request_refresh()

    def apply_units(self) -> None:
        self.canvas.update()  # its ticks

    def apply_theme(self) -> None:
        self.canvas.update()

    def refresh(self) -> None:
        c = self.controller
        value = c.model if c.has_document and c.doc.visual_ok else None  # English documents translated
        canvas = self.canvas
        canvas.message = tr("timeline.empty")
        canvas.set_timeline(tl.build(value))
        timeline = canvas.timeline
        final = timeline.final_time
        canvas.summary = "" if not timeline.tracks else tr(
            "timeline.summary", changes=timeline.change_count, objects=len(timeline.tracks),
            final=_seconds(final) if final is not None else "—")
        canvas.setAccessibleDescription(canvas.summary or canvas.message)
        self.fit_btn.setVisible(bool(timeline.tracks))
        self.update_run()

    # ---- run of the current case

    def _output(self, job_id: str, channel: str, _text: str) -> None:
        if channel == "stdout" and job_id == self._job_id and not self._run_timer.isActive():
            self._run_timer.start()

    def update_run(self) -> None:
        if not alive(self):
            return
        runs = self._runs_of()
        job = runs.current_job() if runs is not None else None
        if job is None:
            self._job_id = None
            self._show_run(None)
            return
        self._job_id = job.id
        tail = services().jobs.tail(job.id, "stdout")
        # not in memory (a run of an earlier session): the end of its stdout.log
        if job.id not in self._run_final:  # the tempoFinal that runs, not the one being edited
            self._run_final = {job.id: _final_time_of(Path(job.input), self.canvas.timeline.final_time)}
        final = self._run_final[job.id]
        reached = (tl.last_time(tail, final) if tail
                   else tl.last_time_in_file(Path(job.output) / STDOUT_LOG, final))
        # a completed run: how long it took, as the engine wrote it (LogEvento.dat, DURACAO)
        duration = results_mod.event_duration(job.output) if job.state == "completed" else None
        if not results_mod.is_active(job.state) and reached is None and duration is None:
            self._show_run(None)
            return
        self._show_run(RunMark(reached, job.state), duration, final)

    def _show_run(self, run: RunMark | None, duration: float | None = None, final: float | None = None) -> None:
        self.canvas.set_run(run)
        if run is None:
            self.progress.setText("")
            self.progress.setToolTip("")
            self.progress.hide()
            return
        share = tl.fraction(run.time, final if final is not None else self.canvas.timeline.final_time)
        at = _seconds(run.time) if run.time is not None else "—"
        percent = f" · {share * 100:.0f}%" if share is not None else ""
        kind = {"failed": "error", "completed": "success", "cancelled": "warning"}.get(run.state, "info")
        if run.time is None and run.state not in results_mod.TERMINAL:
            text = tr("timeline.run.waiting")
        else:
            state = run.state if run.state in results_mod.TERMINAL else "active"
            key = "timeline.run." + state
            if duration is not None:  # how long it took (LogEvento.dat), not the simulated time reached
                key, at, percent = "timeline.run.completedIn", _seconds(duration), ""
            text = tr(key, time=at) + percent
        self.progress.set_message(kind, text)
        self.progress.setToolTip(text)
        self.progress.show()


class TimelinePanel(Retranslatable, Panel):
    """The timeline as a pane: one low row (title, line, run, fit) that hides and comes back like
    the other panes (its chevron, the ▥ menu, a small button once hidden)."""

    def __init__(self, bar: TimelineBar, parent: QWidget | None = None):
        super().__init__(tr("timeline.title"), parent)
        self.setObjectName("panel")
        self.bar = bar
        self.body_layout.addWidget(bar)
        self.make_inline()
        self.setFixedHeight(HEIGHT)  # the strip itself: the row has no margin above or below

    def retranslate(self) -> None:
        self.set_title(tr("timeline.title"))
        sp = self.parentWidget()
        if isinstance(sp, PaneSplitter):
            sp.refresh_labels()


def with_timeline(bar: TimelineBar, rest: QWidget, parent: QWidget | None = None) -> PaneSplitter:
    """A vertical splitter: the timeline pane (key ``"timeline"``) over ``rest``, which takes the height."""
    sp = PaneSplitter(Qt.Orientation.Vertical, parent)
    sp.add_pane("timeline", TimelinePanel(bar), 0, scroll=False)
    sp.addWidget(rest)
    sp.setStretchFactor(1, 1)
    sp.setHandleWidth(4)
    return sp


def _final_time_of(model: Path, fallback: float | None) -> float | None:
    """``tempoFinal`` of the model file a run reads (``fallback`` when it cannot be read)."""
    try:
        doc = _in_portuguese(json.loads(model.read_text(encoding="utf-8-sig")))
        times = doc.get(tl.TIME_KEY) if isinstance(doc, dict) else None
        final = times.get(tl.FINAL_TIME) if isinstance(times, dict) else None
    except (OSError, ValueError):
        return fallback
    return float(final) if isinstance(final, (int, float)) and not isinstance(final, bool) else fallback
