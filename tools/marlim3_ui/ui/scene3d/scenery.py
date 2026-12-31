"""The meshes of the 3D scene (no Qt): the block of ground with its rocks, the sea, the platform and its moorings,
and the ribbons and rings of the pipe.

Every vertex has ten numbers: its position, a direction (the normal of a surface, the way of the line at a ribbon)
and four more, which each shader reads in its own way:

* solids: their colour and how much they shine;
* the ground: the way along its outline, the height of the sea bed there, the material and the shadow of the pipe
  (the layers of rock are found by the shader, from the heights in ``flow_scene.Stage``);
* the water: the way along its outline, the height (or depth), and the material;
* ribbons: radius, length along the line, side (-1 or 1), and in the annulus the part of the radius the tubing takes.

Only the pipe, the annulus and the rocks say something about the model. The rest is there to tell where the well, the
sea bed and the platform are.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ...core import flow_scene as fs
from ..design.flow import SceneColors

Point = Sequence[float] | np.ndarray

VERTEX = 10  # numbers per vertex
SAND, ROCK_LAYERS = 0.0, 1.0  # materials of the ground
WATER, WAVES = 0.0, 1.0  # materials of the sea
RING_SPACING = 10.0  # radii between two joints of the pipe
MOST_RINGS = 90
CASING = 1.3  # radius of the hole of the well where it has no annulus, in radii of the pipe
CEMENT = 1.16  # radius of the hole around an annulus, in radii of the casing
COLLAR = 1.14  # radius of what joins two diameters, in radii of the pipe
CLEAR = 4.0  # radii of level ground behind the line
SUN = (-0.42, 0.78, 0.60)  # the way to the light
_ACROSS, _DEEP = 200, 56  # cells of the sea bed


@dataclass(frozen=True)
class Shown:
    """What of the scenery is drawn around the line."""

    unit: bool = True  # the production unit, with its moorings
    water: bool = True
    formation: bool = True  # the block of ground
    equipment: bool = True


@dataclass(frozen=True)
class Scenery:
    ground: np.ndarray  # triangles
    stones: np.ndarray  # on the ground
    head: np.ndarray  # the frame of the wellhead
    unit: np.ndarray
    water: np.ndarray  # the far side of the sea
    left: np.ndarray  # its two ends
    right: np.ndarray
    waves: np.ndarray  # its surface
    rings: np.ndarray
    particles: np.ndarray  # points
    ropes: np.ndarray  # ribbons, as triangles
    pipe: np.ndarray  # a ribbon, as a triangle strip
    casing: np.ndarray
    annulus: np.ndarray
    collars: np.ndarray  # ribbons, as triangles


def rgb(color: str) -> tuple[float, float, float]:
    """``#rrggbb`` as three numbers from 0 to 1."""
    return int(color[1:3], 16) / 255, int(color[3:5], 16) / 255, int(color[5:7], 16) / 255


def smooth(low: float, high: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - low) / (high - low), 0.0, 1.0)
    return np.asarray(t * t * (3 - 2 * t))


class Noise:
    """Smooth noise from 0 to 1 over a plane, always the same."""

    def __init__(self, seed: int):
        self.grid = np.random.default_rng(seed).random((64, 64))

    def __call__(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        i, j = np.floor(x).astype(int), np.floor(y).astype(int)
        f, g = x - i, y - j
        f, g = f * f * (3 - 2 * f), g * g * (3 - 2 * g)
        a, b, i1, j1 = i % 64, j % 64, (i + 1) % 64, (j + 1) % 64
        near = self.grid[a, b] * (1 - f) + self.grid[i1, b] * f
        far = self.grid[a, j1] * (1 - f) + self.grid[i1, j1] * f
        return np.asarray(near * (1 - g) + far * g)

    def layers(self, x: np.ndarray, y: np.ndarray, octaves: int = 4) -> np.ndarray:
        """Several of them, each finer and fainter."""
        total, weight = np.zeros(np.broadcast(x, y).shape), 0.0
        for k in range(octaves):
            total = total + self(x * 2**k + 7.3 * k, y * 2**k + 3.1 * k) / 2**k
            weight += 1 / 2**k
        return total / weight


class Relief:
    """The height of the ground: level under the line, with hills behind it."""

    def __init__(self, stage: fs.Stage, radius: float):
        self.stage, self.radius = stage, radius
        self.noise = Noise(11)
        self.clear = min(CLEAR * radius / -stage.back, 0.75)  # the ground the line needs level

    def height(self, x: np.ndarray, z: np.ndarray) -> np.ndarray:
        base = np.interp(x, self.stage.ground_x, self.stage.ground_y)
        behind = z / self.stage.back
        hills = smooth(self.clear, 1.0, behind) * (0.016 + 0.115 * self.noise.layers(x * 3.1 + 5, z * 2.6 + 9, 3) ** 1.6)
        ripples = 0.30 * self.radius * self.noise.layers(x * 13, z * 17, 2) * (1 - smooth(0, 0.4, behind))
        return np.asarray(base + hills - ripples * 0.5)


# ---------------------------------------------------------------- shapes


def _vertices(points: np.ndarray, normals: np.ndarray, data: np.ndarray | Sequence[float]) -> np.ndarray:
    """Rows of ten numbers from arrays of any same shape (…, 3), (…, 3) and (…, 4) or (4,)."""
    shape = points.shape[:-1]
    out = np.empty((*shape, VERTEX), np.float32)
    out[..., :3], out[..., 3:6], out[..., 6:] = points, normals, data
    return out


def _sheet(grid: np.ndarray) -> np.ndarray:
    """The triangles of a grid of vertices (n x m x 10)."""
    a, b, c, d = grid[:-1, :-1], grid[1:, :-1], grid[1:, 1:], grid[:-1, 1:]
    return np.stack((a, b, c, a, c, d), axis=2).reshape(-1, VERTEX)


def _flat(triangles: np.ndarray, data: np.ndarray | Sequence[float]) -> np.ndarray:
    """Triangles (n x 3 x 3) lit as flat faces."""
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    return _vertices(triangles, np.repeat(normal[:, None], 3, axis=1), data).reshape(-1, VERTEX)


_CORNERS = np.array([(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)])
_BOX = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6),
                 (0, 6, 4), (1, 5, 7), (1, 7, 3)])


def box(centre: Point, size: Sequence[float], color: str, shine: float = 0.1) -> np.ndarray:
    return _flat((_CORNERS * np.array(size) + np.array(centre))[_BOX], (*rgb(color), shine))


def beam(start: Point, end: Point, thickness: float, color: str, shine: float = 0.15) -> np.ndarray:
    """A straight bar with a square section."""
    a, b = np.array(start, float), np.array(end, float)
    way = b - a
    length = float(np.linalg.norm(way))
    way /= max(length, 1e-12)
    side = np.cross(way, (0.0, 1.0, 0.0) if abs(way[1]) < 0.9 else (1.0, 0.0, 0.0))
    side /= np.linalg.norm(side)
    frame = np.stack((way * length, side * thickness, np.cross(way, side) * thickness))
    return _flat((_CORNERS @ frame + (a + b) / 2)[_BOX], (*rgb(color), shine))


def prism(outline: np.ndarray, bottom: float, top: float, color: str, shine: float = 0.1) -> np.ndarray:
    """An outline seen from above (n x 2: x, z), from ``bottom`` to ``top``."""
    after = np.roll(outline, -1, axis=0)

    def at(points: np.ndarray, y: float) -> np.ndarray:
        return np.column_stack((points[:, 0], np.full(len(points), y), points[:, 1]))

    a, b, c, d = at(outline, bottom), at(after, bottom), at(after, top), at(outline, top)
    middle = np.repeat(outline.mean(axis=0, keepdims=True), len(outline), axis=0)
    faces = [np.stack((a, b, c), 1), np.stack((a, c, d), 1), np.stack((at(middle, top), d, c), 1),
             np.stack((at(middle, bottom), b, a), 1)]
    return _flat(np.concatenate(faces), (*rgb(color), shine))


def ribbon(points: np.ndarray, radius: np.ndarray | float, along: np.ndarray | None = None,
           inner: np.ndarray | float = 0.0) -> np.ndarray:
    """A line of ``points`` (n x 3) as a triangle strip two vertices wide, spread by the shader to face the eye."""
    way = np.gradient(points, axis=0)
    way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-12)
    if along is None:
        along = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
    data = np.zeros((len(points), 2, 4))
    data[..., 0], data[..., 1] = np.broadcast_to(radius, len(points))[:, None], along[:, None]
    data[:, 0, 2], data[:, 1, 2] = -1.0, 1.0
    data[..., 3] = np.broadcast_to(inner, len(points))[:, None]
    return _vertices(np.repeat(points[:, None], 2, axis=1), np.repeat(way[:, None], 2, axis=1), data).reshape(-1, VERTEX)


def _triangles(strip: np.ndarray) -> np.ndarray:
    """A triangle strip as separate triangles, to draw many of them at once."""
    pairs = strip.reshape(-1, 2, VERTEX)
    return _sheet(pairs)


def ring(centre: np.ndarray, way: np.ndarray, radius: float, thickness: float, color: str) -> np.ndarray:
    """A round band across the pipe."""
    side = np.cross(way, (0.0, 0.0, 1.0))
    side = side / max(float(np.linalg.norm(side)), 1e-9)
    third = np.cross(way, side)
    turn = np.linspace(0, 2 * math.pi, 25)
    tube = np.linspace(0, 2 * math.pi, 9)
    out = np.cos(turn)[:, None] * side + np.sin(turn)[:, None] * third  # from the centre of the pipe
    normal = np.cos(tube)[None, :, None] * out[:, None] + np.sin(tube)[None, :, None] * 1.0 * way
    points = centre + radius * out[:, None] + thickness * normal
    return _sheet(_vertices(points, normal, (*rgb(color), 0.6)))


# ---------------------------------------------------------------- the ground and the sea


def _ground(stage: fs.Stage, relief: Relief) -> np.ndarray:
    x = np.linspace(stage.left, stage.right, _ACROSS + 1)
    z = stage.back * np.linspace(0, 1, _DEEP + 1) ** 1.5  # finer near the line
    gx, gz = np.meshgrid(x, z, indexing="ij")
    y = relief.height(gx, gz)
    normal = np.stack((-np.gradient(y, x, axis=0), np.ones_like(gx), -np.gradient(y, z, axis=1)), axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    # the shadow of the line, where it lies
    r = relief.radius
    shadow = np.exp(-(((gz + 0.6 * r) / (1.5 * r)) ** 2)) * smooth(-r, r, gx - stage.lying[0]) * smooth(
        -r, r, stage.lying[1] - gx)
    data = np.stack((gx, y, np.full_like(gx, SAND), shadow), axis=-1)
    bed = _sheet(_vertices(np.stack((gx, y, gz), axis=-1), normal, data))

    def cut(px: np.ndarray, py: np.ndarray, pz: np.ndarray, u: np.ndarray, facing: Sequence[float]) -> np.ndarray:
        """The layers of rock below an edge of the sea bed, down to the bottom of the block."""
        low = np.full_like(py, stage.bottom)
        points = np.stack((np.stack((px, low, pz), -1), np.stack((px, py, pz), -1)), axis=1)
        rows = np.stack((np.repeat(u[:, None], 2, 1), np.repeat(py[:, None], 2, 1), np.full((len(u), 2), ROCK_LAYERS),
                         np.zeros((len(u), 2))), axis=-1)
        return _sheet(_vertices(points, np.broadcast_to(np.array(facing), points.shape), rows))

    front = cut(x, y[:, 0], np.zeros_like(x), x, (0, 0, 1))
    left = cut(np.full_like(z, stage.left), y[0], z, stage.left + z, (-1, 0, 0))
    right = cut(np.full_like(z, stage.right), y[-1], z, stage.right - z, (1, 0, 0))
    return np.concatenate((bed, front, left, right))


def _rocks(stage: fs.Stage, relief: Relief, color: str) -> np.ndarray:
    """Stones scattered behind the line."""
    phi = (1 + math.sqrt(5)) / 2
    corners = np.array([(-1, phi, 0), (1, phi, 0), (-1, -phi, 0), (1, -phi, 0), (0, -1, phi), (0, 1, phi),
                        (0, -1, -phi), (0, 1, -phi), (phi, 0, -1), (phi, 0, 1), (-phi, 0, -1), (-phi, 0, 1)])
    corners /= np.linalg.norm(corners[0])
    faces = np.array([(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2),
                      (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5),
                      (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)])
    random = np.random.default_rng(5)
    n = 64
    size = 0.0035 + 0.013 * random.random(n) ** 3
    x = stage.left + 0.02 + (stage.right - stage.left - 0.04) * random.random(n)
    near = min(CLEAR * relief.radius, -0.6 * stage.back)
    z = -near + (stage.back * 0.96 + near) * random.random(n) ** 1.3
    turn = 2 * math.pi * random.random(n)
    points = corners * (0.72 + 0.5 * random.random((n, 12, 1))) * (1.0, 0.62, 0.9) * size[:, None, None]
    c, s, zero, one = np.cos(turn), np.sin(turn), np.zeros(n), np.ones(n)
    points = points @ np.stack((c, zero, s, zero, one, zero, -s, zero, c), axis=-1).reshape(n, 3, 3)
    points += np.stack((x, relief.height(x, z) + 0.2 * size, z), axis=-1)[:, None]
    shades = np.array(rgb(color)) * (0.8 + 0.35 * random.random((n, 1)))
    data = np.column_stack((np.repeat(shades, len(faces), axis=0), np.zeros(n * len(faces))))
    return _flat(points[:, faces].reshape(-1, 3, 3), data[:, None])


def _sea(stage: fs.Stage, relief: Relief) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The far side of the sea, its two ends and its surface."""
    surface = stage.surface
    if surface is None:
        none = np.empty((0, VERTEX), np.float32)
        return none, none, none, none

    def wall(px: np.ndarray, pz: np.ndarray, u: np.ndarray, facing: Sequence[float]) -> np.ndarray:
        low = relief.height(px, pz) - 0.004
        points = np.stack((np.stack((px, low, pz), -1), np.stack((px, np.full_like(px, surface), pz), -1)), axis=1)
        rows = np.zeros((*points.shape[:2], 4))
        rows[..., 0], rows[..., 1] = u[:, None], points[..., 1]
        return _sheet(_vertices(points, np.broadcast_to(np.array(facing), points.shape), rows))

    x = np.linspace(stage.left, stage.right, _ACROSS + 1)
    z = np.linspace(0, stage.back, _DEEP + 1)
    corners = np.array([[(stage.left, surface, 0.0), (stage.left, surface, stage.back)],
                        [(stage.right, surface, 0.0), (stage.right, surface, stage.back)]])
    rows = np.zeros((2, 2, 4))
    rows[..., 0], rows[..., 1], rows[..., 2] = corners[..., 0], corners[..., 2], WAVES
    waves = _sheet(_vertices(corners, np.broadcast_to(np.array((0.0, 1.0, 0.0)), corners.shape), rows))
    return (wall(x, np.full_like(x, stage.back), x, (0, 0, 1)),
            wall(np.full_like(z, stage.left), z, stage.left + z, (1, 0, 0)),
            wall(np.full_like(z, stage.right), z, stage.right - z, (-1, 0, 0)), waves)


def _particles(stage: fs.Stage, relief: Relief) -> np.ndarray:
    """What drifts in the sea: points, with their size and brightness."""
    if stage.surface is None:
        return np.empty((0, VERTEX), np.float32)
    random = np.random.default_rng(23)
    n = 420
    x = stage.left + (stage.right - stage.left) * random.random(n)
    z = stage.back * random.random(n)
    low = relief.height(x, z)
    y = low + (stage.surface - low) * random.random(n) ** 1.4  # more of it near the bottom
    data = np.column_stack((0.5 + random.random(n) ** 3, 0.25 + 0.6 * random.random(n), np.zeros(n), np.zeros(n)))
    return _vertices(np.column_stack((x, y, z)), np.zeros((n, 3)), data)


# ---------------------------------------------------------------- what stands at the ends of the line


def _hull(cx: float, cz: float, length: float, width: float) -> np.ndarray:
    """The outline of the hull from above: square astern, round ahead."""
    turn = np.linspace(-math.pi / 2, math.pi / 2, 13)
    bow = np.column_stack((length * 0.30 + length * 0.20 * np.cos(turn), width / 2 * np.sin(turn)))
    stern = np.array(((-length * 0.47, width / 2), (-length * 0.5, width * 0.36), (-length * 0.5, -width * 0.36),
                      (-length * 0.47, -width / 2)))
    return np.concatenate((bow, stern)) * (1.0, -1.0) + (cx, cz)


def _platform(stage: fs.Stage, end: Sequence[float], radius: float, colors: SceneColors) -> list[np.ndarray]:
    """The platform the riser ends at, just behind it."""
    surface = stage.surface or 0.0
    side = 1.0 if end[0] > (stage.left + stage.right) / 2 else -1.0
    length, width = 0.30, 0.13
    cx, cz = end[0] + side * 0.05, end[2] - 1.5 * radius - width / 2
    deck = surface + 0.026
    out = [prism(_hull(cx, cz, length, width), surface - 0.024, surface + 0.004, colors.hull),
           prism(_hull(cx, cz, length, width), surface + 0.004, deck, colors.hull_side),
           prism(_hull(cx, cz, length * 0.98, width * 0.94), deck, deck + 0.003, colors.deck)]

    def stand(dx: float, dz: float, size: tuple[float, float, float], color: str) -> None:
        out.append(box((cx + side * dx, deck + 0.003 + size[1] / 2, cz + dz), size, color))

    white, amber, grey, orange = colors.modules
    stand(-0.115, 0.0, (0.032, 0.046, 0.085), white)  # living quarters, with the helideck over them
    out.append(prism(np.array([(cx - side * 0.128 + 0.026 * math.cos(a), cz + 0.026 * math.sin(a))
                               for a in np.linspace(0, 2 * math.pi, 9)[:-1]]), deck + 0.053, deck + 0.056, grey))
    stand(-0.068, 0.022, (0.034, 0.022, 0.040), grey)
    stand(-0.068, -0.026, (0.034, 0.030, 0.038), amber)
    stand(-0.020, 0.024, (0.040, 0.030, 0.036), white)
    stand(-0.020, -0.022, (0.040, 0.020, 0.040), orange)
    stand(0.030, 0.022, (0.034, 0.024, 0.040), amber)
    stand(0.030, -0.024, (0.034, 0.034, 0.036), grey)
    stand(0.076, 0.0, (0.034, 0.018, 0.076), white)
    post = np.array((cx - side * 0.044, deck, cz + width * 0.42))  # the crane
    out += [beam(post, post + (0, 0.050, 0), 0.0055, amber), box(post + (0, 0.052, 0), (0.012, 0.010, 0.012), amber),
            beam(post + (0, 0.054, 0), post + (-side * 0.075, 0.088, 0.012), 0.0036, amber)]
    foot = np.array((cx + side * 0.122, deck, cz))  # the flare
    out += [beam(foot, foot + (side * 0.030, 0.105, 0), 0.0036, orange),
            beam(foot + (-side * 0.014, 0, 0), foot + (side * 0.028, 0.098, 0), 0.0018, orange)]
    return out


def _moorings(stage: fs.Stage, relief: Relief, end: Sequence[float]) -> np.ndarray:
    """The lines that hold the platform, hanging from it to the sea bed."""
    surface = stage.surface or 0.0
    side = 1.0 if end[0] > (stage.left + stage.right) / 2 else -1.0
    cx = end[0] + side * 0.05
    out = []
    for dx, reach, deep in ((-0.14, -0.52, 0.42), (-0.12, -0.36, 0.86), (0.13, 0.10, 0.52), (0.14, 0.055, 0.90)):
        start = np.array((cx + side * dx, surface - 0.02, end[2] + stage.back * 0.12))
        x = float(np.clip(cx + side * (dx + reach), stage.left + 0.03, stage.right - 0.03))
        z = stage.back * deep
        foot = np.array((x, float(relief.height(np.array([x]), np.array([z]))[0]), z))
        t = np.linspace(0, 1, 48)[:, None]
        sag = 0.16 * np.linalg.norm(foot[:2] - start[:2]) * 4 * t * (1 - t) * (0.6, 1.0, 0.6) * (0, 1, 0)
        out.append(_triangles(ribbon(start + (foot - start) * t - sag * (abs(reach) > 0.2), 0.0009)))
    return np.concatenate(out)


def _wellhead(stage: fs.Stage, head: Sequence[float], radius: float, colors: SceneColors) -> list[np.ndarray]:
    """The frame of the wet Christmas tree, around the bend from the well to the line."""
    r = radius
    ground = float(np.interp(head[0], stage.ground_x, stage.ground_y))
    x0, x1, y0, y1 = head[0] - 2.4 * r, head[0] + 2.4 * r, ground - 0.4 * r, ground + 4.4 * r
    z0, z1 = -2.4 * r, 2.4 * r
    bar = 0.24 * r
    corners = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    edges = [(a, b) for i, a in enumerate(corners) for b in corners[i + 1:] if sum(p != q for p, q in zip(a, b)) == 1]
    return [beam(a, b, bar, colors.frame) for a, b in edges]


# ---------------------------------------------------------------- the pipe


def _joints(drawing: fs.Drawing, outside: np.ndarray, color: str) -> np.ndarray:
    """The rings of the line out of the well."""
    total = float(drawing.along[-1])
    spacing = max(RING_SPACING * float(drawing.radius.mean()), total / MOST_RINGS)
    points = np.column_stack((drawing.x, drawing.y, drawing.z))
    way = np.gradient(points, axis=0)
    out = []
    for a in np.arange(spacing, total, spacing):
        i = int(np.searchsorted(drawing.along, a))
        if i < len(points) and outside[i]:
            unit = way[i] / max(float(np.linalg.norm(way[i])), 1e-12)
            r = float(drawing.radius[i])
            out.append(ring(points[i], unit, 1.13 * r, 0.10 * r, color))
    return np.concatenate(out) if out else np.empty((0, VERTEX), np.float32)


def build(drawing: fs.Drawing, stage: fs.Stage, colors: SceneColors) -> Scenery:
    """Everything the scene of ``drawing`` is made of."""
    layout = drawing.layout
    radius = float(drawing.radius.max())
    relief = Relief(stage, radius)
    points = np.column_stack((drawing.x, drawing.y, drawing.z))
    well = drawing.between(layout.well)
    none = np.empty((0, VERTEX), np.float32)
    head = unit = ropes = casing = annulus = none
    if layout.well is not None and layout.outside is not None:
        head = np.concatenate(_wellhead(stage, drawing.at(layout.well[0] if layout.top_first else layout.well[1]),
                                        radius, colors))
    if stage.surface is not None and layout.riser is not None:
        end = drawing.at(layout.s[0] if layout.top_first else layout.length)
        unit, ropes = np.concatenate(_platform(stage, end, radius, colors)), _moorings(stage, relief, end)
    inside, inner, outer = drawing.around()
    if well.sum() > 1:
        hole = np.where(inside, CEMENT * outer, CASING * drawing.radius)
        casing = ribbon(points[well], hole[well], drawing.along[well])
    if inside.sum() > 1:
        annulus = ribbon(points[inside], outer[inside], drawing.along[inside], (inner / outer)[inside])
    water, left, right, waves = _sea(stage, relief)
    return Scenery(_ground(stage, relief), _rocks(stage, relief, colors.rock), head, unit, water, left, right, waves,
                   _joints(drawing, ~well, colors.ring), _particles(stage, relief), ropes,
                   ribbon(points, drawing.radius, drawing.along), casing, annulus, _collars(drawing, points))


def _collars(drawing: fs.Drawing, points: np.ndarray) -> np.ndarray:
    """What joins two diameters of the pipe, over the cone between them."""
    out = []
    for s in drawing.layout.changes:
        middle = float(np.interp(s, drawing.s, drawing.along))
        half = 0.6 * float(np.interp(s, drawing.s, drawing.radius))
        a = np.linspace(max(middle - half, 0.0), min(middle + half, float(drawing.along[-1])), 7)
        at = np.column_stack([np.interp(a, drawing.along, points[:, k]) for k in range(3)])
        out.append(_triangles(ribbon(at, COLLAR * np.interp(a, drawing.along, drawing.radius), a)))
    return np.concatenate(out) if out else np.empty((0, VERTEX), np.float32)
