"""Where each pig is at an instant, for Resultados › 3D (no Qt).

The engine moves a pig with the flow, but writes no position. It is worked out here as the engine does it: from the
launcher, at the time of the launch, at the velocity of the mixture where the pig is (the superficial velocities of the
gas and the liquid together), until the receiver. The velocities are those of the recorded profiles, in a straight
line from one instant to the next, so the position is an **estimate**, as good as the profiles are frequent while the
pig travels. A pig with a gap (``folgaArea``) lets some fluid by, which is not in the results: it goes a little slower
than this.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from . import fittings as ft
from . import flow_scene as fs
from .model import finite

STEPS = 40  # of the way between two instants of the profiles, at least
REACH = 0.25  # of a cell: the farthest the pig goes in a step
MOST = 20000  # steps between two instants
WAITING, MOVING, ARRIVED = "waiting", "moving", "arrived"


@dataclass(frozen=True)
class Trip:
    """A pig of the model and its way along the line."""

    pointer: str
    number: int  # from 1, in the order of the launches
    launch: float  # s
    start: float  # m, of the launcher and the receiver
    end: float
    times: tuple[float, ...]  # from the launch to the arrival, or to the last instant
    places: tuple[float, ...]  # m
    arrived: bool
    leaks: bool = False  # it has a gap: some of the flow goes by
    gap: float = 0.0  # s: the longest time without a profile while it travels

    def at(self, time: float) -> tuple[str, float]:
        """What it does at ``time``, and where it is."""
        if time < self.launch:
            return WAITING, self.start
        if self.arrived and time >= self.times[-1]:
            return ARRIVED, self.end
        return MOVING, float(np.interp(time, self.times, self.places))


def travelling(found: Sequence[Trip], time: float) -> tuple[tuple[ft.Fitting, ft.State], ...]:
    """Each pig at ``time``, as a piece of equipment that is where the pig is."""
    out = []
    for trip in found:
        word, s = trip.at(time)
        out.append((ft.Fitting("pig", trip.pointer, ft.TRAVELLER, {"ahead": trip.end >= trip.start}, s,
                               role="traveller"), ft.State(word, value=s if word == MOVING else None, unit="m")))
    return tuple(out)


@dataclass(frozen=True)
class _Speeds:
    """The velocity of the mixture along the line at an instant."""

    time: float
    start: np.ndarray
    velocity: np.ndarray

    def at(self, s: float) -> float:
        return float(np.interp(s, self.start, self.velocity))


def _speeds(flow: fs.Flow) -> _Speeds | None:
    if flow.gas is None or flow.liquid is None:
        return None
    velocity = np.array(flow.gas) + np.array(flow.liquid)
    known = np.isfinite(velocity)
    return _Speeds(flow.time, np.array(flow.start)[known], velocity[known]) if known.any() else None


def launched(fittings: Sequence[ft.Fitting]) -> list[tuple[ft.Fitting, float]]:
    """The launcher of each pig and where its receiver is, in the order they leave."""
    ends = {f.pointer: f.s for f in fittings if f.kind == ft.PIG and f.role == "receiver" and f.s is not None}
    out = [(f, ends[f.pointer]) for f in fittings if f.kind == ft.PIG and f.role == "launcher" and f.s is not None
           and f.pointer in ends and finite(f.raw.get("tempo"))]
    return sorted(out, key=lambda item: float(item[0].raw["tempo"]))


def trips(fittings: Sequence[ft.Fitting], flows: Sequence[fs.Flow]) -> tuple[Trip, ...]:
    """The way of each pig of the model through ``flows``, every instant of the run in order."""
    pigs = launched(fittings)
    speeds = [v for v in map(_speeds, flows) if v is not None] if pigs else []
    out = []
    for number, (launcher, end) in enumerate(pigs, 1):
        launch, start = float(launcher.raw["tempo"]), launcher.s
        if start is None or not speeds or launch > speeds[-1].time:
            continue
        gap = launcher.raw.get("folgaArea")
        times, places, longest = _travel(speeds, launch, start, end)
        out.append(Trip(launcher.pointer, number, launch, start, end, times, places, places[-1] == end,
                        finite(gap) and float(gap) > 0, longest))
    return tuple(out)


def _travel(speeds: Sequence[_Speeds], launch: float, start: float, end: float
            ) -> tuple[tuple[float, ...], tuple[float, ...], float]:
    """The times and the places, and the longest time between two profiles meanwhile."""
    ahead = 1.0 if end >= start else -1.0
    first, last = float(speeds[0].start[0]), float(speeds[0].start[-1])
    cell = (last - first) / max(len(speeds[0].start) - 1, 1)
    time, s, longest = launch, start, 0.0
    times, places = [time], [s]
    if launch < speeds[0].time:  # nothing recorded before: as in the first profile
        speeds = [_Speeds(launch, speeds[0].start, speeds[0].velocity), *speeds]
    for before, after in zip(speeds, speeds[1:]):
        if after.time <= time:
            continue
        span = after.time - before.time
        longest = max(longest, span)

        def velocity(t: float, at: float) -> float:
            part = (t - before.time) / span  # noqa: B023 - used within the turn
            return (1 - part) * before.at(at) + part * after.at(at)  # noqa: B023

        fastest = max(float(np.abs(before.velocity).max()), float(np.abs(after.velocity).max()))
        n = min(max(STEPS, math.ceil(fastest * (after.time - time) / max(REACH * cell, 1e-9))), MOST)
        step = (after.time - time) / n
        for _ in range(n):  # the middle of each step gives its velocity
            middle = s + velocity(time, s) * step / 2
            moved = velocity(time + step / 2, min(max(middle, first), last)) * step
            if (s + moved - end) * ahead >= 0:
                time += step * ((end - s) / moved if moved else 0.0)
                return (*times, time), (*places, end), longest
            s, time = min(max(s + moved, first), last), time + step
            times.append(time)
            places.append(s)
    return tuple(times), tuple(places), longest
