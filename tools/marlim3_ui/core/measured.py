"""Field data beside the results: what was measured, how far the simulation is from it, and the tables it comes in.

The data of a model is in a file beside it, ``<model>.measured.json`` (``file_of``), so every run of the model is
compared with the same points. A series is of one variable of the results and either

* a **trend**: over time, at a trend point of the model (``place``); or
* a **profile**: along the line (the length from its start, as in the results), at an instant or, with none, at any
  (a steady state).

Times are on the clock of the whole simulation: a run that went on from a saved state is compared from the instant of
that state (``core.restart``), and finds the file of the first model.

``errors`` compares each point with the simulation at the same time or length, straight between two of its rows; points
outside what was simulated are left out and counted. An error is **simulated less measured**.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from . import calculated, dat, numbers, restart, units
from .jobs.common import write_json_atomic
from .model import as_dict, as_list, finite
from .results_service import CaseFolder, TrendPosition, match_positions

TREND, PROFILE = "trend", "profile"
SUFFIX = ".measured.json"
VERSION = 1
LINES = ("production", "service")


@dataclass(frozen=True)
class Place:
    """A trend point, as the results name it."""

    label: str
    length: float | None = None  # m
    file: str = ""


@dataclass(frozen=True)
class Series:
    name: str
    kind: str
    line: str
    variable: str  # the column of the results it is of
    unit: str  # of the values, as in ``core.units`` (empty: as the results have them)
    points: tuple[tuple[float, float], ...]  # (s or m, value), growing
    place: Place | None = None  # of a trend
    time: float | None = None  # s, of a profile
    shown: bool = True


class BadFile(ValueError):
    """A file of measured data that cannot be read (``str`` of it: the file)."""


def file_of(model: Path | None, results: Path, origin: float = 0.0) -> Path:
    """Where the data of a case is: beside its model, or beside its results when the model is not known."""
    if model is None:
        return results.parent / (results.name + SUFFIX)
    return model.parent / ((restart.stem_of(model.stem) if origin > 0 else model.stem) + SUFFIX)


def load(path: Path) -> list[Series]:
    """The series of a file; none when there is no file. Raises ``BadFile``, or ``OSError``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except ValueError as e:
        raise BadFile(str(path)) from e
    found = [_series(raw) for raw in as_list(as_dict(data).get("series"))]
    if not isinstance(data, dict) or any(s is None for s in found):
        raise BadFile(str(path))
    return [s for s in found if s is not None]


def _series(raw: Any) -> Series | None:
    raw = as_dict(raw)
    points = [(float(p[0]), float(p[1])) for p in as_list(raw.get("points"))
              if isinstance(p, list) and len(p) == 2 and finite(p[0]) and finite(p[1])]
    if raw.get("kind") not in (TREND, PROFILE) or raw.get("line") not in LINES or not raw.get("variable") or not points:
        return None
    place, time = raw.get("place"), raw.get("time")
    return Series(str(raw.get("name", "")), raw["kind"], raw["line"], str(raw["variable"]), str(raw.get("unit", "")),
                  tuple(sorted(points)),
                  Place(str(place.get("label", "")), float(place["length"]) if finite(place.get("length")) else None,
                        str(place.get("file", ""))) if isinstance(place, dict) else None,
                  float(time) if finite(time) else None, raw.get("shown") is not False)


def save(path: Path, series: Sequence[Series]) -> None:
    write_json_atomic(path, {"version": VERSION, "series": [asdict(s) for s in series]})


# ---------------------------------------------------------------- against the results


def column_of(series: Series, ds: dat.Dataset) -> int:
    """The column of ``ds`` with the variable of ``series``, whatever the language of the results; -1 for none."""
    exact = ds.column_index(lambda name: name == series.variable)
    if exact >= 0:
        return exact
    wanted = _key(series.variable)
    return next((i for i, c in enumerate(ds.columns) if _key(c.name) == wanted), -1)


def _key(name: str) -> str:
    return calculated.key_of(dat.variable_name(dat.Column(name, "", "")))


def at_place(series: Series, positions: Sequence[TrendPosition]) -> TrendPosition | None:
    """The one of ``positions``, the trend points of a case, that ``series`` was measured at."""
    if series.place is None or not positions:
        return None
    case: CaseFolder = positions[0].case
    wanted = TrendPosition(Path(series.place.file or "-"), series.place.label, series.place.length, case)
    return next(iter(match_positions([list(positions)], wanted)), None)


def values_in(series: Series, unit: str) -> list[float]:
    """The values measured, in the unit of a column of the results."""
    if not series.unit or units.family(series.unit) != units.family(unit):
        return [v for _x, v in series.points]
    return [units.convert(v, series.unit, unit) for _x, v in series.points]


@dataclass(frozen=True)
class Errors:
    """Simulated less measured, in the unit of the results."""

    compared: int
    points: int
    mean: float = math.nan
    absolute: float = math.nan  # the mean of its size
    rms: float = math.nan
    worst: float = math.nan  # the largest, with its sign
    relative: float | None = None  # mean size, of what was measured (a fraction); None for a temperature


def errors(xs: Sequence[float], ys: Sequence[float], series: Series, unit: str) -> Errors:
    """How far a simulation (``ys`` in ``unit`` at ``xs``, growing) is from what was measured."""
    known = [(x, y) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y)]
    pairs = [(simulated, value) for (at, _v), value in zip(series.points, values_in(series, unit))
             if (simulated := _between(known, at)) is not None]
    if not pairs:
        return Errors(0, len(series.points))
    differences = [s - m for s, m in pairs]
    n = len(pairs)
    parts = [abs(s - m) / abs(m) for s, m in pairs if m]
    relative = None if units.family(unit) == "temperature" or len(parts) < n else math.fsum(parts) / n
    return Errors(n, len(series.points), math.fsum(differences) / n, math.fsum(map(abs, differences)) / n,
                  math.sqrt(math.fsum(d * d for d in differences) / n), max(differences, key=abs), relative)


def _between(rows: Sequence[tuple[float, float]], x: float) -> float | None:
    """``rows`` at ``x``, straight between two of them; None outside. The last of the rows of one ``x`` counts."""
    if not rows or x < rows[0][0] or x > rows[-1][0]:
        return None
    lo, hi = 0, len(rows)  # the first row after x
    while lo < hi:
        mid = (lo + hi) // 2
        if rows[mid][0] <= x:
            lo = mid + 1
        else:
            hi = mid
    (x0, y0) = rows[lo - 1]
    if lo == len(rows) or x == x0:
        return y0
    x1, y1 = rows[lo]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


# ---------------------------------------------------------------- tables


@dataclass(frozen=True)
class TableColumn:
    title: str
    unit: str = ""  # one of ``core.units``, when the header has it


@dataclass(frozen=True)
class Table:
    columns: tuple[TableColumn, ...]
    rows: tuple[tuple[float, ...], ...]  # NaN where a cell is empty or no number; first the time or the length
    start: datetime | None = None  # the first column has dates: the first of them; the column is then in seconds
    end: datetime | None = None
    unread: int = 0  # cells with a text that is no number


class BadTable(ValueError):
    """A text that is no table of numbers (``str`` of it: the key of the reason)."""


_UNIT = re.compile(r"[\[(]([^\[\]]*)[\])]\s*$")
_DATE = re.compile(r"(\d{1,4})[/.-](\d{1,2})[/.-](\d{1,4})(?:[T\s]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?)?\s*Z?")
_EMPTY = frozenset({"", "-", "nan", "null", "none", "n/a", "na", "#n/d", "#n/a"})


def decode(data: bytes) -> str:
    """The text of a CSV file, whatever wrote it."""
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else encoding)
        except UnicodeDecodeError:
            continue
    return ""


def split_cells(text: str) -> list[list[str]]:
    """The cells of a table with tabs, ``;``, ``|``, commas or spaces between them."""
    lines = [line for line in text.splitlines() if line.strip(" \t;,") and not line.lstrip().startswith("#")]
    for mark in "\t;|":
        if sum(mark in line for line in lines) * 2 > len(lines):
            return _cells(lines, mark)
    by_comma = _cells(lines, ",")
    body = by_comma[1:] or by_comma
    if body and len(body[0]) > 1 and len({len(row) for row in body}) == 1 and all(
            _is_value(cell) for row in body for cell in row):  # "0,5 12,3" has a space in a cell: decimals
        return by_comma
    return [line.split() for line in lines]


def _cells(lines: list[str], mark: str) -> list[list[str]]:
    return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=mark)]


def _is_value(cell: str) -> bool:
    return cell.casefold() in _EMPTY or _DATE.fullmatch(cell) is not None or _number(cell.replace(",", ".")) is not None


def _number(cell: str) -> float | None:
    try:
        value = float(cell)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def read_table(text: str) -> Table:
    """The table in ``text``, of a file or of a spreadsheet: a header of one or two rows (the units may be the second),
    then numbers with a dot or a comma for the decimals, the first column being the time (or dates) or the length.
    Raises ``BadTable``, or ``numbers.AmbiguousNumber``."""
    cells = split_cells(text)
    width = max(map(len, cells), default=0)
    if width < 2:
        raise BadTable("measured.bad.columns")
    cells = [row + [""] * (width - len(row)) for row in cells]
    first = next((i for i, row in enumerate(cells) if _is_value(row[0]) and row[0].casefold() not in _EMPTY), len(cells))
    body = cells[first:]
    if not body:
        raise BadTable("measured.bad.rows")
    lead, start, end = _first_column([row[0] for row in body])
    read = [numbers.pasted([row[c] for row in body]) for c in range(1, width)]
    values = [[_number(cell) for cell in column] for column in read]
    unread = sum(v is None and cell.casefold() not in _EMPTY for column, vs in zip(read, values)
                 for cell, v in zip(column, vs)) + sum(x is None for x in lead)
    rows = sorted((x, *(math.nan if v is None else v for v in rest)) for x, *rest in zip(lead, *values) if x is not None)
    if not rows:
        raise BadTable("measured.bad.rows")
    return Table(tuple(_titled([row[c] for row in cells[:first]], c) for c in range(width)), tuple(rows), start, end,
                 unread)


def _titled(header: list[str], place: int) -> TableColumn:
    unit = ""
    if len(header) > 1 and (alone := units.canonical(header[-1].strip("[]() "))):
        header, unit = header[:-1], alone
    title = " ".join(part for part in header if part)
    found = _UNIT.search(title)
    if found and (inside := units.canonical(found.group(1).strip())):
        title, unit = title[:found.start()].strip(), inside
    return TableColumn(title or f"{place + 1}", unit)


def _first_column(cells: list[str]) -> tuple[list[float | None], datetime | None, datetime | None]:
    if sum(_DATE.fullmatch(cell) is not None for cell in cells) * 2 > len(cells):
        dates = _dates(cells)
        known = [d for d in dates if d is not None]
        if known:
            start = min(known)
            return [None if d is None else (d - start).total_seconds() for d in dates], start, max(known)
    return [_number(cell) for cell in numbers.pasted(cells)], None, None


def _dates(cells: list[str]) -> list[datetime | None]:
    """Year first, or else day before month, unless only month before day gives dates that exist and grow."""
    orders = ((0, 1, 2), (1, 0, 2))  # of the day and the month, year last
    read = [[_date(cell, day, month) for cell in cells] for day, month, _y in orders]

    def fault(dates: list[datetime | None]) -> tuple[int, int]:
        known = [d for d in dates if d is not None]
        return len(dates) - len(known), sum(b < a for a, b in zip(known, known[1:]))

    return min(read, key=fault)


def _date(cell: str, day: int, month: int) -> datetime | None:
    found = _DATE.fullmatch(cell)
    if found is None:
        return None
    parts, clock = found.groups()[:3], [int(v or 0) for v in found.groups()[3:]]
    if len(parts[0]) == 4:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    else:
        y, m, d = int(parts[2]), int(parts[month]), int(parts[day])
        y += 2000 if y < 100 else 0
    try:
        return datetime(y, m, d, clock[0], clock[1], clock[2])
    except ValueError:
        return None


def parse_date(text: str) -> datetime | None:
    """A date typed as the interface writes it, year first, or with the day first."""
    return _date(text.strip(), 0, 1)


def points_of(table: Table, column: int, unit: str = "", zero: float = 0.0) -> tuple[tuple[float, float], ...]:
    """The points of a column; ``unit``: of the first column (s or m when empty); ``zero``: what is the instant 0 of
    the simulation, in that unit."""
    base = "m" if units.family(unit) == "length" else "s"
    return tuple((units.convert(row[0] - zero, unit, base) if unit else row[0] - zero, row[column])
                 for row in table.rows if math.isfinite(row[column]))


def text_of(series: Series) -> str:
    """The table of one series, to change it."""
    first = "tempo (s)" if series.kind == TREND else "comprimento (m)"
    title = f"{series.name} ({series.unit})" if series.unit else series.name
    return "\n".join([f"{first}; {title.replace(';', ' ')}", *(f"{x:.12g}; {v:.12g}" for x, v in series.points)]) + "\n"


# ---------------------------------------------------------------- what a column probably is

#: a word of the title, and one of the variable's name in either language
_WORDS = (("press", "press"), ("temp", "temp"), ("hold", "hold"), ("vazao", "vazao"), ("vazao", "flow rate"),
          ("rate", "flow rate"), ("rate", "vazao"))


def guess(title: str, unit: str, variables: Iterable[tuple[str, str]]) -> str:
    """The variable (name, unit) of the results that a column with ``title`` is most likely of; "" for none."""
    text, kind = dat.fold(title), units.family(unit)
    best, score = "", 0
    for name, its in variables:
        if kind and units.family(its) != kind:
            continue
        points = 1 if kind else 0
        names = (dat.fold(dat.variable_name(dat.Column(name, "", ""))), _key(name))
        if text and any(key and (key in text or text in key) for key in names):
            points += 4
        points += 3 * any(word in text and any(key.startswith(start) or " " in start and start in key for key in names)
                          for word, start in _WORDS)
        if points > score:
            best, score = name, points
    return best


def renamed(series: Sequence[Series], new: Series, keep: int | None = None) -> Series:
    """``new`` with a name that no other of ``series`` has (``keep``: the place of the one it replaces)."""
    taken = {s.name for i, s in enumerate(series) if i != keep}
    name, n = new.name, 2
    while name in taken:
        name, n = f"{new.name} ({n})", n + 1
    return replace(new, name=name)
