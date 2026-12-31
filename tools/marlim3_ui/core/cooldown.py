"""The cooldown time of a shutdown: from the well shut in until hydrates can form (no Qt).

**The start** is the instant when the last valve of the line, the surface choke, is fully closed (``closings``); when it
never closes, that of the valve before it, and so on up the line.

**The end** is when the first section that *counts* is inside the hydrate envelope, less a margin. A section counts:

* when it is wet: its liquid holdup is at least the threshold (0.1);
* when it is dry with a wet section downstream: a pocket of gas closed in by liquid.

A dry section with nothing but gas ahead of it, as a drained riser, does not. Both come down to one number, the highest
holdup from the section to the outlet, compared with the threshold. It is looked at at every instant: the liquid moves
while it settles.

The engine writes the profiles at the instants the model asks for. Between two of them pressure, temperature and holdup
are taken in a straight line, and so is the instant of the crossing.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from . import dat, fittings, output, units
from .calculated import envelope_temperature, key_of
from .model import as_dict, as_list, finite
from .steady import set_changes

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

    Array = NDArray[np.float64]

HOLDUP = 0.1  # of a wet section
EVERY = 1800.0  # s: between the profiles asked for after the shut-in
FAR = 3600.0  # s: profiles farther apart than this leave the instant of the crossing uncertain
AT_LEAST = 20  # profiles in a short shutdown
NEEDED = ("pressao", "temperatura", "holdup", "bsw", "bet")  # the variables asked for, by their keys in the model


# ---------------------------------------------------------------- the start


@dataclass(frozen=True)
class Closing:
    """A valve of the production line fully closed: from when until when, on the clock of the run."""

    key: str  # of the model
    pointer: str
    start: float
    end: float | None = None  # it opens again; None: it stays closed
    from_start: bool = False  # it is closed since before the run
    position: float | None = None  # m; None: at the end of the line


def _intervals(raw: dict[str, Any], opening: str, times: str) -> list[tuple[float, float | None, bool]]:
    at = raw.get(times)
    if not isinstance(at, list) or not at or not all(finite(t) for t in at):
        at = [0.0]
    valve = {**raw, "abertura": raw.get(opening)}
    closed = [fittings.valve_state(valve, float(t), times).word == fittings.CLOSED for t in at]
    out: list[tuple[float, float | None, bool]] = []
    i = 0
    while i < len(at):
        if closed[i]:
            j = i
            while j + 1 < len(at) and closed[j + 1]:
                j += 1
            out.append((float(at[i]), float(at[j]) if j + 1 < len(at) else None, i == 0))
            i = j
        i += 1
    return out


def closings(model: Any) -> list[Closing]:
    """When each valve of the production line of ``model`` (Portuguese keys) is closed: from the outlet up the line, and
    for each one its longest closing first, those the run starts with last."""
    doc = as_dict(model)
    valves: list[tuple[float, str, str, dict[str, Any]]] = []
    if isinstance(doc.get("chokeSup"), dict):
        valves.append((math.inf, "chokeSup", "/chokeSup", doc["chokeSup"]))
    if isinstance(doc.get("master1"), dict):
        valves.append((_place(doc["master1"]), "master1", "/master1", doc["master1"]))
    for i, raw in enumerate(as_list(doc.get("valvula"))):
        if isinstance(raw, dict):
            valves.append((_place(raw), "valvula", f"/valvula/{i}", raw))
    out = []
    for place, key, pointer, raw in sorted(valves, key=lambda v: -v[0]):
        if raw.get("ativo") is False:
            continue
        names = (("aberturaJus", "tempoAberturaJus"), ("aberturaMon", "tempoAberturaMon")) if raw.get("caixaValvula") else (
            ("abertura", "tempo"),)
        found = [c for name, times in names if raw.get(name) is not None for c in _intervals(raw, name, times)]
        found.sort(key=lambda c: (c[2], -(math.inf if c[1] is None else c[1] - c[0]), c[0]))
        out += [Closing(key, pointer, start, end, first, None if math.isinf(place) else place)
                for start, end, first in found]
    return out


def _place(raw: dict[str, Any]) -> float:
    at = raw.get("comprimentoMedido")
    return float(at) if finite(at) else 0.0


# ---------------------------------------------------------------- the profiles


@dataclass(frozen=True)
class History:
    """The line over the run: a row for each instant, a column for each section, in the engine's units."""

    times: Array  # s, on the clock of the run
    edges: Array  # m: where the sections start, and the end of the last
    length: Array  # m: the middle of each
    elevation: Array | None
    pressure: Array  # kgf/cm²
    temperature: Array  # °C
    holdup: Array
    dry_oil: bool = False  # the liquid has no water in it anywhere
    left_out: int = 0  # instants with other sections than the first


class NoColumns(ValueError):
    """The profiles do not have what the calculation needs; the message names it, as the engine writes it."""


_NAMES = {"pressure": "pressao", "temperature": "temperatura", "holdup": "holdup de liquido"}


def _column(columns: Sequence[dat.Column], name: str, to: str | None = None) -> tuple[int, float, float] | None:
    """Where the variable ``name`` is, at the middle of the sections if it is there, and how it goes to ``to``."""
    wanted = key_of(name)
    found = [i for i, c in enumerate(columns) if key_of(dat.variable_name(c)) == wanted]
    if not found:
        return None
    i = next((i for i in found if columns[i].location == "C"), found[0])
    a, b = units.transform(columns[i].unit, to) if to is not None and columns[i].unit else (1.0, 0.0)
    return i, a, b


def history(times: Sequence[float], read: Callable[[float], dat.Dataset]) -> History:
    """The profiles at ``times``, given by ``read``. ``NoColumns`` when a variable is not in them."""
    import numpy as np

    rows: dict[str, list[Array]] = {name: [] for name in _NAMES}
    kept: list[float] = []
    where: tuple[Array, Array, Array | None] | None = None
    water, asked, left_out = False, False, 0
    for t in times:
        ds = read(t)
        if not ds.rows:
            continue
        table = np.asarray(ds.rows, dtype=float)
        columns = ds.columns
        place = {"pressure": _column(columns, "pressao", "kgf/cm2"), "temperature": _column(columns, "temperatura", "C"),
                 "holdup": _column(columns, "holdup de liquido")}
        missing = [_NAMES[k] for k, v in place.items() if v is None]
        if missing:
            raise NoColumns(", ".join(missing))
        if where is None:
            where = _sections(columns, table)
        if len(table) != len(where[1]):
            left_out += 1
            continue
        for k, v in place.items():
            if v is not None:
                rows[k].append(v[1] * table[:, v[0]] + v[2])
        for name in ("bsw", "fracao vol. de liquido complementar"):
            at = _column(columns, name)
            if at is not None:
                asked = asked or name == "bsw"
                water = water or bool(np.nanmax(table[:, at[0]], initial=0.0) > 0)
        kept.append(float(t))
    if where is None:
        raise NoColumns("")
    pressure, temperature, holdup = (np.array(rows[k]) for k in _NAMES)
    return History(np.array(kept), *where, pressure, temperature, holdup, asked and not water, left_out)


def _sections(columns: Sequence[dat.Column], table: Array) -> tuple[Array, Array, Array | None]:
    """Where the sections start and end, their middles, and how high these are."""
    import numpy as np

    lengths = {columns[i].location: table[:, i] for i in reversed(range(len(columns)))
               if dat.is_length_column(columns[i].name)}
    middle, start = lengths.get("C"), lengths.get("F")
    if middle is None and start is None:
        raise NoColumns("comprimento")
    if middle is None and start is not None:
        middle = np.append((start[:-1] + start[1:]) / 2, start[-1]) if len(start) > 1 else start
    assert middle is not None
    if start is None:
        start = np.concatenate([[middle[0]], (middle[:-1] + middle[1:]) / 2])
    edges = np.append(start, max(2 * middle[-1] - start[-1], middle[-1]))
    high = [i for i, c in enumerate(columns) if dat.fold(c.name).startswith("elev")]
    i = next((i for i in high if columns[i].location == "C"), high[0] if high else None)
    return edges, middle, table[:, i] if i is not None else None


# ---------------------------------------------------------------- the end


@dataclass(frozen=True)
class Entry:
    """A section that enters the envelope."""

    after: float  # s, since the shut-in
    section: int
    length: float  # m
    elevation: float | None
    pressure: float  # kgf/cm²
    temperature: float  # °C
    holdup: float
    pocket: bool  # it is dry, with liquid downstream
    between: tuple[float, float]  # the profiles before and after it, s since the shut-in


@dataclass(frozen=True)
class Cooldown:
    """What a shutdown gives. An entry that is ``None`` did not happen until ``until``."""

    start: float  # the shut-in, s on the clock of the run
    until: float  # the last instant looked at, s since the shut-in
    first: Entry | None  # the cooldown time
    wet: Entry | None  # with the wet sections only
    reopened: bool  # ``until`` is when the valve opens again, and not the end of the results
    late: bool  # there is no profile before the shut-in: the first one after it stands for it
    times: Array = field(repr=False)  # s since the shut-in, the first being 0
    pressure: Array = field(repr=False)
    temperature: Array = field(repr=False)
    inside: Array = field(repr=False)  # °C: how far inside the envelope, margin included; positive is inside
    holdup: Array = field(repr=False)
    ahead: Array = field(repr=False)  # the highest holdup from each section to the outlet
    threshold: float = HOLDUP

    @property
    def uncertain(self) -> bool:
        return self.first is not None and self.first.between[1] - self.first.between[0] > FAR


class NoProfiles(ValueError):
    """There is no profile after the shut-in."""


def _at(h: History, t: float) -> dict[str, Array]:
    """The line at ``t``, in a straight line between the profiles around it."""
    import numpy as np

    j = int(np.searchsorted(h.times, t))
    if j < len(h.times) and h.times[j] == t or j == 0:
        return {k: getattr(h, k)[j] for k in _NAMES}
    if j == len(h.times):
        return {k: getattr(h, k)[-1] for k in _NAMES}
    part = (t - h.times[j - 1]) / (h.times[j] - h.times[j - 1])
    return {k: (1 - part) * getattr(h, k)[j - 1] + part * getattr(h, k)[j] for k in _NAMES}


def work_out(h: History, envelope: Sequence[tuple[float, float]], start: float, end: float | None = None,
             threshold: float = HOLDUP, margin: float = 0.0) -> Cooldown:
    """The cooldown time from ``start`` to ``end`` (both on the clock of the run). ``margin``, in °C, takes a section as
    inside while it is still that much hotter than the envelope. ``NoProfiles`` when there is nothing after ``start``."""
    import numpy as np

    after = [i for i, t in enumerate(h.times) if t > start and (end is None or t < end)]
    last = end is not None and h.times[-1] >= end > start
    if not after and not last:
        raise NoProfiles
    instants = [start, *(float(h.times[i]) for i in after), *([end] if last and end is not None else [])]
    lines = [_at(h, t) for t in instants]
    pressure, temperature, holdup = (np.array([line[k] for line in lines]) for k in _NAMES)
    inside = envelope_temperature(envelope, pressure) - temperature + margin
    ahead = np.fmax.accumulate(holdup[:, ::-1], axis=1)[:, ::-1]  # what is not a number is no liquid
    times = np.array(instants) - start
    given = (h, times, pressure, temperature, holdup, inside, threshold)
    return Cooldown(start, float(times[-1]), _first(*given, ahead), _first(*given, holdup), last,
                    bool(h.times[0] > start), times, pressure, temperature, inside, holdup, ahead, threshold)


def _first(h: History, times: Array, pressure: Array, temperature: Array, holdup: Array, inside: Array, threshold: float,
           liquid: Array) -> Entry | None:
    """The first section inside the envelope with ``liquid`` of at least ``threshold``."""
    import numpy as np

    with np.errstate(invalid="ignore"):
        within = (inside >= 0) & (liquid >= threshold)
    entered = within.any(axis=0)
    if not entered.any():
        return None
    row = within.argmax(axis=0)
    sections = np.arange(len(row))
    before = np.maximum(row - 1, 0)

    def part(values: Array, least: float) -> Array:
        """How far between the two instants ``values`` get to ``least``: 0 where they already had."""
        a, b = values[before, sections], values[row, sections]
        with np.errstate(all="ignore"):
            at = np.where(a >= least, 0.0, (least - a) / (b - a))
        return np.clip(np.where(np.isfinite(at), at, 1.0), 0.0, 1.0)

    share = np.maximum(part(inside, 0.0), part(liquid, threshold))
    share = np.where(row == 0, 0.0, share)
    at = np.where(entered, times[before] + share * (times[row] - times[before]), np.inf)
    k = int(at.argmin())
    i, j, w = int(before[k]), int(row[k]), float(share[k])

    def there(values: Array) -> float:
        return float((1 - w) * values[i, k] + w * values[j, k]) if w < 1 else float(values[j, k])

    held = there(holdup)
    return Entry(float(at[k]), k, float(h.length[k]), float(h.elevation[k]) if h.elevation is not None else None,
                 there(pressure), there(temperature), held, held < threshold * (1 - 1e-9), (float(times[i]), float(times[j])))


# ---------------------------------------------------------------- the map: length across, time up

#: what a section is at an instant
DRY, WET, IGNORED, POCKET, INSIDE = range(5)  # out of the envelope: DRY, WET; in it: the others, IGNORED not counting


def _states(inside: Array, holdup: Array, ahead: Array, threshold: float) -> Array:
    import numpy as np

    with np.errstate(invalid="ignore"):
        within, wet, closed_in = inside >= 0, holdup >= threshold, ahead >= threshold
    return np.select([within & wet, within & closed_in, within, wet], [INSIDE, POCKET, IGNORED, WET], DRY)


def picture(h: History, c: Cooldown, width: int = 800, height: int = 400) -> Array:
    """What each point of the line is over the time, the shut-in in the first row and the start of the line in the first
    column."""
    import numpy as np

    lengths = h.edges[0] + (np.arange(width) + 0.5) * (h.edges[-1] - h.edges[0]) / width
    section = np.clip(np.searchsorted(h.edges, lengths, side="right") - 1, 0, len(h.length) - 1)
    instants = (np.arange(height) + 0.5) * c.until / height
    j = np.clip(np.searchsorted(c.times, instants, side="right"), 1, len(c.times) - 1)
    part = ((instants - c.times[j - 1]) / (c.times[j] - c.times[j - 1]))[:, None]
    inside, holdup, ahead = ((1 - part) * v[j - 1] + part * v[j] for v in (c.inside, c.holdup, c.ahead))
    return _states(inside, holdup, ahead, c.threshold)[:, section]


@dataclass(frozen=True)
class Reading:
    """A point of the map."""

    after: float
    length: float
    elevation: float | None
    pressure: float
    temperature: float
    holdup: float
    inside: float  # °C, margin included
    state: int


def reading(h: History, c: Cooldown, after: float, length: float) -> Reading | None:
    """The section at ``length`` at the instant ``after`` the shut-in; ``None`` out of the map."""
    import numpy as np

    if not (0 <= after <= c.until and h.edges[0] <= length <= h.edges[-1]):
        return None
    k = min(int(np.searchsorted(h.edges, length, side="right")) - 1, len(h.length) - 1)

    def there(values: Array) -> float:
        return float(np.interp(after, c.times, values[:, k]))

    inside, holdup, ahead = there(c.inside), there(c.holdup), there(c.ahead)
    state = int(_states(np.array(inside), np.array(holdup), np.array(ahead), c.threshold))
    return Reading(after, float(h.length[k]), float(h.elevation[k]) if h.elevation is not None else None,
                   there(c.pressure), there(c.temperature), holdup, inside, state)


# ---------------------------------------------------------------- the profiles a model needs


def profile_changes(model: Any, start: float, end: float | None = None) -> list[tuple[str, Any]]:
    """What to change in ``model`` for a run to have the profiles this needs, from ``start`` to ``end``: the instants, one
    every half an hour or closer, beside those it already asks for, and the variables."""
    doc = as_dict(model)
    final = output.final_time(doc)
    until = min(t for t in (final, end) if t is not None) if final is not None or end is not None else None
    if until is None or until <= start:
        return []
    every = min(EVERY, (until - start) / AT_LEAST)
    count = math.ceil((until - start) / every - 1e-9)
    profile = as_dict(doc.get(output.PROFILES["production"]))
    old = [float(t) for t in as_list(profile.get("tempo")) if finite(t)]
    asked = [output.tidy(start + k * every) for k in range(count)] + [output.tidy(until)]
    more = [t for t in asked if t >= 0 and not any(abs(t - u) < 1 for u in old)]
    base = "/" + output.PROFILES["production"]
    changes: list[tuple[str, Any]] = []
    if not profile:
        return set_changes(doc, base, {"tempo": sorted({0, *more}), **dict.fromkeys(NEEDED, True)})
    if profile.get("ativo") is False:
        changes.append((base + "/ativo", True))
    changes += output.flags_changes(doc, base, [k for k in NEEDED if profile.get(k) is not True], True)
    if more:
        changes += set_changes(doc, base + "/tempo", sorted({*(output.tidy(t) for t in old), *more}))
    return changes
