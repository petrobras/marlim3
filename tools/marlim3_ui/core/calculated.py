"""Calculated variables: numbers worked out from what the engine writes, shown beside it in Tendências and Perfis (no Qt).

The interface brings one, the **hydrate subcooling**: how far below the hydrate envelope a point is at its pressure,
``T of the envelope at P - T``. It is positive inside the envelope, where hydrates can form. Users add their own, kept
in one file of the library (``calculos.json``).

A calculation is an expression over the variables of the result files, each named between brackets::

    ([Gas superficial velocity] + [Liquid superficial velocity]) * 3.6

The names are those of the files, without the unit, in Portuguese or in English. The values are as the engine writes
them, with pressures in kgf/cm² and temperatures in °C whatever the file has. The expression is read as arithmetic
and nothing else (``FUNCTIONS``); it is never run as a program.

In a profile the engine writes some variables at the centre of the cells (C) and others at their boundaries (F). A
calculation with both is made at the centres, with the mean of the two boundaries of each cell.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import dat, output_names, units
from .i18n import tr
from .jsondoc import write_atomic

if TYPE_CHECKING:  # numpy is imported where results are read: start-up never pays for it
    import numpy as np
    from numpy.typing import NDArray

    Array = NDArray[np.float64]

FILE, FORMAT = "calculos.json", 1  # in the library folder
MARK = "ƒ "  # before the name of a calculated variable: no variable of the engine starts so
SUBCOOLING = "subcooling"  # the key of the hydrate subcooling: the one with a lowest value
ENVELOPE = "hydrate_temperature"
FLOOR = -50.0  # °C: the lowest subcooling, until the user chooses another
#: name -> how many arguments it takes (at least, at most; None: any number)
FUNCTIONS: dict[str, tuple[int, int | None]] = {
    "abs": (1, 1), "sqrt": (1, 1), "exp": (1, 1), "ln": (1, 1), "log10": (1, 1), "sin": (1, 1), "cos": (1, 1),
    "tan": (1, 1), "min": (2, None), "max": (2, None), "where": (3, 3), ENVELOPE: (1, 1)}
CONSTANTS = {"pi": 3.141592653589793, "nan": float("nan")}
WAX, EROSIONAL_C = "wax_temperature", "erosional_c"  # the names of what is chosen in Opções (``Calculator``)
PARAMETERS = (WAX, EROSIONAL_C)
LONGEST = 2000  # characters of an expression
_VARIABLE = re.compile(r"\[([^\[\]]*)\]")
_BAD_NAME = re.compile(r"[()\[\];\n\r]")
_ENGINE = {"pressure": "kgf/cm2", "temperature": "C"}  # the units a calculation gets them in
_LENGTHS = ("length", "comprimento")


class ExpressionError(ValueError):
    """An expression that cannot be used; its text says why, in the language of the interface."""


@dataclass(frozen=True)
class Calculation:
    name: str
    unit: str
    expression: str
    key: str = ""  # of one the interface brings

    @property
    def title(self) -> str:
        """What its column is called, without the unit."""
        return MARK + (tr("calc." + self.key) if self.key else self.name.strip())

    def uses(self, name: str) -> bool:
        """Whether it takes ``name``: a function, or one of ``PARAMETERS``."""
        return re.search(rf"\b{name}\b", _VARIABLE.sub("", self.expression)) is not None


_USG, _USL = "[Gas superficial velocity]", "[Liquid superficial velocity]"
_UG, _UL = "[Gas velocity]", "[Liquid velocity]"
_GRAVITY, _FRICTION = "[Hydrostatic term]", "[Friction term]"
#: the ones the interface brings. The mixture is that of the engine (``MasEspGas`` and ``MasEspLiq``, by the volume each
#: phase has in the pipe), for the trends and the runs that did not record it
BUILT_INS = (
    Calculation("", "C", f"{ENVELOPE}([Pressure]) - [Temperature]", SUBCOOLING),
    Calculation("", "kg/m3", "[Liquid holdup] * [Liquid density] + (1 - [Liquid holdup]) * [Gas density]",
                "mixtureDensity"),
    Calculation("", "m/s", f"{_USG} + {_USL}", "mixtureVelocity"),
    # the engine writes 0 for the velocity of a phase that is not there: no slip then
    Calculation("", "m/s", f"where(({_UG} != 0) == ({_UL} != 0), {_UG} - {_UL}, nan)", "slipVelocity"),
    # V / (1.22 C / sqrt(rho)), with rho V, of the no-slip mixture, as the mass flux: nothing is divided by V
    Calculation("", "-", f"sqrt(abs(({_USG} + {_USL}) * ({_USG} * [Gas density] + {_USL} * [Liquid density])))"
                         f" / (1.22 * {EROSIONAL_C})", "erosionalRatio"),
    Calculation("", "kgf/cm2/km", f"({_GRAVITY} + {_FRICTION}) / 98.0665", "pressureGradient"),
    Calculation("", "%", f"100 * abs({_FRICTION}) / (abs({_FRICTION}) + abs({_GRAVITY}))", "frictionShare"),
    Calculation("", "C", "[Temperature] - [Ambient temperature]", "ambientDifference"),
    Calculation("", "C", f"[Temperature] - {WAX}", "waxMargin"),
    Calculation("", "Sm3/Sm3", "[Standard free + dissolved gas volumetric flow rate]"
                               " / [Standard dead oil + water volumetric flow rate]", "gasLiquidRatio"),
)


# ---------------------------------------------------------------- the expression


@dataclass(frozen=True)
class Program:
    """An expression read: what it does, and the variables it takes, as written."""

    tree: ast.expr
    variables: tuple[str, ...]


@lru_cache(maxsize=256)
def read(expression: str) -> Program:
    """``expression`` checked, ready to be worked out."""
    if not expression.strip():
        raise ExpressionError(tr("calc.error.empty"))
    if len(expression) > LONGEST:
        raise ExpressionError(tr("calc.error.syntax"))
    names: list[str] = []

    def variable(m: re.Match[str]) -> str:
        name = m[1].strip()
        if not name:
            raise ExpressionError(tr("calc.error.syntax"))
        if name not in names:
            names.append(name)
        return f" _v{names.index(name)} "

    text = " ".join(_VARIABLE.sub(variable, expression).replace("^", "**").split())
    if re.search(r"\b_v\d+\b", _VARIABLE.sub("", expression)):
        raise ExpressionError(tr("calc.error.syntax"))
    try:
        tree = ast.parse(text, mode="eval").body
        _check(tree, len(names))
    except (SyntaxError, RecursionError, MemoryError, ValueError, OverflowError) as e:
        if isinstance(e, ExpressionError):
            raise
        raise ExpressionError(tr("calc.error.syntax")) from None
    if not names:
        raise ExpressionError(tr("calc.error.noVariable"))
    return Program(tree, tuple(names))


def _check(node: ast.expr, variables: int) -> None:
    """Only arithmetic, comparisons and the known functions pass."""
    match node:
        case ast.Constant(value=value) if isinstance(value, (int, float)) and not isinstance(value, bool):
            float(value)  # one too large for a float raises
            parts: Sequence[ast.expr] = ()
        case ast.Name(id=name):
            if name not in CONSTANTS and name not in PARAMETERS and not re.fullmatch(r"_v\d+", name):
                raise ExpressionError(tr("calc.error.name", name=name))
            parts = ()
        case ast.UnaryOp(op=ast.UAdd() | ast.USub(), operand=operand):
            parts = (operand,)
        case ast.BinOp(left=left, op=ast.Add() | ast.Sub() | ast.Mult() | ast.Div() | ast.Pow(), right=right):
            parts = (left, right)
        case ast.Compare(left=left, ops=[ast.Lt() | ast.LtE() | ast.Gt() | ast.GtE() | ast.Eq() | ast.NotEq()],
                         comparators=[right]):
            parts = (left, right)
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]):
            if name not in FUNCTIONS:
                raise ExpressionError(tr("calc.error.name", name=name))
            least, most = FUNCTIONS[name]
            if len(args) < least or (most is not None and len(args) > most):
                raise ExpressionError(tr("calc.error.arguments", name=name))
            parts = args
        case ast.Tuple():
            raise ExpressionError(tr("calc.error.comma"))
        case _:
            raise ExpressionError(tr("calc.error.syntax"))
    for part in parts:
        _check(part, variables)


def _work_out(node: ast.expr, values: Sequence[Array], envelope: Callable[[Array], Array],
              known: Mapping[str, float]) -> Any:
    import numpy as np

    def of(part: ast.expr) -> Any:
        return _work_out(part, values, envelope, known)

    match node:
        case ast.Constant(value=value):
            return np.float64(value)  # type: ignore[arg-type]  # _check let only numbers through
        case ast.Name(id=name):
            return np.float64(known[name]) if name in known else values[int(name[2:])]
        case ast.UnaryOp(op=op, operand=operand):
            return -of(operand) if isinstance(op, ast.USub) else of(operand)
        case ast.BinOp(left=left, op=op, right=right):
            return {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply, ast.Div: np.divide,
                    ast.Pow: np.power}[type(op)](of(left), of(right))
        case ast.Compare(left=left, ops=[op], comparators=[right]):
            a, b = of(left), of(right)
            told = {ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
                    ast.Eq: np.equal, ast.NotEq: np.not_equal}[type(op)](a, b)
            return np.where(np.isnan(a) | np.isnan(b), np.nan, told)
        case ast.Call(func=ast.Name(id=name), args=args):
            given = [of(a) for a in args]
            if name in ("min", "max"):
                out = given[0]
                for other in given[1:]:
                    out = (np.minimum if name == "min" else np.maximum)(out, other)
                return out
            if name == "where":
                return np.where(np.isnan(given[0]), np.nan, np.where(given[0] != 0, given[1], given[2]))
            if name == ENVELOPE:
                return envelope(np.asarray(given[0], float))
            return {"abs": np.abs, "sqrt": np.sqrt, "exp": np.exp, "ln": np.log, "log10": np.log10, "sin": np.sin,
                    "cos": np.cos, "tan": np.tan}[name](given[0])
    raise AssertionError(ast.dump(node))


def envelope_temperature(points: Sequence[tuple[float, float]], pressure: Array) -> Array:
    """The temperature (°C) of the hydrate envelope ``points`` (°C, kgf/cm²) at each pressure (kgf/cm²): on the straight
    lines drawn between its points, the hottest where it has several. Outside its pressures, that of the nearest end."""
    import numpy as np

    out = np.full(np.shape(pressure), np.nan)
    if len(points) > 1:
        ends = min(p for _t, p in points), max(p for _t, p in points)
        pressure = np.clip(pressure, *ends)  # NaN stays
    for (t0, p0), (t1, p1) in zip(points, points[1:]):
        within = (pressure >= min(p0, p1)) & (pressure <= max(p0, p1))
        at = np.full(np.shape(pressure), max(t0, t1)) if p0 == p1 else t0 + (t1 - t0) * (pressure - p0) / (p1 - p0)
        out = np.where(within, np.fmax(out, at), out)
    return out


# ---------------------------------------------------------------- over the result files


def key_of(name: str) -> str:
    """A variable's name as it is compared: without accents, case or the language it is in."""
    folded = " ".join(dat.fold(name).split())
    return _LENGTHS[0] if folded.split(" ")[0] in _LENGTHS else output_names.same(folded)


@dataclass(frozen=True)
class _Found:
    """A calculation a file has the variables for: where each of them is, and the column it gives."""

    calculation: Calculation
    program: Program
    places: tuple[int, ...]
    column: dat.Column


@dataclass(frozen=True)
class Calculator:
    """The calculations in use, the hydrate envelope chosen (°C, kgf/cm²) and the lowest subcooling given (°C): far from
    the hydrates how far does not matter, and it would flatten the chart. ``wax`` is the wax appearance
    temperature (°C) and ``erosional_c`` the constant C of API RP 14E. Two that are equal give the same."""

    calculations: tuple[Calculation, ...] = ()
    envelope: tuple[tuple[float, float], ...] = ()
    floor: float = FLOOR
    wax: float = 30.0
    erosional_c: float = 100.0
    _titles: dict[str, Calculation] = field(init=False, repr=False, compare=False, default_factory=dict)

    def __post_init__(self) -> None:
        self._titles.update({c.title: c for c in self.calculations})

    def of(self, column: str) -> Calculation | None:
        """The calculation that gives the column named ``column``; None for one the engine wrote."""
        if not column.startswith(MARK):
            return None
        return self._titles.get(dat.variable_name(dat.make_column(column)))

    def find(self, columns: Sequence[dat.Column]) -> list[_Found]:
        """The calculations ``columns`` have every variable for."""
        named: dict[str, list[int]] = {}
        for i, c in enumerate(columns):
            named.setdefault(key_of(dat.variable_name(c)), []).append(i)
        out = []
        for calculation in self.calculations:
            try:
                program = read(calculation.expression)
            except ExpressionError:
                continue
            keys = [key_of(v) for v in program.variables]
            if any(k not in named for k in keys):
                continue
            where = {columns[named[k][0]].location for k in keys if len(named[k]) == 1} - {""}
            if not where:  # only variables written at both places, or at none
                where = {columns[i].location for k in keys for i in named[k]} - {""}
            at = "C" if "C" in where or not where else "F"
            places = tuple(next((i for i in named[k] if columns[i].location == at), named[k][0]) for k in keys)
            unit = calculation.unit.strip()
            name = f"{calculation.title} ({unit or '-'})" + (f" {at}" if where else "")
            out.append(_Found(calculation, program, places, dat.Column(name, unit or "-", at if where else "")))
        return out

    def values(self, found: _Found, columns: Sequence[dat.Column], table: Array, profile: bool) -> Array:
        """The column ``found`` gives for the rows of ``table`` (one instant of a profile, or a whole trend)."""
        import numpy as np

        given = []
        for i in found.places:
            v, column = table[:, i], columns[i]
            to = _ENGINE.get(units.family(column.unit) or "")
            if to is not None and units.canonical(column.unit) != to:
                a, b = units.transform(column.unit, to)
                v = a * v + b
            if profile and column.location == "F" and found.column.location == "C" and len(v) > 1:
                v = np.append((v[:-1] + v[1:]) / 2, v[-1])
            given.append(v)
        with np.errstate(all="ignore"):
            out = np.asarray(_work_out(
                found.program.tree, given, lambda p: envelope_temperature(self.envelope, p),
                {**CONSTANTS, WAX: self.wax, EROSIONAL_C: self.erosional_c}), float)
        if found.calculation.key == SUBCOOLING:
            out = np.maximum(out, self.floor)  # NaN stays
        return np.where(np.isfinite(out), out, np.nan)

    def outside(self, ds: dat.Dataset) -> bool:
        """Whether a pressure of ``ds`` is out of the pressures of the envelope: there the end of it is used."""
        ends = [p for _t, p in self.envelope]
        for i, column in enumerate(ds.columns):
            if ends and key_of(dat.variable_name(column)) == key_of("Pressure"):
                a, b = units.transform(column.unit, _ENGINE["pressure"])
                if any(not min(ends) <= a * row[i] + b <= max(ends) for row in ds.rows if row[i] == row[i]):
                    return True
        return False

    def trend(self, ds: dat.Dataset) -> dat.Dataset:
        """``ds`` with a column more for each calculation it has the variables for."""
        import numpy as np

        found = self.find(ds.columns)
        if not found or not ds.rows:
            return ds
        table = np.array(ds.rows, dtype=float)
        more = [self.values(f, ds.columns, table, False).tolist() for f in found]
        return replace(ds, columns=[*ds.columns, *(f.column for f in found)],
                       rows=[[*row, *extra] for row, extra in zip(ds.rows, zip(*more))])

    def profiles(self, pv: dat.ProfileValues) -> dat.ProfileValues:
        """The same for every instant of a profile file."""
        import numpy as np

        columns = pv.index.columns
        found = self.find(columns)
        if not found or not pv.values:
            return pv
        values = [np.column_stack([table, *(self.values(f, columns, table, True) for f in found)]) for table in pv.values]
        ranges = dict(pv.ranges)
        for j, f in enumerate(found, len(columns)):
            spans = [(float(v.min()), float(v.max())) for t in values if (v := t[:, j][np.isfinite(t[:, j])]).size]
            if spans:
                ranges[f.column.name] = (min(a for a, _b in spans), max(b for _a, b in spans))
        index = replace(pv.index, columns=[*columns, *(f.column for f in found)])
        return dat.ProfileValues(index, values, pv.bad, ranges)


def written(pv: dat.ProfileValues) -> dat.ProfileValues:
    """``pv`` with only what the engine wrote."""
    own = [c for c in pv.index.columns if not c.name.startswith(MARK)]
    if len(own) == len(pv.index.columns):
        return pv
    return dat.ProfileValues(replace(pv.index, columns=own), [v[:, :len(own)] for v in pv.values], pv.bad,
                             {name: span for name, span in pv.ranges.items() if not name.startswith(MARK)})


# ---------------------------------------------------------------- those of the user


def problem(calculation: Calculation, others: Sequence[Calculation] = ()) -> str:
    """Why ``calculation`` cannot be used beside ``others``; empty when it can."""
    name = calculation.name.strip()
    if not name:
        return tr("calc.error.noName")
    if _BAD_NAME.search(calculation.name) or _BAD_NAME.search(calculation.unit.replace("(", "").replace(")", "")):
        return tr("calc.error.badName")
    if calculation.unit.count("(") != calculation.unit.count(")"):
        return tr("calc.error.badName")
    if any(dat.fold(calculation.title) == dat.fold(other.title) for other in (*BUILT_INS, *others)):
        return tr("calc.error.sameName", name=name)
    try:
        read(calculation.expression)
    except ExpressionError as e:
        return str(e)
    return ""


def load(library: Path) -> tuple[Calculation, ...]:
    """The calculations of the user; ``ValueError`` when their file is not one."""
    path = Path(library) / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    rows = data.get("calculations") if isinstance(data, dict) else None
    if not isinstance(rows, list) or data.get("format") != FORMAT:
        raise ValueError(tr("calc.error.file", path=str(path)))
    out = []
    for row in rows:
        texts = [row.get(k) for k in ("name", "unit", "expression")] if isinstance(row, dict) else []
        if len(texts) != 3 or not all(isinstance(t, str) for t in texts):
            raise ValueError(tr("calc.error.file", path=str(path)))
        out.append(Calculation(*map(str, texts)))
    return tuple(out)


def save(library: Path, calculations: Sequence[Calculation]) -> Path:
    path = Path(library) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"format": FORMAT, "calculations": [
        {"name": c.name.strip(), "unit": c.unit.strip(), "expression": c.expression.strip()} for c in calculations]}
    write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return path
