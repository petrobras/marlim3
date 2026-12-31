"""The results of two runs side by side: the numbers of the steady-state summary and, for transient runs, the last value of
each trend. Rows are matched by the variable, in either language, and by the trend point."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import calculated, dat, units
from . import results_service as rs

LINES = ("production", "service")


@dataclass(frozen=True)
class Quantity:
    name: str
    unit: str
    value: float
    where: str = ""  # the trend point; "" for the steady state
    line: str = ""
    time: float | None = None  # s, of the last value of a trend

    @property
    def key(self) -> tuple[str, str, str, bool]:
        return calculated.key_of(self.name), self.line, dat.fold(self.where), self.time is None


@dataclass(frozen=True)
class Row:
    a: Quantity | None
    b: Quantity | None

    @property
    def of(self) -> Quantity:
        found = self.b or self.a
        assert found is not None
        return found

    @property
    def difference(self) -> float | None:
        return self.b.value - self.a.value if self.a is not None and self.b is not None else None

    @property
    def relative(self) -> float | None:
        """Of the first run, a fraction; None where it says nothing (a zero, a temperature)."""
        if self.a is None or self.b is None or not self.a.value or self.a.unit in ("C", "F", "K"):
            return None
        return (self.b.value - self.a.value) / abs(self.a.value)


def case_of(folder: Path) -> rs.CaseFolder | None:
    """The results in ``folder``; None when there are none, or for the branches of a network."""
    try:
        files = [f for f in folder.iterdir() if f.is_file() and dat.classify(f.name)]
    except OSError:
        return None
    found = rs.cases_in(folder, files) if files else {}
    return rs.CaseFolder(folder, found[""].files) if list(found) == [""] else None


def quantities(case: rs.CaseFolder) -> list[Quantity]:
    """What the results of ``case`` come down to. Reads files."""
    out = []
    for file in case.of("summary")[:1]:
        ds = dat.read(file)
        out += [Quantity(dat.variable_name(c), c.unit, v) for c, v in zip(ds.columns, ds.rows[0] if ds.rows else [])]
        out += [Quantity(m.label, units.canonical(m.unit.strip("()")) or m.unit, m.value) for m in ds.metrics]
    for line in LINES:
        for point in rs.trend_positions(case, line):
            ds = dat.read_trend(point.file)
            at = ds.column_index(dat.is_time_column)
            if not ds.rows or at < 0:
                continue
            last = ds.rows[-1]
            out += [Quantity(dat.variable_name(c), c.unit, last[i], point.label, line, last[at])
                    for i, c in enumerate(ds.columns) if i != at]
    return [q for q in out if math.isfinite(q.value)]


def compare(a: Sequence[Quantity], b: Sequence[Quantity]) -> list[Row]:
    """The quantities of both, in the order of the first; then those of the second alone."""
    left = _first_of_each(b)
    out = [Row(q, left.pop(key, None)) for key, q in _first_of_each(a).items()]
    return out + [Row(None, q) for q in left.values()]


def _first_of_each(found: Iterable[Quantity]) -> dict[tuple[str, str, str, bool], Quantity]:
    out: dict[tuple[str, str, str, bool], Quantity] = {}
    for q in found:
        out.setdefault(q.key, q)
    return out
