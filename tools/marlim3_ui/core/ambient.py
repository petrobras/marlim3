"""Environmental conditions and wall properties along the measured length.

Values come from ``condicoesIniciais`` of each duct with ``compInter``
fractions (0..1, strictly increasing, same size as the values) and are
interpolated at cell boundaries. A single value is interpolated from the last
known value of the previous duct (constant when there is none). A missing
field breaks continuity. Discontinuities between ducts are preserved: each
duct is a separate run of points, separated by a gap (NaN).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geometry import Line
from .i18n import tr
from .model import finite

AMBIENT_FIELDS = ("tempExterna", "velExterna", "kExterna", "calorEspecificoExterno", "rhoExterno", "viscExterna")
WALL_FIELDS = ("diametroInterno", "rugosidade", "TEC")
DEFAULT_SELECTION = ("tempExterna", "velExterna")
UNITS = {
    "tempExterna": "°C", "velExterna": "m/s", "kExterna": "W/(m·K)", "calorEspecificoExterno": "J/(kg·K)",
    "rhoExterno": "kg/m³", "viscExterna": "cP", "diametroInterno": "m", "rugosidade": "m", "TEC": "W/(m·K)",
}
NAN = float("nan")


@dataclass
class Series:
    key: str
    unit: str
    s: list[float] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    def gap(self) -> None:
        if self.s and not math.isnan(self.values[-1]):
            self.s.append(self.s[-1])
            self.values.append(NAN)


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            f = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + f * (ys[i] - ys[i - 1])
    return ys[-1]


def ambient_series(line: Line, key: str) -> Series:
    out = Series(key, UNITS.get(key, ""))
    previous: float | None = None
    for seg in line.segments:
        raw = seg.config.get("condicoesIniciais") if isinstance(seg.config, dict) else None
        raw = raw if isinstance(raw, dict) else {}
        values = raw.get(key)
        bounds = seg.cell_bounds or [seg.s_start, seg.s_end]
        length = seg.s_end - seg.s_start
        if values is None:
            out.gap()
            previous = None  # continuity is interrupted
            continue
        vals = values if isinstance(values, list) else [values]
        if not vals or not all(finite(v) for v in vals):
            out.issues.append(f"{seg.pointer}/condicoesIniciais/{key}: {tr('ambient.err.values')}")
            out.gap()
            previous = None
            continue
        if len(vals) == 1:
            start_v = previous if previous is not None else vals[0]
            xs, ys = [0.0, 1.0], [start_v, float(vals[0])]
        else:
            fr = raw.get("compInter")
            ok = (isinstance(fr, list) and len(fr) == len(vals) and all(finite(f) and 0 <= f <= 1 for f in fr)
                  and all(fr[i] < fr[i + 1] for i in range(len(fr) - 1)))
            if not ok or not isinstance(fr, list):
                out.issues.append(f"{seg.pointer}/condicoesIniciais/compInter: {tr('ambient.err.fractions', key=key)}")
                out.gap()
                previous = None
                continue
            xs, ys = [float(f) for f in fr], [float(v) for v in vals]
        out.gap()  # keep the discontinuity at the joint
        for s in bounds:
            f = (s - seg.s_start) / length if length > 0 else 0.0
            if line.reversed:
                f = 1.0 - f  # fractions are given along the input direction
            out.s.append(s)
            out.values.append(_interp(xs, ys, min(1.0, max(0.0, f))))
        previous = out.values[-1] if not line.reversed else _interp(xs, ys, 1.0)
    return out


def wall_series(line: Line, key: str) -> Series:
    attr = {"diametroInterno": "inner_diameter", "rugosidade": "roughness", "TEC": "tec"}[key]
    out = Series(key, UNITS[key])
    for seg in line.segments:
        v = getattr(seg, attr)
        out.gap()
        if v is None or not finite(v):
            continue
        out.s += [seg.s_start, seg.s_end]
        out.values += [float(v), float(v)]
    return out


def series(line: Line, key: str) -> Series:
    return wall_series(line, key) if key in WALL_FIELDS else ambient_series(line, key)


def window(length: float, well: tuple[float, float] | None, in_well: bool, in_line: bool) -> tuple[float, float] | None:
    """From where to where a line ``length`` m long is drawn: its part in the ``well``, the rest, all of it, or
    none (None). A line with nothing in a well is all line."""
    if well is None or well[0] >= well[1]:
        return (0.0, length) if in_line else None
    if in_well and in_line:
        return 0.0, length
    if in_well:
        return well
    rest = (well[1], length) if well[0] <= 0 else (0.0, well[0])
    return rest if in_line and rest[0] < rest[1] else None


def within(series: Series, start: float, end: float) -> Series:
    """The part of ``series`` between two measured lengths; a duct that crosses one of them is cut there."""
    out = Series(series.key, series.unit, issues=list(series.issues))
    points = list(zip(series.s, series.values))
    for (s0, v0), (s1, v1) in zip(points, points[1:]):
        if math.isnan(v0) or math.isnan(v1):
            out.gap()
            continue
        a, b = max(s0, start), min(s1, end)
        if a >= b:
            continue
        for s in (a, b):
            v = v0 if s == s0 else v1 if s == s1 else v0 + (v1 - v0) * (s - s0) / (s1 - s0)
            if not out.s or math.isnan(out.values[-1]) or out.s[-1] < s:
                out.s.append(s)
                out.values.append(v)
    return out
