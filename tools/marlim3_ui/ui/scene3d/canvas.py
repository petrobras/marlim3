"""The picture of the 3D view: the scene as its drawer paints it, with the labels over it and the flow moving.

The flow moves only while the picture is on the screen, and never takes more than about half of a processor: the
next frame waits a little longer than the last one took, and a slow computer draws the moving picture coarser. What
stands still is always drawn in full.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from time import perf_counter

import numpy as np
from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ...app.services import services
from ...core import fittings as ft
from ...core import flow_scene as fs
from ..design.charts import EXPORT_SCALE
from ..design.flow import flow_colors, scene_colors
from ..live import Themed
from ..pattern_legend import LegendSheet
from ..theme import tokens
from . import labels as lb
from .camera import Camera, focus, overview
from .drawer import MISSING, Drawer, Unavailable, open_drawer, worked
from .scenery import Scenery, Shown
from .sketch import Sketch
from .steering import Steered

log = logging.getLogger(__name__)

PERIOD = 1 / 30  # seconds from one frame of the movement to the next, at best
WRAP = 1024.0  # slug units after which the drawing of the flow starts over
CLOSE_UP = 24.0  # radii of the pipe from the bottom to the top of the picture of a place
LARGEST = 8e6  # pixels of an exported picture: the graphics card needs some 64 bytes for each


@dataclass(frozen=True)
class Scene:
    drawing: fs.Drawing
    stage: fs.Stage
    scenery: Scenery

    def close_up(self, sample: int, span: float, elevation: float) -> Camera:
        """The camera at a sample of the line, ``span`` radii tall."""
        d = self.drawing
        at = (float(d.x[sample]), float(d.y[sample]), float(d.z[sample]))
        return focus(at, span * float(d.radius[sample]), elevation)

    def followed(self, camera: Camera, other: Scene) -> Camera:
        """``camera``, moved with the place of the line it looks at when the line is drawn as in ``other``."""
        d = self.drawing
        nearest = int(np.argmin(np.hypot(d.x - camera.target[0], d.y - camera.target[1])))
        before, after = d.at(float(d.s[nearest])), other.drawing.at(float(d.s[nearest]))
        x, y, z = (t + b - a for t, a, b in zip(camera.target, before, after))
        return replace(camera, target=(x, y, z))


class Detail:
    """How finely a moving picture is drawn, as a part of the pixels across: coarser when the frames take too long,
    finer again once there has been time for it for a while (longer each time it had to go back)."""

    LEVELS = (1.0, 0.75, 0.5)
    SLOW, QUICK = 0.045, 0.030  # seconds

    def __init__(self) -> None:
        self.level = 0
        self.slow = self.quick = 0  # frames in a row
        self.wait = 30  # quick frames before it is drawn finer

    @property
    def scale(self) -> float:
        return self.LEVELS[self.level]

    def took(self, seconds: float) -> None:
        self.slow = self.slow + 1 if seconds > self.SLOW else 0
        finer = self.LEVELS[self.level - 1] / self.scale if self.level else math.inf
        self.quick = self.quick + 1 if seconds * finer**2 < self.QUICK else 0
        if self.slow >= 3 and self.level < len(self.LEVELS) - 1:  # one slow frame says nothing
            self.level += 1
            self.wait, self.slow = min(2 * self.wait, 2000), 0
        elif self.quick >= self.wait:
            self.level -= 1
            self.quick = 0


class _Kept:
    """The drawer, released with the widget or with the program, whichever ends first."""

    def __init__(self) -> None:
        self.drawer: Drawer | None = None

    def drop(self, *_args: object) -> None:
        drawer, self.drawer = self.drawer, None
        if drawer is not None:
            drawer.release()


def pick(camera: Camera, drawing: fs.Drawing, x: float, y: float, width: int, height: int) -> int | None:
    """The sample of ``drawing`` whose pipe is under the pixel ``x``, ``y`` of a picture seen from ``camera``."""
    at = camera.project(np.column_stack((drawing.x, drawing.y, drawing.z)), width, height)
    depth = np.maximum(at[:, 2], 1e-6)
    reach = np.maximum(drawing.radius / (camera.pixel(height) * depth) * 1.15, 5.0)
    away = np.hypot(at[:, 0] - x, at[:, 1] - y) / reach
    away[at[:, 2] <= 0] = np.inf
    i = int(np.argmin(away))
    return i if away[i] <= 1.0 else None


class SceneCanvas(Themed, Steered):
    drawerChosen = Signal()  # ``why_simple`` says which

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.kept = _Kept()  # the drawer is opened for the first picture
        self.why_simple = ""  # ``drawer``: why OpenGL is not used
        self.scene: Scene | None = None
        self.stations: fs.Stations | None = None
        self.labels: tuple[lb.Label, ...] = ()
        self.caption = ""
        self.describe: Callable[[float], list[str]] = lambda _s: []  # the readout at a measured length
        self.footer = LegendSheet()  # under the exported picture
        self.shown = Shown()
        self.with_labels = self.moving = True
        self.pace = 0.0  # slug units a second
        self.shift = 0.0
        self.work = ft.Work()  # what the equipment and the gas in the annulus do
        self.gas_pace = self.gas_shift = 0.0  # of the marks of that gas, as the two above
        self.picture = QImage()
        self.stale = True  # the picture is not what is to be seen
        self.detail = Detail()
        self.spent = 0.0  # seconds the last picture took
        self.clock = 0.0  # when the flow last moved
        self.step = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self.step.timeout.connect(self._move_on)
        self.setMinimumSize(280, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.destroyed.connect(self.kept.drop)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.kept.drop)

    # ---- what is shown

    def set_scene(self, scene: Scene | None) -> None:
        """Another scene; ``None``: nothing to show. The camera goes on showing the whole of it, or the same place
        of the line; another line is seen whole."""
        old, self.scene = self.scene, scene
        if self.kept.drawer is not None and scene is not None:
            self.kept.drawer.set_scene(scene.scenery, scene.drawing, scene.stage)
        if self.whole or old is None or scene is None or old.drawing.layout != scene.drawing.layout:
            self.look(None)
        else:
            self.look(old.followed(self.camera, scene))

    def set_flow(self, stations: fs.Stations, labels: tuple[lb.Label, ...], pace: float, work: ft.Work | None = None,
                 gas_pace: float = 0.0) -> None:
        """Another instant."""
        self.stations, self.labels, self.pace = stations, labels, pace
        self.work, self.gas_pace = work or ft.Work(), gas_pace
        if self.kept.drawer is not None:
            self.kept.drawer.set_stations(stations)
            self.kept.drawer.set_work(self.work)
        self.redraw()

    def show_parts(self, shown: Shown, labels: bool, moving: bool) -> None:
        self.shown, self.with_labels, self.moving = shown, labels, moving
        if self.kept.drawer is not None:
            self.kept.drawer.set_shown(shown)
        if self.whole and self.scene is not None:
            self.look(None)  # with or without room for the production unit
        self.redraw()

    def redraw(self) -> None:
        self.stale = True
        self.update()

    def apply_theme(self) -> None:
        if self.kept.drawer is not None:
            self.kept.drawer.set_colors(flow_colors(tokens().name), scene_colors(tokens().name))
        self.redraw()

    def whole_view(self) -> Camera | None:
        if self.scene is None or self.width() <= 0 or self.height() <= 0:
            return None
        return overview(self.scene.stage, self.scene.drawing, self.width() / self.height(), self.shown.unit)

    def view_at(self, x: float, y: float) -> Camera | None:
        if self.scene is None:
            return None
        found = pick(self.camera, self.scene.drawing, x, y, self.width(), self.height())
        return self.scene.close_up(found, CLOSE_UP, self.camera.elevation) if found is not None else None

    # ---- drawing

    def reopen(self) -> None:
        """Choose the drawing again (the preference changed)."""
        self.kept.drop()
        self.redraw()

    def _use(self, drawer: Drawer) -> None:
        self.kept.drop()
        self.kept.drawer = drawer
        drawer.set_colors(flow_colors(tokens().name), scene_colors(tokens().name))
        drawer.set_shown(self.shown)
        if self.scene is not None and self.stations is not None:
            drawer.set_scene(self.scene.scenery, self.scene.drawing, self.scene.stage)
            drawer.set_stations(self.stations)
            drawer.set_work(self.work)
        QTimer.singleShot(0, self, self.drawerChosen.emit)  # it may be in a paint event

    def _open(self) -> None:
        """The first picture, which takes longer: it opens the drawing."""
        if self.kept.drawer is None and self.scene is not None and self.stations is not None and self.isVisible():
            self._render()
            self.update()

    def image(self, width: int, height: int, ratio: float) -> QImage:
        """The scene alone, with ``ratio`` pixels for each one of the window."""
        size = max(round(width * ratio), 16), max(round(height * ratio), 16)
        prefs = services().prefs
        if self.kept.drawer is None:
            drawer, self.why_simple = open_drawer(prefs)
            self._use(drawer)
        assert self.kept.drawer is not None
        try:
            found = self.kept.drawer.image(self.camera, *size, self.shift, ratio, self.gas_shift)
        except Unavailable as e:
            log.warning("3D view: %s; the simple drawing takes over", e)
            self.why_simple = MISSING
            self._use(Sketch())
            found = self.kept.drawer.image(self.camera, *size, self.shift, ratio, self.gas_shift)
        worked(prefs)
        return found

    def moves(self) -> bool:
        """The flow is drawn moving."""
        return self.moving and (self.pace != 0.0 or self.gas_pace != 0.0) and self.scene is not None

    def _render(self) -> None:
        moving, first = self.moves() or self.steering, self.kept.drawer is None
        ratio = self.devicePixelRatioF() * (self.detail.scale if moving else 1.0)
        began = perf_counter()
        self.picture = self.image(self.width(), self.height(), ratio)
        self.spent = perf_counter() - began
        if moving and not first:  # the first picture also prepares the drawing
            self.detail.took(self.spent)
        self.stale = False

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        ready = self.scene is not None and self.stations is not None
        if ready and self.kept.drawer is None:
            QTimer.singleShot(0, self, self._open)  # the window shows up first, with the last picture if there is one
        elif ready and self.stale:
            self._render()  # before the window's painter starts
        p = QPainter(self)
        if not ready or self.picture.isNull():
            p.fillRect(self.rect(), QColor(tokens().surface))
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(self.rect()), self.picture)
        self._overlay(p, self.width(), self.height(), None if self.drag is not None else self.pointer)
        if self.hasFocus() and self.keyboard:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(tokens().accent), 2))
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.end()
        if self.moves() and not self.step.isActive():
            self.step.start(round(1000 * max(PERIOD - self.spent, 1.3 * self.spent)))

    def _overlay(self, p: QPainter, width: int, height: int, pointer: QPointF | None) -> None:
        """The labels, the scales and what is under the pointer, over the picture."""
        assert self.scene is not None
        colors, fonts = scene_colors(tokens().name), lb.Fonts.of_window()
        taken = [lb.paint_caption(p, self.caption, width, height, colors, fonts)] if self.caption else []
        if self.with_labels:
            lb.paint(p, lb.place(self.labels, self.camera, width, height, fonts, taken), colors, fonts)
        if pointer is None:
            return
        drawing = self.scene.drawing
        found = pick(self.camera, drawing, pointer.x(), pointer.y(), width, height)
        lines = self.describe(float(drawing.s[found])) if found is not None else []
        if found is None or not lines:
            return
        x, y, _depth = self.camera.project(np.array([[drawing.x[found], drawing.y[found], drawing.z[found]]]),
                                           width, height)[0]
        lb.paint_mark(p, QPointF(float(x), float(y)), colors)
        lb.paint_lines(p, lines, lb.beside(pointer, lb.lines_size(lines, fonts), width, height), colors, fonts)

    def _move_on(self) -> None:
        now = perf_counter()
        passed, self.clock = min(now - self.clock, 0.1), now
        self.shift = (self.shift + self.pace * passed) % WRAP
        self.gas_shift = (self.gas_shift + self.gas_pace * passed) % WRAP
        self.redraw()

    def export(self) -> QImage:
        """The view as it is, in the resolution of the other exported images, with its legend below."""
        width, height = self.width(), self.height()
        below = math.ceil(self.footer.height(width)) + 12 if self.footer.blocks else 0
        out = QImage(width * EXPORT_SCALE, (height + below) * EXPORT_SCALE, QImage.Format.Format_RGB32)
        out.setDevicePixelRatio(EXPORT_SCALE)
        out.fill(QColor(tokens().surface))
        if self.scene is None or self.stations is None:
            return out
        picture = self.image(width, height, min(float(EXPORT_SCALE), math.sqrt(LARGEST / (width * height))))
        self.stale = True
        p = QPainter(out)
        p.setRenderHints(QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, width, height), picture)
        self._overlay(p, width, height, None)
        p.translate(0, height + 6)
        self.footer.paint(p, width)
        p.end()
        return out
