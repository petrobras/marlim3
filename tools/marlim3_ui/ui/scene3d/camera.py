"""Where the 3D scene is seen from: a camera that turns around a point (no Qt)."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from ...core.flow_scene import HEAD, Drawing, Stage

FIELD = 32.0  # degrees, from the bottom to the top of the picture
AZIMUTH, ELEVATION = (-75.0, 75.0), (-12.0, 80.0)  # how far the camera turns: never behind the block
NEAR, FAR = 0.03, 9.0  # distances from the point it looks at
ROOM = 0.93  # of the picture, for the whole scene
LABEL = 0.07  # room over a place for its label, in the scene


@dataclass(frozen=True)
class Camera:
    target: tuple[float, float, float]
    azimuth: float = 0.0  # degrees, to the right of the block's front
    elevation: float = 6.0  # degrees, above the point it looks at
    distance: float = 2.4

    def axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The way to the right, up, and from the target to the eye."""
        a, e = math.radians(self.azimuth), math.radians(self.elevation)
        back = np.array([math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)])
        right = np.array([math.cos(a), 0.0, -math.sin(a)])
        return right, np.cross(back, right), back

    @property
    def eye(self) -> np.ndarray:
        return np.array(self.target) + self.distance * self.axes()[2]

    def matrix(self, aspect: float) -> np.ndarray:
        """From the scene to the clip space of OpenGL, for a picture ``aspect`` times as wide as tall."""
        right, up, back = self.axes()
        eye = self.eye
        view = np.eye(4)
        for row, axis in enumerate((right, up, back)):
            view[row, :3], view[row, 3] = axis, -float(axis @ eye)
        near, far = 0.02 * self.distance, self.distance + 6.0
        f = 1.0 / math.tan(math.radians(FIELD) / 2)
        lens = np.zeros((4, 4))
        lens[0, 0], lens[1, 1] = f / aspect, f
        lens[2, 2], lens[2, 3] = (far + near) / (near - far), 2 * far * near / (near - far)
        lens[3, 2] = -1.0
        return lens @ view

    def project(self, points: np.ndarray, width: float, height: float) -> np.ndarray:
        """Where ``points`` (n x 3) fall in a picture of ``width`` x ``height``: x, y (down) and their depth in
        front of the eye (not positive: behind it)."""
        at = np.atleast_2d(points)
        clip = np.column_stack((at, np.ones(len(at)))) @ self.matrix(width / height).T
        w = np.where(np.abs(clip[:, 3]) < 1e-9, 1e-9, clip[:, 3])
        return np.column_stack(((clip[:, 0] / w + 1) / 2 * width, (1 - clip[:, 1] / w) / 2 * height, clip[:, 3]))

    def pixel(self, height: float) -> float:
        """The size of a pixel at the distance of 1, in a picture ``height`` pixels tall."""
        return 2 * math.tan(math.radians(FIELD) / 2) / height

    # ---- moving it

    def turned(self, right: float, up: float) -> Camera:
        """Turned by some degrees around its target."""
        return replace(self, azimuth=_within(self.azimuth + right, AZIMUTH),
                       elevation=_within(self.elevation + up, ELEVATION))

    def moved(self, dx: float, dy: float, height: float) -> Camera:
        """Moved with the pointer, by pixels of a picture ``height`` tall."""
        right, up, _back = self.axes()
        step = self.pixel(height) * self.distance
        x, y, z = np.array(self.target) - right * dx * step + up * dy * step
        return replace(self, target=(float(x), float(y), float(z)))

    def zoomed(self, factor: float, dx: float = 0.0, dy: float = 0.0, height: float = 1.0) -> Camera:
        """``factor`` times closer, keeping in place what is ``dx``, ``dy`` pixels away from the centre."""
        distance = _within(self.distance / factor, (NEAR, FAR))
        kept = self.distance / distance
        return replace(self.moved(dx * (1 / kept - 1), dy * (1 / kept - 1), height), distance=distance)


def _within(value: float, limits: tuple[float, float]) -> float:
    return min(max(value, limits[0]), limits[1])


def _extent(stage: Stage, drawing: Drawing, unit: bool) -> np.ndarray:
    """Points that tell how far the scene goes: the corners of the block, the line, and what stands at its places,
    with their labels."""
    out: list[tuple[float, float, float]] = []
    for x, ground in ((stage.left, stage.ground_y[0]), (stage.right, stage.ground_y[-1])):
        top = float(ground) if stage.surface is None else stage.surface
        out += [(x, stage.bottom, 0.0), (x, top, 0.0), (x, top, stage.back)]
    every = slice(None, None, max(1, len(drawing.s) // 60))
    for side in (-1.0, 1.0):
        out += zip(drawing.x[every], drawing.y[every] + side * drawing.radius[every], drawing.z[every])
    for mark in drawing.layout.marks:
        x, y, z = drawing.at(mark.s)
        over = drawing.over(mark, unit)
        aside = 0.55 * over if mark.kind == HEAD else 0.0  # its frame is wider than the pipe, and nearer
        out += [(x - aside, y + over + LABEL, z + aside), (x + aside, y + over + LABEL, z + aside)]
    return np.array(out, dtype=float)


def overview(stage: Stage, drawing: Drawing, aspect: float, unit: bool = True) -> Camera:
    """The whole scene, with the production ``unit`` or without it, from its front and a little above the sea bed:
    the sea is seen from below."""
    points = _extent(stage, drawing, unit)
    ground = float(stage.ground_y.max())
    eye = ground + (0.16 * (stage.surface - ground) if stage.surface is not None else 0.35)
    middle = (points.min(axis=0) + points.max(axis=0)) / 2
    camera = Camera((float(middle[0]), float(middle[1]), 0.0), distance=3.0)
    for _ in range(6):  # each one closer to the picture it fills
        lift = max(-0.5, min(0.5, (eye - camera.target[1]) / camera.distance))
        camera = replace(camera, elevation=_within(math.degrees(math.asin(lift)), (3.0, 20.0)))
        at = camera.project(points, aspect, 1.0)[:, :2]
        (left, top), (right, bottom) = at.min(axis=0), at.max(axis=0)
        camera = camera.moved(float(aspect - left - right) / 2, float(1.0 - top - bottom) / 2, 1.0)
        camera = replace(camera, distance=camera.distance * float(max((right - left) / aspect, bottom - top)) / ROOM)
    return camera


def focus(at: tuple[float, float, float], span: float, elevation: float) -> Camera:
    """A stretch of the line ``span`` tall around ``at``."""
    return Camera(at, 0.0, elevation, _within(span / (2 * math.tan(math.radians(FIELD) / 2)), (NEAR, FAR)))
