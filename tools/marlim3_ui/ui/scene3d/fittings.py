"""The equipment of the line and the gas in the annulus as triangles, for both drawings of the 3D view (no Qt).

The vertices are those of ``scenery``. What ``solids`` gives stands on the line and is lit; the rest is flat, faces the
eye and is painted in the order it comes (a shine under 0 says so):

* ``gas_marks``: darts that go along the annulus as the gas does, farther apart where it is faster, and none where it
  stands still;
* ``gas_lift``: a calibrated gas-lift valve is a pocket on the side of the tubing, cut open. Open, it is blue, its plug
  is up and the gas is seen going through the port and up the tubing as bubbles. Closed, it is dark, with its plug
  across the port and no gas. An orifice and a Venturi have no plug: they are only a passage through a small block on
  the wall of the tubing, straight or with a throat, in the same colours, with a bar across it when no gas passes.

* ``pigs``: each pig on its way, a body with two cups that fills the pipe and points to where it goes.

The other valves are two cones that meet, as on a flow diagram: green when open, red when closed and the orange of
Marlim 3 in between. Everything is a few radii of the pipe large, whatever its true size, and never less than some
pixels in what faces the eye.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ...core import fittings as ft
from ...core import flow_scene as fs
from ...core.pigs import MOVING
from ..design.flow import SceneColors
from .scenery import VERTEX, beam, rgb

FLAT = -1.0  # the shine of what is not lit
VIVID = 2.0  # added to the shine of a colour that says what a piece of equipment does: the light changes it less
AT_HEAD = 3.2  # radii from the wellhead to its valve, on the line that leaves the well
ASIDE = 10.0  # radii: the farthest a piece of equipment is drawn from its place, not to cover another
LONG, _LONG = 6.4, ("bcs", "multibcs")  # radii: an electrical submersible pump
#: half the length, in radii, of what cannot stand over another
_HALF = {ft.VALVE: 1.9, ft.PUMP: 1.8, ft.SOURCE: 1.0, ft.HEATER: 2.1, ft.PIG: 1.4}
LEAST = 5.0  # pixels: the least radius a gas-lift valve is drawn for
DART = 2.4  # pixels: half the least width of a dart
JET = 5  # darts and bubbles on their way through an open valve
_NONE = np.empty((0, VERTEX), np.float32)
#: the axis and the radius of a body turned around the line, in radii of the pipe
_CONES = ((-1.9, 0.0), (-1.9, 1.75), (-1.55, 1.75), (0.0, 0.95), (1.55, 1.75), (1.9, 1.75), (1.9, 0.0))
_SLEEVE = ((-1.0, 0.0), (-1.0, 1.1), (-0.93, 1.34), (0.93, 1.34), (1.0, 1.1), (1.0, 0.0))  # its length is another


def colour(fitting: ft.Fitting, state: ft.State, colors: SceneColors) -> str:
    """The colour that tells what ``fitting`` does: in the picture, in its label and in the list."""
    if fitting.kind == ft.GAS_LIFT:
        return _lift_colour(state, colors)
    if fitting.kind == ft.TRAVELLER:
        return colors.pig if state.word == MOVING else colors.off
    return {ft.OPEN: colors.open, ft.PARTIAL: colors.partial, ft.CLOSED: colors.closed, ft.ON: colors.lift,
            ft.OFF: colors.off, ft.UNKNOWN: colors.unknown}.get(state.word, colors.steel)


@dataclass(frozen=True)
class _Place:
    """A place of the line: its centre, the way of the flow, the way out of it in the plane of the line (up, or to the
    left of an upright pipe) and the radius of the pipe."""

    at: np.ndarray
    way: np.ndarray
    out: np.ndarray
    radius: float

    @classmethod
    def of(cls, drawing: fs.Drawing, s: float) -> _Place:
        i = int(np.clip(np.searchsorted(drawing.s, s), 1, len(drawing.s) - 1))
        way = np.array((drawing.x[i] - drawing.x[i - 1], drawing.y[i] - drawing.y[i - 1], 0.0))
        way /= max(float(np.linalg.norm(way)), 1e-12)
        out = np.array((-way[1], way[0], 0.0))
        if out[1] < -0.05 or (abs(out[1]) <= 0.05 and out[0] > 0):
            out = -out
        return cls(np.array(drawing.at(s)), way, out, float(np.interp(s, drawing.s, drawing.radius)))

    def turned(self, out: np.ndarray, at: np.ndarray, radius: float) -> _Place:
        """A pipe that goes ``out`` from ``at``."""
        return _Place(at, out, self.way, radius)

    def on(self, along: float, out: float = 0.0) -> np.ndarray:
        """A point some radii along the line and out of its axis."""
        return np.asarray(self.at + self.radius * (along * self.way + out * self.out))


def _lathe(place: _Place, profile: Sequence[tuple[float, float]], color: str, shine: float = 0.5) -> np.ndarray:
    """A body turned around the line at ``place``: its outline as (along, from the axis), in radii."""
    turn = np.linspace(0, 2 * math.pi, 25)
    third = np.cross(place.way, place.out)
    around = np.cos(turn)[:, None] * place.out + np.sin(turn)[:, None] * third
    parts = []
    fine = [profile[0]]
    for (a0, r0), (a1, r1) in zip(profile, profile[1:]):  # short, for the simple drawing to sort them by distance
        n = max(math.ceil(abs(a1 - a0) / 0.6), 1)
        fine += [(a0 + (a1 - a0) * k / n, r0 + (r1 - r0) * k / n) for k in range(1, n + 1)]
    for (a0, r0), (a1, r1) in zip(fine, fine[1:]):
        size = max(math.hypot(a1 - a0, r1 - r0), 1e-9)
        normal = around * ((a1 - a0) / size) - place.way * ((r1 - r0) / size)
        rings = [place.at + place.radius * (a * place.way + r * around) for a, r in ((a0, r0), (a1, r1))]
        grid = np.empty((2, len(turn), VERTEX), np.float32)
        for k in range(2):
            grid[k, :, :3], grid[k, :, 3:6], grid[k, :, 6:] = rings[k], normal, (*rgb(color), shine)
        a, b, c, d = grid[0, :-1], grid[1, :-1], grid[1, 1:], grid[0, 1:]
        parts.append(np.stack((a, b, c, a, c, d), axis=1).reshape(-1, VERTEX))
    return np.concatenate(parts)


# ---------------------------------------------------------------- what stands on the line


def _valve(place: _Place, state: ft.State, color: str, colors: SceneColors) -> list[np.ndarray]:
    """Two cones that meet, a stem as far out as the valve is open, and its wheel."""
    lift = 1.9 + 0.9 * (state.opening if state.opening is not None else 0.5)
    r = place.radius
    stem = place.turned(place.out, place.on(0.0, lift + 0.5), r)
    return [_lathe(place, _CONES, color, VIVID + 0.3),
            beam(place.on(0, 0.8), place.on(0, lift + 0.5), 0.42 * r, colors.steel, 0.4),
            _lathe(stem, ((-0.14, 0.0), (-0.14, 1.05), (0.14, 1.05), (0.14, 0.0)), color, VIVID + 0.3)]


def _pump(place: _Place, long: float, color: str, colors: SceneColors) -> list[np.ndarray]:
    """A steel body with a ring for each group of stages, in the colour that says whether it runs."""
    sleeve = [(a * long / 2, r) for a, r in _SLEEVE]
    out = [_lathe(place, sleeve, colors.steel)]
    for a in np.linspace(-0.36 * long, 0.36 * long, max(round(long / 1.5), 2)):
        out.append(_lathe(place, ((a - 0.24, 1.3), (a - 0.24, 1.5), (a + 0.24, 1.5), (a + 0.24, 1.3)), color, VIVID + 0.3))
    return out


def _nozzle(place: _Place, color: str, colors: SceneColors, inward: bool) -> list[np.ndarray]:
    """An arrow into the pipe (or out of it) at the end of a short branch."""
    branch = place.turned(-place.out, place.on(0, 1.0), place.radius)
    tip, base = (0.0, -1.5) if inward else (-1.7, -0.2)
    return [_lathe(branch, ((-3.6, 0.0), (-3.6, 0.42), (-0.6, 0.42), (-0.6, 0.0)), colors.steel),
            _lathe(branch, ((base, 0.0), (base, 0.95), (tip, 0.05)), color, VIVID + 0.2)]


def _inflow(drawing: fs.Drawing, place: _Place, state: ft.State, color: str, flow: str) -> list[np.ndarray]:
    """The perforations, out into the rock on both sides, and the control valve of the zone if it has one."""
    here = [float(np.dot(end - place.at, place.way)) / place.radius
            for end in (np.array(drawing.at(s)) for s in (drawing.s[0], drawing.s[-1]))]  # the ends of the line
    middle = min(max(0.0, here[0] + 1.3), here[1] - 1.3)
    out = []
    for side in (-1.0, 1.0):
        for along in (-1.0, 0.0, 1.0):
            hole = place.turned(side * place.out, place.on(middle + along), place.radius)
            out.append(_lathe(hole, ((0.9, 0.22), (1.8, 0.17), (3.3, 0.0)), flow, 0.1))
    if state.word:
        out.append(_lathe(place, ((-0.6, 1.0), (-0.6, 1.4), (0.6, 1.4), (0.6, 1.0)), color, VIVID + 0.3))
    return out


def _separator(place: _Place, colors: SceneColors) -> list[np.ndarray]:
    """A drum lying past the end of the line."""
    r = place.radius
    drum = _Place(place.on(5.2), np.array((1.0, 0.0, 0.0)), np.array((0.0, 1.0, 0.0)), r)
    ends = [(-3.2 + 1.0 * (1 - math.cos(t)), 1.6 * math.sin(t)) for t in np.linspace(0, math.pi / 2, 6)]
    outline = [*ends, *((-a, b) for a, b in reversed(ends))]
    return [beam(place.at, place.on(4.4), 0.9 * r, colors.steel, 0.4), _lathe(drum, outline, colors.steel)]


def _pig(place: _Place, colors: SceneColors, launcher: bool) -> list[np.ndarray]:
    """The trap a pig leaves from, or gets to: a sleeve with a door on the side it goes to."""
    side = 1.0 if launcher else -1.0
    return [_lathe(place, [(1.4 * a, 1.04 * b) for a, b in _SLEEVE], colors.steel),
            _lathe(place, ((side * 0.5 - 0.25, 1.35), (side * 0.5 - 0.25, 1.65), (side * 0.5 + 0.25, 1.65),
                           (side * 0.5 + 0.25, 1.35)), colors.frame)]


def solids(drawing: fs.Drawing, work: ft.Work, colors: SceneColors, flow_colors: tuple[str, str]) -> np.ndarray:
    """The equipment on the line, but for the gas-lift valves. ``flow_colors``: of the liquid and of the gas."""
    liquid, gas = flow_colors
    out: list[np.ndarray] = []
    for (fitting, state), at in zip(work.fittings, positions(drawing, work)):
        if fitting.s is None or fitting.kind in (ft.GAS_LIFT, ft.TRAVELLER):
            continue
        place, color = _Place.of(drawing, fitting.s if at is None else at), colour(fitting, state, colors)
        if fitting.beside:
            out += _beside(drawing, place, state, color, colors)
        elif fitting.kind == ft.VALVE:
            out += _valve(place, state, color, colors)
        elif fitting.kind == ft.PUMP:
            out += _pump(place, LONG if fitting.key in _LONG else 2 * _HALF[ft.PUMP], color, colors)
        elif fitting.kind == ft.SOURCE:
            fluid = gas if fitting.key == "fonteGas" else liquid
            out += _nozzle(place, colors.off if state.word == ft.OFF else fluid, colors, (state.value or 0.0) >= 0)
        elif fitting.kind == ft.INFLOW:
            out += _inflow(drawing, place, state, color, liquid)
        elif fitting.kind == ft.HEATER:
            heat = colors.heat if state.word == ft.ON else colors.off
            out += [_lathe(place, ((a - 0.2, 1.0), (a - 0.2, 1.5), (a + 0.2, 1.5), (a + 0.2, 1.0)), heat, VIVID + 0.2)
                    for a in (-1.8, -0.9, 0.0, 0.9, 1.8)]
        elif fitting.kind == ft.SEPARATOR:
            out += _separator(place, colors)
        elif fitting.kind == ft.PIG:
            out += _pig(place, colors, fitting.role == "launcher")
    return np.concatenate(out) if out else _NONE


def positions(drawing: fs.Drawing, work: ft.Work) -> list[float | None]:
    """The measured length each piece of equipment is drawn at; ``None``: it is not on the line. Those too near one
    another to be told apart are set a few radii aside, and a valve at the bend of the wellhead goes past it."""
    layout, items = drawing.layout, work.fittings
    head = None if layout.well is None else layout.well[0] if layout.top_first else layout.well[1]
    out = [None if fitting.beside else fitting.s for fitting, _state in items]
    first, last = float(drawing.along[0]), float(drawing.along[-1])
    row: list[tuple[float, float, float, int]] = []  # where it should be, the radius there, half its length, which
    for i, (fitting, _state) in enumerate(items):
        s, half = out[i], _HALF.get(fitting.kind)
        if s is None or half is None:
            continue
        radius, at = float(np.interp(s, drawing.s, drawing.radius)), float(np.interp(s, drawing.s, drawing.along))
        if fitting.kind == ft.VALVE and head is not None and abs(s - head) <= 1e-6 * layout.length:
            at += AT_HEAD * radius * (-1.0 if layout.top_first else 1.0)
        row.append((min(max(at, first), last), radius, half if fitting.key not in _LONG else LONG / 2, i))
    row.sort()
    at_ = [item[0] for item in row]
    for k in range(1, len(row)):  # each past the one before, then all back from the end of the line
        at_[k] = max(at_[k], at_[k - 1] + (row[k - 1][2] + row[k][2] + 0.3) * row[k][1])
    limit = last
    for k in range(len(row) - 1, -1, -1):
        at_[k] = min(at_[k], limit)
        limit = at_[k] - (row[k][2] + (row[k - 1][2] if k else 0.0) + 0.3) * row[k][1]
    for (wanted, radius, _half, i), at in zip(row, at_):
        moved = min(max(at, wanted - ASIDE * radius, first), wanted + ASIDE * radius)
        out[i] = float(np.interp(moved, drawing.along, drawing.s)) if moved != wanted or items[i][0].kind == ft.VALVE \
            else out[i]
    return out


def anchors(drawing: fs.Drawing, work: ft.Work) -> list[tuple[float, float, float] | None]:
    """Where each piece of equipment is drawn; ``None``: it is not."""
    out: list[tuple[float, float, float] | None] = []
    for (fitting, _state), s in zip(work.fittings, positions(drawing, work)):
        if fitting.beside and fitting.s is not None:
            x, y, z = _branch(drawing, float(np.interp(fitting.s, drawing.s, drawing.radius)))
            out.append((float(x), float(y), float(z)))
        else:
            out.append(None if s is None else drawing.at(s))
    return out


def _branch(drawing: fs.Drawing, radius: float) -> np.ndarray:
    """The centre of the valve of the gas line, beside the top of the annulus."""
    _inside, _inner, outer = drawing.around()
    ring = drawing.layout.annulus
    top = ring[0].start if drawing.layout.top_first else ring[-1].end
    away = float(np.interp(top, drawing.s, outer)) + 2.6 * radius
    return np.array(drawing.at(top)) + np.array((-away, 0.9 * radius, 0.0))


def _beside(drawing: fs.Drawing, head: _Place, state: ft.State, color: str, colors: SceneColors) -> list[np.ndarray]:
    """The valve of the gas line on a short branch, into the top of the annulus beside the wellhead."""
    centre = _branch(drawing, head.radius)
    valve = _Place(centre, np.array((1.0, 0.0, 0.0)), np.array((0.0, 1.0, 0.0)), 0.75 * head.radius)
    end = np.array((float(head.at[0]), centre[1], 0.0))
    return [beam(centre - (3.2 * valve.radius, 0, 0), end, 0.8 * head.radius, colors.steel, 0.4),
            *_valve(valve, state, color, colors)]


# ---------------------------------------------------------------- what faces the eye


@dataclass(frozen=True)
class _Sheet:
    """A plane that faces the eye at a place of the line: across it (to the right of the well) and along it."""

    at: np.ndarray
    across: np.ndarray
    way: np.ndarray
    near: np.ndarray

    @classmethod
    def of(cls, at: np.ndarray, way: np.ndarray, eye: np.ndarray) -> _Sheet:
        way = way / max(float(np.linalg.norm(way)), 1e-12)
        near = eye - at
        near = near - way * float(near @ way)
        near /= max(float(np.linalg.norm(near)), 1e-12)
        across = np.cross(way, near)
        return cls(at, across, way, near)

    def fill(self, outline: Sequence[tuple[float, float]] | np.ndarray, color: str, size: float = 1.0) -> np.ndarray:
        """A convex outline of points (across, along)."""
        points = np.asarray(outline, float) * size
        at = self.at + points[:, :1] * self.across + points[:, 1:] * self.way
        out = np.empty((len(at) - 2, 3, VERTEX), np.float32)
        out[:, 0, :3], out[:, 1, :3], out[:, 2, :3] = at[0], at[1:-1], at[2:]
        out[..., 3:6], out[..., 6:] = self.near, (*rgb(color), FLAT)
        return out.reshape(-1, VERTEX)


def _dart(sheet: _Sheet, at: tuple[float, float], way: tuple[float, float], half: float, long: float, color: str,
          edge: str, rim: float) -> list[np.ndarray]:
    """An arrow head with a notch, around ``at`` and to ``way`` (across, along), with a dark rim."""
    w = np.array(way) / max(math.hypot(*way), 1e-12)
    side = np.array((-w[1], w[0]))
    out = []
    for grow, shade in ((rim, edge), (0.0, color)):
        tip, tail, notch = w * (long / 2 + 1.6 * grow), -w * (long / 2 + 0.6 * grow), -w * (0.18 * long + 0.4 * grow)
        for k in (-1.0, 1.0):
            wing = tail + side * k * (half + grow)
            out.append(sheet.fill(np.array(at) + np.array((tip, wing, notch)), shade))
    return out


def _disc(at: tuple[float, float], radius: float) -> np.ndarray:
    turn = np.linspace(0, 2 * math.pi, 17)[:-1]
    return np.column_stack((at[0] + radius * np.cos(turn), at[1] + radius * np.sin(turn)))


def gas_marks(drawing: fs.Drawing, gas: ft.Lifting | None, shift: float, eye: np.ndarray, pixel: float,
              colors: SceneColors) -> np.ndarray:
    """The darts of the gas in the annulus, on both sides of the tubing, once it has moved ``shift`` marks. ``pixel``
    is the size of one at the distance of 1."""
    if gas is None or not gas.speed.any():
        return _NONE
    points = np.column_stack((drawing.x, drawing.y, drawing.z))
    _inside, inner, outer = drawing.around()
    ways = np.gradient(points, axis=0)
    middle = np.array([np.interp(gas.along[len(gas.along) // 2], drawing.along, points[:, k]) for k in range(3)])
    dot = pixel * float(np.linalg.norm(eye - middle))
    apart = float(gas.along[-1] - gas.along[0]) / max(float(gas.phase[-1]), 1e-9)
    every = 2 ** max(0, math.ceil(math.log2(max(9 * DART * dot / max(apart, 1e-12), 1e-9))))  # far away: some of them
    out: list[np.ndarray] = []
    for sign in (-1.0, 1.0):  # against the production, and with it
        first = math.ceil((-sign * shift) / every) * every
        marks = np.arange(first, gas.phase[-1] - sign * shift + 1e-9, every) + sign * shift
        for phase in marks[(marks >= 0) & (marks <= gas.phase[-1])]:
            a = float(np.interp(phase, gas.phase, gas.along))
            speed = float(np.interp(a, gas.along, gas.speed))
            if speed * sign <= 0:
                continue
            at, way = (np.array([np.interp(a, drawing.along, v[:, k]) for k in range(3)]) for v in (points, ways))
            low, high = (float(np.interp(a, drawing.along, v)) for v in (inner, outer))
            half = max(0.40 * (high - low), DART * dot) * (0.7 + 0.3 * min(abs(speed), 1.0))
            sheet = _Sheet.of(at, way, eye)
            for side in (-1.0, 1.0):
                out += _dart(sheet, (side * (low + high) / 2, 0.0), (0.0, sign), half, 3.4 * half, colors.lift,
                             colors.lift_edge, max(0.10 * half, 0.6 * dot))
    return np.concatenate(out) if out else _NONE


def gas_lift(drawing: fs.Drawing, work: ft.Work, shift: float, eye: np.ndarray, pixel: float, colors: SceneColors
             ) -> np.ndarray:
    """The gas-lift valves, each cut open on the side of the tubing, and the gas that goes through the open ones."""
    out: list[np.ndarray] = []
    down = -1.0 if drawing.layout.top_first else 1.0  # the side the gas comes from, along the line
    _inside, _inner, outer = drawing.around()
    for fitting, state in work.fittings:
        if fitting.kind != ft.GAS_LIFT or fitting.s is None:
            continue
        place = _Place.of(drawing, fitting.s)
        size = max(place.radius, LEAST * pixel * float(np.linalg.norm(eye - place.at)))
        sheet, wall, casing = _Sheet.of(place.at, place.way, eye), place.radius / size, float(
            np.interp(fitting.s, drawing.s, outer)) / size
        if fitting.raw.get("tipoValvula") == ft.CALIBRATED:
            out += _pocket(sheet, size, wall, max(casing, wall + 1.1), state, down, shift, colors)
        else:
            out += _passage(sheet, size, wall, min(max(0.6 * (casing - wall), 0.5), 0.8), state,
                            fitting.raw.get("tipoValvula") == ft.VENTURI, down, shift, colors)
    return np.concatenate(out) if out else _NONE


def pigs(drawing: fs.Drawing, work: ft.Work, eye: np.ndarray, pixel: float, colors: SceneColors) -> np.ndarray:
    """The pigs on their way: a nose, a body and two cups that lean back on the wall of the pipe."""
    out: list[np.ndarray] = []
    for fitting, state in work.fittings:
        if fitting.kind != ft.TRAVELLER or state.word != MOVING or fitting.s is None:
            continue
        place = _Place.of(drawing, fitting.s)
        size = max(place.radius, LEAST * pixel * float(np.linalg.norm(eye - place.at)))
        sheet, way = _Sheet.of(place.at, place.way, eye), 1.0 if fitting.raw.get("ahead", True) else -1.0
        for grow, color in ((0.13, colors.lift_edge), (0.0, colors.pig)):
            shapes = [[(-0.42 - grow, -1.5 - grow), (0.42 + grow, -1.5 - grow), (0.42 + grow, 1.3), (0.0, 1.95 + 1.5 * grow),
                       (-0.42 - grow, 1.3)]]
            shapes += [[(-0.95 - grow, at - 0.38 - grow), (0.95 + grow, at - 0.38 - grow), (0.95 + grow, at),
                        (0.42, at + 0.42 + grow), (-0.42, at + 0.42 + grow), (-0.95 - grow, at)] for at in (-0.95, 0.55)]
            out += [sheet.fill([(u, way * v) for u, v in shape], color, size) for shape in shapes]
    return np.concatenate(out) if out else _NONE


def _pocket(sheet: _Sheet, size: float, wall: float, reach: float, state: ft.State, down: float, shift: float,
            colors: SceneColors) -> list[np.ndarray]:
    """One valve. Lengths are in ``size``: the tubing ends at ``wall`` and the pocket at ``reach``."""
    is_open = state.word == ft.OPEN
    body = _lift_colour(state, colors)
    middle, port = (wall + reach) / 2, 0.30
    out: list[np.ndarray] = []

    def fill(outline: Sequence[tuple[float, float]] | np.ndarray, color: str) -> None:
        points = np.asarray(outline, float)
        out.append(sheet.fill(points, color, size))

    def slab(u0: float, u1: float, v0: float, v1: float, cut: float = 0.0) -> list[tuple[float, float]]:
        return [(u0 + cut, v0), (u1 - cut, v0), (u1, v0 + cut), (u1, v1 - cut), (u1 - cut, v1), (u0 + cut, v1),
                (u0, v1 - cut), (u0, v0 + cut)]

    casing = reach + 0.75
    fill(slab(wall - 0.10, casing + 0.12, -2.95, 2.95, 0.62), colors.lift_edge)  # the annulus, wider here
    fill(slab(wall, casing, -2.80, 2.80, 0.55), colors.annulus)
    fill(slab(wall - 0.22, reach + 0.14, -1.94, 1.94, 0.30), colors.lift_edge)
    fill(slab(wall - 0.10, reach + 0.02, -1.80, 1.80, 0.26), body)
    hole = colors.port if is_open else colors.lift_edge
    fill(slab(wall - 0.24, reach + 0.16, -port, port), hole)  # the port, from the annulus into the tubing
    fill(slab(middle - 0.30, middle + 0.30, -port, 1.45, 0.05), hole)  # the bore of the plug
    seat = 0.86 if is_open else 0.0
    fill(slab(middle - 0.12, middle + 0.12, seat, 1.45), colors.steel)
    fill(_disc((middle, seat), 0.36), colors.lift_edge)
    fill(_disc((middle, seat), 0.27), colors.steel if state.word != ft.UNKNOWN else colors.unknown)
    if not is_open:
        return out
    return out + _jet(sheet, size, wall, reach, reach + 0.40, down, shift, colors)


def _passage(sheet: _Sheet, size: float, wall: float, wide: float, state: ft.State, venturi: bool, down: float,
             shift: float, colors: SceneColors) -> list[np.ndarray]:
    """An orifice or a Venturi: a block ``wide`` on the wall of the tubing, above and below its passage."""
    is_open, body = state.word == ft.OPEN, _lift_colour(state, colors)
    left, right = wall - 0.14, wall + wide
    middle, mouth, throat = (left + right) / 2, 0.72 if venturi else 0.22, 0.13 if venturi else 0.22
    out = [sheet.fill([(left - 0.10, -1.2), (right + 0.10, -1.2), (right + 0.10, 1.2), (left - 0.10, 1.2)],
                      colors.lift_edge, size),
           sheet.fill([(left - 0.10, -mouth), (right + 0.10, -mouth), (right + 0.10, mouth), (left - 0.10, mouth)],
                      colors.port if is_open else colors.lift_edge, size)]
    for side in (-1.0, 1.0):
        for grow, color in ((0.09, colors.lift_edge), (0.0, body)):
            out.append(sheet.fill([(left - grow, side * (mouth - grow)), (middle, side * (throat - grow)),
                                   (right + grow, side * (mouth - grow)), (right + grow, side * (1.10 + grow)),
                                   (left - grow, side * (1.10 + grow))], color, size))
    if is_open:
        return out + _jet(sheet, size, wall, right, right + 0.12, down, shift, colors, 0.7)
    out.append(sheet.fill([(middle - 0.09, -0.42), (middle + 0.09, -0.42), (middle + 0.09, 0.42), (middle - 0.09, 0.42)],
                          colors.steel if state.word == ft.CLOSED else colors.unknown, size))
    return out


def _jet(sheet: _Sheet, size: float, wall: float, reach: float, outside: float, down: float, shift: float,
         colors: SceneColors, small: float = 1.0) -> list[np.ndarray]:
    """The gas: down the annulus at ``outside``, in through the valve from ``reach`` to ``wall``, and up the tubing."""
    out: list[np.ndarray] = []
    way = np.array([(outside, 2.4 * down * small), (outside, 0.45 * down), (reach, 0.0), (wall, 0.0), (0.35 * wall, 0.7),
                    (0.05 * wall, 2.4), (0.0, 5.0)])
    along = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(way, axis=0).T))))
    enters = float(along[3])
    for k in range(JET):
        at = (k + shift % 1.0) / JET * float(along[-1])
        u, v = (float(np.interp(at, along, way[:, j])) for j in range(2))
        if at < enters:
            thin = small if at < along[1] else small**3  # the passage of an orifice is to be seen around it
            ahead = [float(np.interp(at + 0.2, along, way[:, j])) for j in range(2)]
            out += _dart(sheet, (u * size, v * size), (ahead[0] - u, ahead[1] - v), 0.30 * size * thin,
                         0.85 * size * thin, colors.lift, colors.lift_edge, 0.07 * size)
        else:
            gone = (at - enters) / (float(along[-1]) - enters)
            grown = small * min(0.42 * wall, 0.42) * math.sin(math.pi * min(0.25 + 0.75 * gone, 1.0)) ** 0.5
            for radius, color in ((grown + 0.07, colors.lift_edge), (grown, colors.lift), (0.55 * grown, colors.port)):
                if grown > 0.03:
                    out.append(sheet.fill(_disc((u, v), radius), color, size))
    return out


def _lift_colour(state: ft.State, colors: SceneColors) -> str:
    return {ft.OPEN: colors.lift, ft.CLOSED: colors.lift_shut}.get(state.word, colors.unknown)
