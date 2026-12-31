"""Draws the 3D scene with QPainter: where there is no OpenGL 3.3, and where the user prefers it.

The camera, the line and what flows in it are the same as in ``renderer``, and so are the calls. Only the looks are
plainer: flat colours in place of light and textures, and the pipe as a strip with the shapes of each pattern on it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF, QRegion

from ...core import flow_patterns as fp
from ...core import fittings as ft
from ...core import flow_scene as fs
from ...core import lithology
from ..design.flow import FlowColors, SceneColors, flow_colors, scene_colors
from . import fittings
from .camera import Camera
from .scenery import CASING, CEMENT, COLLAR, RING_SPACING, SUN, VERTEX, Relief, Scenery, Shown, rgb

BED = (44, 9)  # cells of the sea bed
MOST = 1400  # samples of the line in a picture
THIN = 2.2  # pixels: a pipe with a smaller radius only shows how much liquid it holds
_NONE = Qt.PenStyle.NoPen
_LIQUID, _GAS, _BUBBLE, _SLUG, _STRATIFIED, _ANNULAR, _MIST, _TRANSITION, _UNKNOWN = range(len(fs.KINDS))
_CHANCE = np.random.default_rng(3).random((61, 40, 4))  # of the small bubbles of each slug unit


def _color(color: Sequence[float] | np.ndarray, alpha: float = 1.0) -> QColor:
    r, g, b = (min(max(float(c), 0.0), 1.0) for c in color)
    return QColor.fromRgbF(r, g, b, alpha)


def _lit(color: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """As the shaders light a surface."""
    d = normal @ (np.array(SUN) / np.linalg.norm(SUN)) * 0.5 + 0.5
    return np.asarray(color * (0.34 + 0.78 * d * d)[..., None])


class _View:
    """From the scene to a picture."""

    def __init__(self, camera: Camera, width: int, height: int):
        self.camera, self.width, self.height = camera, width, height
        self.matrix = camera.matrix(width / height).T
        self.near = 0.03 * camera.distance

    def clip(self, points: np.ndarray) -> np.ndarray:
        return np.column_stack((points, np.ones(len(points)))) @ self.matrix

    def pixels(self, clip: np.ndarray) -> np.ndarray:
        w = clip[:, 3:]
        return np.column_stack(((clip[:, :1] / w + 1) / 2 * self.width, (1 - clip[:, 1:2] / w) / 2 * self.height))

    def outline(self, points: Sequence[Sequence[float]] | np.ndarray) -> QPolygonF:
        """An outline in the scene, without what is behind the eye."""
        clip = self.clip(np.asarray(points, float))
        ahead = clip[:, 3] - self.near
        if (ahead < 0).any():
            kept = []
            for i, (a, da) in enumerate(zip(clip, ahead)):
                b, db = clip[i - 1], ahead[i - 1]
                if (da < 0) != (db < 0):
                    kept.append(a + (b - a) * da / (da - db))
                if da >= 0:
                    kept.append(a)
            if len(kept) < 3:
                return QPolygonF()
            clip = np.array(kept)
        return _polygon(self.pixels(clip))


def _polygon(points: np.ndarray) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points.tolist()])


@dataclass(frozen=True)
class _Tube:
    """The pipe on the picture: for each sample its drawn length, its centre, the way across it (up in a level pipe)
    and its radius, all in pixels, and how level it is."""

    along: np.ndarray
    centre: np.ndarray
    across: np.ndarray
    radius: np.ndarray
    level: np.ndarray
    shown: np.ndarray  # is it in the picture

    @classmethod
    def of(cls, drawing: fs.Drawing, view: _View) -> _Tube:
        points = np.column_stack((drawing.x, drawing.y, drawing.z))
        way = np.gradient(points, axis=0)
        level = np.sqrt(np.clip(1 - (way[:, 1] / np.maximum(np.linalg.norm(way, axis=1), 1e-12)) ** 2, 0, 1))
        clip = view.clip(points)
        ahead = clip[:, 3] > view.near
        clip[~ahead, 3] = view.near
        at = view.pixels(clip)
        radius = np.maximum(drawing.radius / (clip[:, 3] * view.camera.pixel(view.height)), 0.9)
        margin = 4 * radius + 20
        shown = (ahead & (at[:, 0] > -margin) & (at[:, 0] < view.width + margin) & (at[:, 1] > -margin)
                 & (at[:, 1] < view.height + margin))
        inside = np.flatnonzero(shown)
        if not len(inside):
            none = np.empty(0)
            return cls(none, np.empty((0, 2)), np.empty((0, 2)), none, none, np.empty(0, dtype=bool))
        first, last = max(int(inside[0]) - 1, 0), min(int(inside[-1]) + 2, len(at))
        pick = np.unique(np.linspace(first, last - 1, min(last - first, MOST)).astype(int))
        at, radius = at[pick], radius[pick]
        run = np.gradient(at, axis=0) if len(at) > 1 else np.array([[1.0, 0.0]])
        run /= np.maximum(np.linalg.norm(run, axis=1, keepdims=True), 1e-9)
        across = np.column_stack((run[:, 1], -run[:, 0])) * _sides(run[:, 0])[:, None]
        return cls(drawing.along[pick], at, across, radius, level[pick], shown[pick])

    def at(self, along: np.ndarray, v: np.ndarray | float) -> np.ndarray:
        """Pixels at the drawn lengths ``along``, ``v`` radii across."""
        cx, cy, nx, ny, r = (np.interp(along, self.along, a) for a in (
            self.centre[:, 0], self.centre[:, 1], self.across[:, 0], self.across[:, 1], self.radius))
        return np.column_stack((cx + nx * r * v, cy + ny * r * v))

    def band(self, start: float, end: float, low: float | np.ndarray = -1.0, high: float | np.ndarray = 1.0,
             steps: int = 0) -> QPolygonF:
        """The strip from ``start`` to ``end`` between two heights across; the heights can change along it, given at
        ``steps`` places."""
        if steps:
            along = np.linspace(start, end, steps)
        else:
            along = np.concatenate(([start], self.along[(self.along > start) & (self.along < end)], [end]))
        return _polygon(np.concatenate((self.at(along, high), self.at(along[::-1], np.flip(low)))))


def _sides(right: np.ndarray) -> np.ndarray:
    """1 where the line goes to the right of the picture and -1 where it goes to the left, by its direction
    ``right`` (-1 to 1): an upright stretch keeps the side of what comes before it, or after it at the start."""
    sure = np.flatnonzero(np.abs(right) > 0.25)
    if not len(sure):
        return np.ones(len(right))
    last = np.maximum.accumulate(np.where(np.abs(right) > 0.25, np.arange(len(right)), sure[0]))
    return np.sign(right[last])


class Sketch:
    """Same calls as ``renderer.Renderer``."""

    device = "simple drawing"

    def __init__(self) -> None:
        self.flow = flow_colors("")
        self.colors = scene_colors("")
        self.scenery: Scenery | None = None
        self.drawing: fs.Drawing | None = None
        self.stage: fs.Stage | None = None
        self.stations: fs.Stations | None = None
        self.work = ft.Work()
        self.fitted: np.ndarray | None = None  # the equipment on the line, of ``work``
        #: that equipment as last drawn, whole and only what is out of the sea, and what it was drawn for
        self.stood: dict[bool, tuple[tuple[object, ...], QImage]] = {}
        self.shown = Shown()
        self.version = 0
        #: what stands still, as last drawn: what it was drawn for, what is behind the pipe and what is over it
        self.still: tuple[tuple[object, ...], QImage, QImage | None] | None = None

    def set_colors(self, flow: FlowColors, scene: SceneColors) -> None:
        self.flow, self.colors, self.fitted = flow, scene, None
        self.version += 1

    def set_scene(self, scenery: Scenery, drawing: fs.Drawing, stage: fs.Stage) -> None:
        self.scenery, self.drawing, self.stage, self.fitted = scenery, drawing, stage, None
        self.version += 1

    def set_stations(self, found: fs.Stations) -> None:
        self.stations = found

    def set_work(self, work: ft.Work) -> None:
        if work.fittings != self.work.fittings:
            self.fitted = None
        self.work = work

    def set_shown(self, shown: Shown) -> None:
        self.shown = shown
        self.version += 1

    def release(self) -> None:
        self.still = None
        self.stood.clear()

    def image(self, camera: Camera, width: int, height: int, shift: float, dot: float = 1.0,
              gas: float = 0.0) -> QImage:
        if self.drawing is None or self.stage is None or self.stations is None or self.scenery is None:
            return QImage()
        view = _View(camera, width, height)
        key = (camera, width, height, self.version)
        if self.still is None or self.still[0] != key:
            self.still = key, *self._stand(view)
        _key, behind, over = self.still
        out = behind.copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tube = _Tube.of(self.drawing, view)
        self._line(p, tube, shift)
        self._equipment(p, view, gas, dot)
        if over is not None:
            p.drawImage(0, 0, over)
            assert self.stage.surface is not None
            dry = self.drawing.along[self.drawing.y > self.stage.surface]
            if len(dry) and len(tube.along) > 1:  # the end of the line comes out of the sea
                p.setClipRegion(_region(tube.band(float(dry[0]), float(dry[-1]), -1.2, 1.2)))
                self._line(p, tube, shift)
                p.setClipping(False)
                self._equipment(p, view, gas, dot, dry=True)
        p.end()
        return out

    def _stand(self, view: _View) -> tuple[QImage, QImage | None]:
        """What stands still behind the pipe, and what is over it: the sea, when it is seen from above."""
        assert self.drawing is not None and self.stage is not None and self.scenery is not None
        behind = QImage(view.width, view.height, QImage.Format.Format_RGB32)
        p = QPainter(behind)
        _backdrop(p, view, self.colors)
        wet = self.shown.water and self.stage.surface is not None
        above = wet and self.stage.surface is not None and view.camera.eye[1] > self.stage.surface
        radius = float(self.drawing.radius.max())
        _surroundings(p, view, self.stage, self.scenery, radius, self.colors, self.shown, under=above)
        p.end()
        if not wet:
            return behind, None
        over = QImage(view.width, view.height, QImage.Format.Format_ARGB32_Premultiplied)
        over.fill(Qt.GlobalColor.transparent)
        p = QPainter(over)
        p.setPen(_NONE)
        if above:
            _surface(p, view, self.stage, self.colors)
            _solids(p, view, _standing(self.scenery, self.shown), self.stage.surface, 1.0)
        _ends(p, view, self.stage, self.colors)
        p.end()
        return behind, over

    def _equipment(self, p: QPainter, view: _View, gas: float, dot: float, dry: bool = False) -> None:
        """What is on the line and the gas in the annulus; ``dry``: only what is out of the sea."""
        assert self.drawing is not None and self.stage is not None
        p.setPen(_NONE)
        eye, pixel = view.camera.eye, view.camera.pixel(view.height) * dot
        if not dry:
            _flats(p, view, fittings.gas_marks(self.drawing, self.work.gas, gas, eye, pixel, self.colors))
        if not self.shown.equipment:
            return
        if self.fitted is None:
            self.fitted = fittings.solids(self.drawing, self.work, self.colors, (self.flow.liquid, self.flow.gas))
            self.stood.clear()
        key = (view.camera, view.width, view.height, self.version)
        if dry not in self.stood or self.stood[dry][0] != key:
            layer = QImage(view.width, view.height, QImage.Format.Format_ARGB32_Premultiplied)
            layer.fill(Qt.GlobalColor.transparent)
            q = QPainter(layer)
            q.setPen(_NONE)
            _solids(q, view, self.fitted, self.stage.surface if dry else None, 1.0, closed=True)
            q.end()
            self.stood[dry] = key, layer
        p.drawImage(0, 0, self.stood[dry][1])
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not dry:
            _flats(p, view, fittings.gas_lift(self.drawing, self.work, gas, eye, pixel, self.colors))
            _flats(p, view, fittings.pigs(self.drawing, self.work, eye, pixel, self.colors))

    def _line(self, p: QPainter, tube: _Tube, shift: float) -> None:
        assert self.drawing is not None and self.stage is not None and self.stations is not None
        if len(tube.along) > 1:
            _casing(p, tube, self.drawing, self.stage, self.colors, self.flow)
            _pipe(p, tube, self.stations, shift, self.flow, self.colors)
            _rings(p, tube, self.drawing, self.colors)
            _collars(p, tube, self.drawing, self.colors)


# ---------------------------------------------------------------- what stands still


def _backdrop(p: QPainter, view: _View, colors: SceneColors) -> None:
    sky = QLinearGradient(0, 0, 0, view.height)
    sky.setColorAt(0, QColor(colors.sky_top))
    sky.setColorAt(1, QColor(colors.sky_bottom))
    p.fillRect(0, 0, view.width, view.height, sky)


def _surroundings(p: QPainter, view: _View, stage: fs.Stage, scenery: Scenery, radius: float,
                  colors: SceneColors, shown: Shown, under: bool) -> None:
    """What is ``shown`` around the line; ``under``: only what is under the sea (the rest goes over it)."""
    p.setPen(_NONE)
    relief = Relief(stage, radius)
    eye = view.camera.eye
    solids = _standing(scenery, shown)
    level = stage.surface if shown.water else None
    if level is not None:
        if not under:
            _solids(p, view, solids, level, 1.0)
        low = float(stage.ground_y.min()) - 0.02
        for x0, z0, x1, z1 in ((stage.left, 0, stage.left, stage.back), (stage.right, 0, stage.right, stage.back),
                               (stage.left, stage.back, stage.right, stage.back)):
            if x0 == x1 and (eye[0] < x0) == (x0 == stage.left):
                continue  # an end seen from outside: drawn over the pipe
            _wall(p, view, (x0, z0), (x1, z1), low, level, colors, 1.0)
        if not under:
            _surface(p, view, stage, colors)
    if shown.formation:
        _bed(p, view, stage, relief, colors)
    _solids(p, view, solids, level, -1.0)
    if shown.unit and scenery.ropes.size:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ropes = scenery.ropes.reshape(-1, 6, VERTEX)
        clip = view.clip(ropes[:, (0, 1), :3].reshape(-1, 3))
        ends = view.pixels(clip).reshape(-1, 2, 2)
        p.setPen(QPen(QColor(colors.mooring), max(view.height / 700, 0.9)))
        for (a, b), w in zip(ends, clip[:, 3].reshape(-1, 2)):
            if w.min() > view.near:
                p.drawLine(QPointF(*a), QPointF(*b))
        p.setPen(_NONE)
    if shown.formation:
        _layers(p, view, stage, eye, colors)


def _standing(scenery: Scenery, shown: Shown) -> np.ndarray:
    """The meshes of what stands on the ground and on the sea."""
    return np.concatenate([scenery.head, *([scenery.stones] if shown.formation else []),
                           *([scenery.unit] if shown.unit else [])])


def _solids(p: QPainter, view: _View, solids: np.ndarray, surface: float | None, side: float,
            closed: bool = False) -> None:
    """The rocks, the wellhead and the platform: what is over the ``surface`` (``side`` 1) or under it (-1).
    ``closed``: bodies whose far side is never seen."""
    faces = solids.reshape(-1, 3, VERTEX)
    if surface is not None:
        faces = faces[(faces[:, :, 1].mean(axis=1) - surface) * side > 0]
    clip = view.clip(faces[:, :, :3].reshape(-1, 3)).reshape(-1, 3, 4)
    seen = (clip[..., 3] > view.near).all(axis=1)
    faces, clip = faces[seen], clip[seen]
    corners = view.pixels(clip.reshape(-1, 4)).reshape(-1, 3, 2)
    inside = ((corners.max(axis=1) > 0) & (corners.min(axis=1) < (view.width, view.height))).all(axis=1)
    faces, clip, corners = faces[inside], clip[inside], corners[inside]
    normal = faces[:, 0, 3:6]
    turned = np.sign(np.einsum("ij,ij->i", normal, view.camera.eye - faces[:, 0, :3]))[:, None]
    if closed:
        facing = turned[:, 0] > 0
        faces, clip, corners, normal, turned = (a[facing] for a in (faces, clip, corners, normal, turned))
    shades = _lit(faces[:, 0, 6:9], normal * turned)
    vivid = faces[:, 0, 9] >= fittings.VIVID
    shades[vivid] += 0.65 * (faces[vivid, 0, 6:9] - shades[vivid])
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)  # faces that touch would show a seam
    for i in np.argsort(-clip[..., 3].mean(axis=1)):
        p.setBrush(_color(shades[i]))
        p.drawConvexPolygon(_polygon(corners[i]))


def _flats(p: QPainter, view: _View, triangles: np.ndarray) -> None:
    """What faces the eye, in the order it comes."""
    if not len(triangles):
        return
    clip = view.clip(triangles[:, :3].astype(float))
    seen = (clip[:, 3].reshape(-1, 3) > view.near).all(axis=1)
    corners = view.pixels(np.where(clip[:, 3:] > view.near, clip, 1.0)).reshape(-1, 3, 2)
    colors = triangles[::3, 6:9]
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)  # the triangles of one shape touch
    for i in np.flatnonzero(seen):
        p.setBrush(_color(colors[i]))
        p.drawConvexPolygon(_polygon(corners[i]))
    p.setRenderHint(QPainter.RenderHint.Antialiasing)


def _wall(p: QPainter, view: _View, start: tuple[float, float], end: tuple[float, float], low: float, high: float,
          colors: SceneColors, alpha: float) -> None:
    """A wall of water from ``start`` to ``end`` (x, z), dark at the bottom."""
    outline = view.outline([(start[0], high, start[1]), (end[0], high, end[1]), (end[0], low, end[1]),
                            (start[0], low, start[1])])
    if outline.isEmpty():
        return
    box = outline.boundingRect()
    water = QLinearGradient(box.topLeft(), box.bottomLeft())
    for at, color in ((0.0, colors.water_top), (0.45, colors.water_middle), (0.95, colors.water_deep)):
        water.setColorAt(at, _color(rgb(color), alpha))
    p.setBrush(QBrush(water))
    p.drawPolygon(outline)


def _bed(p: QPainter, view: _View, stage: fs.Stage, relief: Relief, colors: SceneColors) -> None:
    x = np.linspace(stage.left, stage.right, BED[0] + 1)
    z = stage.back * np.linspace(0, 1, BED[1] + 1) ** 1.4
    gx, gz = np.meshgrid(x, z, indexing="ij")
    gy = relief.height(gx, gz)
    points = np.stack((gx, gy, gz), axis=-1)
    a, b, c, d = points[:-1, :-1], points[1:, :-1], points[1:, 1:], points[:-1, 1:]
    normal = np.cross(b - a, d - a)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    shades = _lit(np.array(rgb(colors.sand)), normal * np.sign(normal[..., 1:2]))
    quads = np.stack((a, b, c, d), axis=2)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for j in range(BED[1] - 1, -1, -1):  # from the back to the front
        for i in range(BED[0]):
            p.setBrush(_color(shades[i, j]))
            p.drawPolygon(view.outline(quads[i, j]))


#: how each rock is told in the plain drawing: as on geological charts, dots, blocks, crosses and lines
_HATCH = {lithology.SANDSTONE: Qt.BrushStyle.Dense6Pattern, lithology.SALT: Qt.BrushStyle.DiagCrossPattern,
          lithology.SHALE: Qt.BrushStyle.HorPattern}


def _layers(p: QPainter, view: _View, stage: fs.Stage, eye: np.ndarray, colors: SceneColors) -> None:
    """The cut in front of the block, and the end of it that is seen."""
    x = np.linspace(stage.left, stage.right, 161)
    bed = np.interp(x, stage.ground_x, stage.ground_y)
    edges = [np.clip(np.full_like(x, top) if np.isfinite(top) else bed, stage.bottom, bed) for _rock, top in stage.beds]
    edges.append(np.full_like(x, stage.bottom))
    ends = [(stage.left, 0)] if eye[0] < stage.left else [(stage.right, -1)] if eye[0] > stage.right else []
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for (rock, _top), above, below in zip(stage.beds, edges, edges[1:]):
        if not (above - below > 1e-6).any():
            continue
        color, shade = (np.array(rgb(c)) for c in colors.rocks[lithology.ROCKS.index(rock)])
        front = np.zeros_like(x)
        shapes = [(np.concatenate((np.column_stack((x, above, front)), np.column_stack((x, below, front))[::-1])), 0.95)]
        shapes += [(np.array([(ex, above[i], 0), (ex, above[i], stage.back), (ex, below[i], stage.back),
                              (ex, below[i], 0)]), 0.78) for ex, i in ends]
        for k, (face, light) in enumerate(shapes):
            outline = view.outline(face)
            p.setBrush(_color(color * light))
            p.drawPolygon(outline)
            if rock in _HATCH:
                p.setBrush(QBrush(_color(shade, 0.55), _HATCH[rock]))
                p.drawPolygon(outline)
            elif k == 0:
                _blocks(p, view, x, above, below, _color(shade, 0.8))


def _blocks(p: QPainter, view: _View, x: np.ndarray, above: np.ndarray, below: np.ndarray, color: QColor) -> None:
    """The joints of a carbonate, as the bricks of a geological chart."""
    tall, wide = 0.062, 0.15
    p.setPen(QPen(color, 1.0))

    def line(x0: float, y0: float, x1: float, y1: float) -> None:
        clip = view.clip(np.array([(x0, y0, 0.0), (x1, y1, 0.0)]))
        if clip[:, 3].min() > view.near:
            (ax, ay), (bx, by) = view.pixels(clip)
            p.drawLine(QPointF(ax, ay), QPointF(bx, by))

    for row in range(int(np.floor(below.min() / tall)), int(np.ceil(above.max() / tall)) + 1):
        y = row * tall
        inside = np.flatnonzero((above >= y) & (below <= y))
        for part in np.split(inside, np.flatnonzero(np.diff(inside) > 1) + 1) if len(inside) else ():
            line(float(x[part[0]]), y, float(x[part[-1]]), y)
        for at in np.arange(x[0] + (row % 2 + 0.5) * wide / 2, x[-1], wide):
            low, high = max(y, float(np.interp(at, x, below))), min(y + tall, float(np.interp(at, x, above)))
            if high > low:
                line(float(at), low, float(at), high)
    p.setPen(_NONE)


def _surface(p: QPainter, view: _View, stage: fs.Stage, colors: SceneColors) -> None:
    """The sea from below, or from above: what is under it shows through."""
    assert stage.surface is not None
    under = view.camera.eye[1] < stage.surface
    p.setBrush(_color(rgb(colors.wave_dark if under else colors.water_top), 1.0 if under else 0.55))
    p.drawPolygon(view.outline([(stage.left, stage.surface, 0), (stage.right, stage.surface, 0),
                                (stage.right, stage.surface, stage.back), (stage.left, stage.surface, stage.back)]))


def _ends(p: QPainter, view: _View, stage: fs.Stage, colors: SceneColors) -> None:
    """The end of the sea that is seen from outside."""
    assert stage.surface is not None
    low = float(stage.ground_y.min()) - 0.02
    x = view.camera.eye[0]
    for at, outside in ((stage.left, x < stage.left), (stage.right, x > stage.right)):
        if outside:
            _wall(p, view, (at, 0), (at, stage.back), low, stage.surface, colors, 0.22)


# ---------------------------------------------------------------- the pipe


def _casing(p: QPainter, tube: _Tube, drawing: fs.Drawing, stage: fs.Stage, colors: SceneColors,
            flow: FlowColors) -> None:
    """The well cut open: the cement around the pipe and, where the model has an annulus, the casing and its gas."""
    layout = drawing.layout
    if layout.well is None:
        return
    well = drawing.between(layout.well)
    head = drawing.at(layout.well[0] if layout.top_first else layout.well[1])
    well &= drawing.y <= float(np.interp(head[0], stage.ground_x, stage.ground_y))
    if well.sum() < 2:
        return
    ends = np.clip(drawing.along[well][[0, -1]], tube.along[0], tube.along[-1])
    p.setPen(_NONE)
    inside, inner, outer = (np.asarray(v, float) for v in drawing.around())
    ringed = (inside > 0) & well
    hole = np.where(inside > 0, CEMENT * outer, CASING * drawing.radius)

    def fill(start: float, end: float, reach: np.ndarray, color: QColor) -> None:
        if end > start:
            along = np.concatenate(([start], tube.along[(tube.along > start) & (tube.along < end)], [end]))
            wide = np.interp(along, drawing.along, reach / drawing.radius)
            p.setBrush(color)
            p.drawPolygon(_polygon(np.concatenate((tube.at(along, wide), tube.at(along[::-1], -wide[::-1])))))

    fill(float(ends[0]), float(ends[1]), hole, QColor(colors.cement))
    if ringed.sum() < 2:
        return
    bottom = 1 if layout.top_first else 0  # which end of the annulus the packer shuts
    span = drawing.along[ringed][[0, -1]]
    a, b = (float(v) for v in np.clip(span, ends[0], ends[1]))
    fill(a, b, outer, QColor(colors.casing_light))
    gas, dark = np.array(rgb(flow.gas)), np.array(rgb(colors.casing_dark))
    fill(a, b, np.maximum(0.93 * outer, inner), _color(0.8 * gas + 0.2 * dark))
    fill(a, b, inner, QColor(colors.casing_dark))
    thick = 0.55 * float(outer[ringed][-bottom])
    shut = (float(span[1]) - thick, float(span[1])) if bottom else (float(span[0]), float(span[0]) + thick)
    fill(max(shut[0], a), min(shut[1], b), outer, QColor(colors.casing_dark))


def _collars(p: QPainter, tube: _Tube, drawing: fs.Drawing, colors: SceneColors) -> None:
    """What joins two diameters of the pipe."""
    p.setPen(_NONE)
    p.setBrush(QColor(colors.collar))
    for s in drawing.layout.changes:
        middle, half = float(np.interp(s, drawing.s, drawing.along)), 0.6 * float(np.interp(s, drawing.s, drawing.radius))
        a, b = max(middle - half, float(tube.along[0])), min(middle + half, float(tube.along[-1]))
        if b > a:
            p.drawPolygon(tube.band(a, b, -COLLAR, COLLAR))


def _stretches(kind: np.ndarray, along: np.ndarray) -> Iterator[tuple[int, float, float]]:
    """The stretches of the line with one drawing."""
    cuts = np.flatnonzero(np.diff(kind)) + 1
    starts, ends = np.concatenate(([0], cuts)), np.concatenate((cuts, [len(kind)]))
    for a, b in zip(starts, ends):
        yield int(kind[a]), float(along[a]), float(along[min(b, len(along) - 1)])


def _pipe(p: QPainter, tube: _Tube, stations: fs.Stations, shift: float, flow: FlowColors, colors: SceneColors) -> None:
    p.setPen(_NONE)
    liquid, gas = np.array(rgb(flow.liquid)), np.array(rgb(flow.gas))
    seen = tube.along[tube.shown]
    first, last = float(seen[0]), float(seen[-1])
    thin = float(np.median(tube.radius)) < THIN
    if thin:
        held = np.interp(tube.along, stations.along, stations.holdup)
        for a, b, h in _shades(held, tube.along):
            p.setBrush(_color(gas * (1 - h) + liquid * h))
            p.drawPolygon(tube.band(a, b))
        return
    for kind, start, end in _stretches(stations.kind, stations.along):
        a, b = max(start, first), min(end, last)
        if b <= a:
            continue
        p.setBrush(_color(gas if kind in (_GAS, _MIST) else liquid))
        p.drawPolygon(tube.band(a, b))
        p.save()
        p.setClipRegion(_region(tube.band(a, b)), Qt.ClipOperation.IntersectClip)  # within that of ``image``
        _fill(p, kind, _Stretch(tube, stations, a, b, shift, _color(liquid), _color(gas)))
        p.restore()
    edge = float(np.median(tube.radius)) * 0.07
    p.setBrush(Qt.BrushStyle.NoBrush)
    for v in (-1.0, 1.0):
        p.setPen(QPen(QColor(colors.glow), max(edge, 1.0)))
        p.drawPolyline(_polygon(tube.centre + tube.across * (tube.radius * v)[:, None]))
    p.setPen(_NONE)


def _region(outline: QPolygonF) -> QRegion:
    return QRegion(outline.toPolygon())


def _shades(held: np.ndarray, along: np.ndarray) -> Iterator[tuple[float, float, float]]:
    """The line in pieces of about the same holdup."""
    step = max(len(along) // 120, 1)
    for i in range(0, len(along) - 1, step):
        j = min(i + step, len(along) - 1)
        yield float(along[i]), float(along[j]), float(held[i:j + 1].mean())


@dataclass(frozen=True)
class _Stretch:
    """A piece of the pipe with one pattern, in the picture."""

    tube: _Tube
    stations: fs.Stations
    start: float
    end: float
    shift: float
    liquid: QColor
    gas: QColor

    def units(self) -> range:
        """The slug units in it."""
        a, b = np.interp((self.start, self.end), self.stations.along, self.stations.phase) - self.shift
        return range(int(np.floor(a)), int(np.floor(b)) + 1)

    def along(self, phase: np.ndarray | float) -> np.ndarray:
        """The drawn length at some slug units from the start of the line, as the flow is now."""
        return np.asarray(np.interp(np.asarray(phase) + self.shift, self.stations.phase, self.stations.along))

    def value(self, name: str, along: np.ndarray | float) -> np.ndarray:
        return np.asarray(np.interp(along, self.stations.along, getattr(self.stations, name)))


def _fill(p: QPainter, kind: int, at: _Stretch) -> None:
    if kind == _SLUG:
        for unit in at.units():
            _dots(p, at, unit, 14, at.gas, 0.11)
            _long_bubble(p, at, unit)
    elif kind == _BUBBLE:
        for unit in at.units():
            _dots(p, at, unit, 40, at.gas, 0.13)
    elif kind == _STRATIFIED:
        steps = int(np.clip((at.end - at.start) / float(at.stations.unit.mean()) * 40, 8, 600))
        along = np.linspace(at.start, at.end, steps)
        x = at.value("phase", along) - at.shift
        level = at.value("level", along) + 0.03 * np.sin(x * 9) + 0.02 * np.sin(x * 17 + 1)
        p.setBrush(at.gas)
        p.drawPolygon(at.tube.band(at.start, at.end, level, 1.0, steps))
    elif kind == _ANNULAR:
        steps = int(np.clip((at.end - at.start) / float(at.stations.unit.mean()) * 40, 8, 600))
        along = np.linspace(at.start, at.end, steps)
        x = at.value("phase", along) - at.shift
        core = np.clip(at.value("core", along), 0.2, 0.95)
        p.setBrush(at.gas)
        p.drawPolygon(at.tube.band(at.start, at.end, -core - 0.03 * np.sin(x * 11), core + 0.03 * np.sin(x * 13 + 1), steps))
        for unit in at.units():
            _dots(p, at, unit, 8, at.liquid, 0.13)
    elif kind == _MIST:
        for unit in at.units():
            _dots(p, at, unit, 26, at.liquid, 0.14)
    elif kind == _TRANSITION:
        for unit in at.units():
            _dots(p, at, unit, 10, at.gas, 0.14)
            _torn_pocket(p, at, unit)
    elif kind == _UNKNOWN:
        held = float(at.value("holdup", (at.start + at.end) / 2))
        outline = at.tube.band(at.start, at.end)
        gas, liquid = (np.array((c.redF(), c.greenF(), c.blueF())) for c in (at.gas, at.liquid))
        p.setBrush(_color(gas * (1 - held) + liquid * held))
        p.drawPolygon(outline)
        p.setBrush(QBrush(QColor(0, 0, 0, 90), Qt.BrushStyle.BDiagPattern))
        p.drawPolygon(outline)


def _long_bubble(p: QPainter, at: _Stretch, unit: int) -> None:
    """A bullet of gas: round nose downstream, against the top of a level pipe."""
    middle = float(at.along(unit + 0.3))
    size = float(at.value("bubble", middle))
    diameters = float(at.value("unit", middle)) * size / max(2 * float(np.interp(middle, at.tube.along, _drawn(at))), 1e-9)
    nose = min(0.75 / max(diameters, 0.2), 0.85)  # of its length, about three quarters of a diameter
    t = np.concatenate((np.linspace(0, 1 - nose, 6), 1 - nose + nose * np.sin(np.linspace(0, np.pi / 2, 12)[1:])))
    q = np.clip((1 - t) / nose, 0, 1)
    along = at.along(unit + t * size)
    lift = np.clip((np.interp(along, at.tube.along, at.tube.level) - 0.1) / 0.5, 0, 1)
    radius = (0.84 - 0.04 * lift) * np.sqrt(q * (2 - q))
    centre = np.maximum(1 - radius - 0.03, 0) * lift
    p.setBrush(at.gas)
    p.drawPolygon(_polygon(np.concatenate((at.tube.at(along, centre + radius),
                                           at.tube.at(along[::-1], (centre - radius)[::-1])))))


def _drawn(at: _Stretch) -> np.ndarray:
    """The radius of the pipe in the units of the scene, at the samples of the picture: a unit is a known number of
    diameters long."""
    units = at.value("unit", at.tube.along)
    spaced = np.clip(fs.SLUG_LENGTH / (1.0 - at.value("bubble", at.tube.along)), *fs.UNIT)
    return np.asarray(units / spaced / 2)


def _dots(p: QPainter, at: _Stretch, unit: int, count: int, color: QColor, size: float) -> None:
    """The small bubbles, or drops, of a slug unit."""
    chance = _CHANCE[unit % len(_CHANCE)][:count]
    along = at.along(unit + chance[:, 0])
    inside = (along > at.start) & (along < at.end)
    if not inside.any():
        return
    along, chance = along[inside], chance[inside]
    radius = np.interp(along, at.tube.along, at.tube.radius) * size * (0.35 + 0.65 * chance[:, 2])
    p.setBrush(color)
    for (x, y), r in zip(at.tube.at(along, 1.6 * chance[:, 1] - 0.8).tolist(), radius.tolist()):
        p.drawEllipse(QPointF(x, y), r, r)


def _torn_pocket(p: QPainter, at: _Stretch, unit: int) -> None:
    """A pocket of gas with no shape of its own."""
    chance = _CHANCE[(unit + 17) % len(_CHANCE)]
    turn = np.linspace(0, 2 * np.pi, 15)[:-1]
    reach = 0.55 + 0.45 * chance[:14, 0]
    p.setBrush(at.gas)
    p.drawPolygon(_polygon(at.tube.at(at.along(unit + 0.5 + 0.36 * reach * np.cos(turn)),
                                      0.72 * reach * np.sin(turn) + 0.12)))


def _rings(p: QPainter, tube: _Tube, drawing: fs.Drawing, colors: SceneColors) -> None:
    """The joints of the pipe."""
    if float(np.median(tube.radius)) < 2 * THIN:
        return
    spacing = RING_SPACING * float(drawing.radius.mean())
    well = drawing.along[drawing.between(drawing.layout.well)]
    first, last = float(tube.along[0]), float(tube.along[-1])
    for a in np.arange(np.ceil(first / spacing), last / spacing) * spacing:
        cased = bool(len(well)) and well[0] <= a <= well[-1]
        reach = 1.0 if cased else 1.12
        ends = tube.at(np.array([a, a]), np.array([-reach, reach]))
        width = float(np.interp(a, tube.along, tube.radius)) * (0.3 if cased else 0.2)
        p.setPen(QPen(QColor(colors.joint if cased else colors.ring), max(width, 1.0), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(*ends[0]), QPointF(*ends[1]))
    p.setPen(_NONE)


assert fs.KINDS[_UNKNOWN] == fp.UNKNOWN
