"""The equipment along the line of Resultados › 3D and what each does at an instant (no Qt), and the gas in the annulus.

Where they are comes from the model of the run (``equipment.place``). What they do comes from:

* the results, for a **gas-lift valve**. The engine passes no gas through one while the pressure in the tubing is not
  below the one in the annulus, so with both profiles an orifice or a Venturi is open when the annulus has the higher
  pressure. A calibrated valve also depends on its bellows: it is open when the service profile shows gas leaving the
  annulus there;
* the schedule of the model, for the rest: the opening of a **valve** or a choke, the speed of a pump, the rate of a
  source. The engine goes in a straight line from one row of a schedule to the next, and keeps the last.

``Gas`` is the service line at one instant, and ``Lifting`` its movement along the annulus as it is drawn.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from . import dat, equipment
from . import flow_patterns as fp
from . import flow_scene as fs
from .geometry import PRODUCTION, SERVICE, build_line
from .model import finite, is_obj

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

    Array = NDArray[np.float64]

#: what a piece of equipment is, for the drawing
GAS_LIFT, VALVE, PUMP, SOURCE, INFLOW, HEATER, SEPARATOR, PIG, SUPPLY = (
    "gaslift", "valve", "pump", "source", "inflow", "heater", "separator", "pig", "supply")
TRAVELLER = "traveller"  # a pig on its way (``core.pigs``); ``PIG`` is the trap it leaves from or gets to
_KINDS = {"fonteGasLift": GAS_LIFT, "valvula": VALVE, "master1": VALVE, "master2": VALVE, "chokeSup": VALVE,
          "chokeInj": VALVE, "bcs": PUMP, "multibcs": PUMP, "bombaVolumetrica": PUMP, "deltaPressao": PUMP,
          "fonteGas": SOURCE, "fonteLiquido": SOURCE, "fonteMassa": SOURCE, "fontePressao": SOURCE,
          "fontePoroRadial": SOURCE, "fontePoro2D": SOURCE, "ipr": INFLOW, "fonteCalor": HEATER,
          "separador": SEPARATOR, "pig": PIG, "gasInj": SUPPLY}
#: what it does: a valve is open, partly open or closed; the others are on or off; unknown: the results do not tell
OPEN, PARTIAL, CLOSED, ON, OFF, UNKNOWN = "open", "partial", "closed", "on", "off", "unknown"
#: the schedule that says it: its key, the unit of its values
_SCHEDULES = {"bcs": ("frequencia", "Hz"), "multibcs": ("frequencia", "Hz"), "bombaVolumetrica": ("frequencia", "Hz"),
              "deltaPressao": ("deltaPressao", "kgf/cm2"), "fonteGas": ("vazaoGas", "Sm3/d"),
              "fonteLiquido": ("vazaoLiquido", "Sm3/d"), "fonteMassa": ("vazaoMassT", "kg/s"),
              "fontePressao": ("abertura", ""), "fonteCalor": ("calor", "W"), "separador": ("pressao", "kgf/cm2"),
              "gasInj": ("vazaoGas", "Sm3/d")}
SHUT = 0.001  # an opening up to this is closed, and one that far from 1 is fully open
ORIFICE, CALIBRATED, VENTURI = 0, 1, 2  # ``tipoValvula``: the second has a bellows, the others nothing that moves
PASSES = 0.005  # of the highest gas rate of the instant: less than this leaving the annulus is not told from none
STILL = 0.01  # of the fastest gas of the run: slower gas is drawn still
SPACING = 7.0  # radii of the pipe between two marks of the moving gas, where it is the fastest


@dataclass(frozen=True)
class Fitting:
    """A piece of active equipment of the model."""

    key: str  # of the model
    pointer: str
    kind: str
    raw: dict[str, Any]
    s: float | None  # measured length on the production line, m; None: on the gas line, which is not drawn
    asked: float | None = None  # the position the model gives, m, where several of them need telling apart
    role: str | None = None  # of a pig: launcher or receiver
    service: float | None = None  # of a gas-lift valve: measured length on the service line, m
    beside: bool = False  # it is on the gas line, right before the annulus: drawn beside the wellhead


@dataclass(frozen=True)
class State:
    """What it does at an instant."""

    word: str = ""  # OPEN…UNKNOWN; empty: there is nothing to say
    opening: float | None = None  # of a valve, from 0 to 1
    value: float | None = None  # of its schedule
    unit: str = ""
    annulus: float | None = None  # pressures at a gas-lift valve
    tubing: float | None = None
    pressure_unit: str = ""
    passing: float | None = None  # gas from the annulus into the tubing
    passing_unit: str = ""


# ---------------------------------------------------------------- where they are


def find(doc: Any, layout: fs.Layout) -> tuple[Fitting, ...]:
    """The active equipment of the model ``doc`` (Portuguese keys), along the line and then what is on the gas line."""
    if not is_obj(doc) or not layout.from_model:
        return ()
    line, service = build_line(doc, PRODUCTION), build_line(doc, SERVICE)
    found = []
    placed = [a for a in equipment.place(doc, line, service if service.usable else None) if a.key in _KINDS]
    many = {a.key for a in placed if len({b.pointer for b in placed if b.key == a.key}) > 1 or a.key == "fonteGasLift"}
    for a in placed:
        if _KINDS[a.key] == VALVE and "abertura" not in a.requested and not a.requested.get("caixaValvula"):
            continue  # only the place of the wellhead (a simplified model): the engine has no valve there
        on_line = a.line == PRODUCTION
        ends = a.endpoints
        beside = a.key == "master2" and bool(layout.annulus) and layout.well is not None
        s: float | None = a.s if on_line else None
        if beside and layout.well is not None:
            s = layout.well[0] if layout.top_first else layout.well[1]
        asked = a.requested.get("comprimentoMedidoProducao", a.requested.get("comprimentoMedido"))
        found.append(Fitting(a.key, a.pointer, _KINDS[a.key], a.requested, s,
                             float(asked) if a.key in many and finite(asked) else None, a.role,
                             ends[SERVICE].s if SERVICE in ends else None, beside))
    return tuple(sorted(found, key=lambda f: (f.s is None, f.s or 0.0)))


# ---------------------------------------------------------------- the gas line at an instant

_STANDARD = ("vazao volumetrica standard de gas", "standard gas volumetric flow rate")
_MASS = ("vazao massica do gas", "vazao massica de gas", "gas mass flow rate")


@dataclass(frozen=True)
class Gas:
    """The service line at one instant."""

    flow: fs.Flow
    rate: tuple[float, ...] | None = None  # at the start of each cell, in the way of the line
    rate_unit: str = ""

    @property
    def speeds(self) -> tuple[float, ...] | None:
        """What tells how fast the gas goes: its velocity, else its rate."""
        return self.flow.gas or self.rate

    def fastest(self, layout: fs.Layout) -> float:
        """The highest speed in the annulus, either way."""
        spans = [ring.service for ring in layout.annulus]
        if self.speeds is None or not spans:
            return 0.0
        low, high = min(a for a, _b in map(sorted, spans)), max(b for _a, b in map(sorted, spans))
        return max((abs(v) for s, v in zip(self.flow.start, self.speeds) if low <= s <= high and math.isfinite(v)),
                   default=0.0)

    def rate_at(self, s: float) -> float | None:
        """The gas that goes along the line at ``s``."""
        if self.rate is None:
            return None
        rate = self.rate[max(bisect.bisect_right(self.flow.start, s) - 1, 0)]
        return rate if math.isfinite(rate) else None

    def leaving(self, s: float) -> float | None:
        """The gas that leaves the line at ``s``: the step of its rate across the cell there, or into it (as the
        engine writes the rate of the cell of a valve), less what the cells around lose or gain while the pressure
        changes."""
        start = self.flow.start
        if self.rate is None or len(self.rate) < 3:
            return None
        rate = (*self.rate, 0.0)  # the line ends there
        i = min(range(len(start)), key=lambda k: abs(self.flow.centre[k] - s))
        lost = {k: rate[k] - rate[k + 1] for k in range(max(i - 3, 0), min(i + 3, len(start)))}
        steps = [lost[k] for k in (i - 1, i) if math.isfinite(lost.get(k, math.nan))]
        around = [v for v in lost.values() if math.isfinite(v)]
        return max(steps) - statistics.median_low(around) if steps else None


def service_at(layout: fs.Layout, s: float) -> float | None:
    """The place of the service line beside the measured length ``s`` of the production; ``None``: no annulus there."""
    for ring in layout.annulus:
        if ring.start <= s <= ring.end:
            part = (s - ring.start) / (ring.end - ring.start)
            return ring.service[0] + part * (ring.service[1] - ring.service[0])
    return None


def gas_of(ds: dat.Dataset, time: float = 0.0) -> Gas | None:
    """The service line in ``ds``, a service profile at ``time``."""
    flow = fs.flow_of(ds, fp.LineCriteria(), time)
    if flow is None:
        return None
    for names in (_STANDARD, _MASS):
        i = ds.column_index(lambda name, names=names: dat.fold(name).startswith(names))  # type: ignore[misc]
        if i >= 0:
            known = {r[_length_column(ds)]: r[i] for r in ds.rows if len(r) > i}
            return Gas(flow, tuple(known.get(s, math.nan) for s in flow.start), ds.columns[i].unit)
    return Gas(flow)


def _length_column(ds: dat.Dataset) -> int:
    return next(i for i, c in enumerate(ds.columns)
                if dat.fold(dat.variable_name(c)).startswith(fs.LENGTH_NAMES) and c.location in ("F", ""))


# ---------------------------------------------------------------- what they do


def scheduled(raw: dict[str, Any], key: str, time: float, times: str = "tempo") -> float | None:
    """The value of ``key`` at ``time``: in a straight line between two rows, the first or the last out of them."""
    values, at = raw.get(key), raw.get(times)
    if finite(values):
        return float(values)
    if not isinstance(values, list) or not values or not all(finite(v) for v in values):
        return None
    if not isinstance(at, list) or not at or not all(finite(t) for t in at):
        return float(values[0]) if len(values) == 1 else None
    n = min(len(values), len(at))
    if time <= at[0]:
        return float(values[0])
    for i in range(1, n):
        if time < at[i]:
            part = (time - at[i - 1]) / (at[i] - at[i - 1])
            return float(values[i - 1] + part * (values[i] - values[i - 1]))
    return float(values[n - 1])


def _opened(opening: float | None) -> State:
    if opening is None:
        return State(UNKNOWN)
    opening = min(max(opening, 0.0), 1.0)
    word = CLOSED if opening <= SHUT else OPEN if opening >= 1 - SHUT else PARTIAL
    return State(word, opening)


def valve_state(raw: dict[str, Any], time: float, times: str = "tempo") -> State:
    opening = scheduled(raw, "abertura", time, times)
    stem = raw.get("x1")
    if opening is not None and raw.get("curvaCV") == 1 and isinstance(stem, list):  # the stem's travel, maybe in %
        if max((float(x) for x in stem if finite(x)), default=0.0) > 1.5:
            opening /= 100
    return _opened(opening)


def _gas_lift(fitting: Fitting, flow: fs.Flow, gas: Gas | None) -> State:
    if gas is None or fitting.s is None or fitting.service is None:
        return State(UNKNOWN)
    annulus, tubing = gas.flow.value("pressure", fitting.service), flow.value("pressure", fitting.s)
    unit = flow.units.get("pressure", "")
    known = annulus is not None and tubing is not None and gas.flow.units.get("pressure") == unit
    leaving = gas.leaving(fitting.service)
    if known and annulus is not None and tubing is not None and annulus <= tubing:
        word = CLOSED
    elif fitting.raw.get("tipoValvula") == CALIBRATED or not known:
        most = max((abs(q) for q in gas.rate or () if math.isfinite(q)), default=0.0)
        word = UNKNOWN if leaving is None else OPEN if leaving > PASSES * most else CLOSED
    else:
        word = OPEN
    return State(word, annulus=annulus if known else None, tubing=tubing if known else None, pressure_unit=unit,
                 passing=max(leaving, 0.0) if leaving is not None and word == OPEN else None, passing_unit=gas.rate_unit)


def state(fitting: Fitting, flow: fs.Flow, gas: Gas | None = None) -> State:
    """What ``fitting`` does at the instant of ``flow`` and, on the service line, of ``gas``."""
    raw, time = fitting.raw, flow.time
    if fitting.kind == GAS_LIFT:
        return _gas_lift(fitting, flow, gas)
    if fitting.kind == VALVE:
        return valve_state(raw, time)
    if fitting.kind == INFLOW:  # its control valve, when it has one
        return valve_state(raw, time, "tempoICV") if raw.get("ICV") is True else State()
    if fitting.key == "gasInj" and raw.get("tipoCC") == 0:
        return State(value=scheduled(raw, "pressaoInjecao", time), unit="kgf/cm2")
    key, unit = _SCHEDULES.get(fitting.key, ("", ""))
    value = scheduled(raw, key, time) if key else None
    if value is None:
        return State()
    if fitting.kind == SEPARATOR:
        return State(value=value, unit=unit)
    lowest = raw.get("FrequenciaMinima") if fitting.kind == PUMP else None
    on = abs(value) > 0 and (not finite(lowest) or value >= lowest)
    return State(ON if on else OFF, value=value if unit else None, unit=unit)


# ---------------------------------------------------------------- the gas as it is drawn


@dataclass(frozen=True)
class Lifting:
    """The gas along the annulus, evenly along its drawn length."""

    along: Array
    speed: Array  # beside the fastest gas of the run (1): positive with the production, negative against it
    phase: Array  # marks from the start of the annulus: farther apart where the gas is faster


def lifting(drawing: fs.Drawing, gas: Gas | None, fastest: float, count: int = 1024) -> Lifting | None:
    """How the gas moves in the annulus of ``drawing``; ``None``: there is none, or the results do not tell.
    ``fastest`` is the highest speed of the run."""
    import numpy as np

    rings = drawing.layout.annulus
    if gas is None or gas.speeds is None or not rings:
        return None
    s = np.linspace(rings[0].start, rings[-1].end, count)
    first, last = (float(np.interp(end, drawing.s, drawing.along)) for end in (s[0], s[-1]))
    along = np.linspace(first, last, count)
    s = np.interp(along, drawing.along, drawing.s)
    ends = np.array([(ring.start, ring.end) for ring in rings]).ravel()
    service = np.interp(s, ends, np.array([ring.service for ring in rings]).ravel())
    way = np.array(gas.speeds, dtype=np.float64)
    way = np.interp(service, gas.flow.start, np.where(np.isfinite(way), way, 0.0))
    against = rings[0].service[1] < rings[0].service[0]  # the annulus goes down, the production up
    speed = way * (-1.0 if against else 1.0) / fastest if fastest > 0 else np.zeros(count)
    speed = np.clip(np.where(np.abs(speed) < STILL, 0.0, speed), -1.0, 1.0)
    top = float(np.abs(speed).max())
    apart = SPACING * float(drawing.radius.mean()) * (0.45 + 0.55 * np.abs(speed) / (top or 1.0))
    step = float(along[1] - along[0])
    phase = np.concatenate(([0.0], np.cumsum(step * 2 / (apart[1:] + apart[:-1]))))
    return Lifting(along, speed, phase)


@dataclass(frozen=True)
class Work:
    """All of it at one instant, for the drawing."""

    fittings: tuple[tuple[Fitting, State], ...] = ()
    gas: Lifting | None = None

    @property
    def pace(self) -> float:
        """How fast the marks of the gas go, beside the fastest instant of the run (1)."""
        moving = float(abs(self.gas.speed).max()) if self.gas is not None else 0.0
        return moving or (0.5 if any(state.word == OPEN and f.kind == GAS_LIFT for f, state in self.fittings) else 0.0)


def work(drawing: fs.Drawing, fittings: Sequence[Fitting], flow: fs.Flow, gas: Gas | None, fastest: float) -> Work:
    return Work(tuple((f, state(f, flow, gas)) for f in fittings), lifting(drawing, gas, fastest))
