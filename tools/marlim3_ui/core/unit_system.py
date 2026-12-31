"""The units the interface shows: the engine reads and writes fixed units; the interface converts.

The model file, the files handed to the engine and the engine's results stay in the engine's units (each
input's unit is the ``unit`` of its schema entry; each result column carries its own). Between them and the
screen sits one ``UnitSystem``: a **preset** (``engine``: every value as the engine has it; ``si``: metric;
``field``: oilfield units) and per-quantity **overrides** (pressure in bar, everything else SI…).

* A value is shown converted (``to_display``) and converted back only when it is edited (``from_display``),
  so untouched values keep the file's exact text; a converted value is tidied to 12 significant digits, or
  the few more a typed value needs to read back as it was typed.
* A typed value may carry its own unit (``parse``: ``"10 bar"``, ``"50 °F"``), converted from it.
* ``sm3/d`` measures liquid and gas alike: the quantity follows the name of what it measures (``hint``).
* A temperature *difference* (a subcooling, a temperature step: ``is_difference``) converts by the factor
  only: 2 °C of subcooling is 3.6 °F, not 35.6 °F.
* Numbers use a decimal point and lists a comma, in every language and preset: ``30,5`` is two values.
* Pressures are absolute. Units the engine uses with no common alternative (a valve's Cv, ppm, a salinity)
  are shown as they are.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field, replace
from typing import Any

from . import dat, units
from .presentation import CellError, format_cell, parse_number

# quantity -> its family of units (``core.units.FAMILIES``); the order of the Preferences table
QUANTITIES: dict[str, str] = {
    "length": "length", "diameter": "length", "pressure": "pressure", "temperature": "temperature", "time": "time",
    "velocity": "velocity", "massflow": "massflow", "volflow": "volflow", "stdliquid": "stdflow",
    "stdgas": "stdflow", "gor": "gor", "fraction": "fraction", "density": "density", "viscosity": "viscosity",
    "power": "power", "frequency": "frequency", "angle": "angle", "volume": "volume", "mass": "mass",
    "gradient": "gradient", "conductivity": "conductivity", "heattransfer": "heattransfer",
    "specificheat": "specificheat", "expansion": "expansion", "compressibility": "compressibility",
    "productivity": "productivity", "surfacetension": "surfacetension", "permeability": "permeability",
}
ENGINE, SI, FIELD = "engine", "si", "field"
PRESETS: dict[str, dict[str, str]] = {
    ENGINE: {},  # every value in the engine's own unit
    SI: {"length": "m", "diameter": "m", "pressure": "bar", "temperature": "C", "time": "s", "velocity": "m/s",
         "massflow": "kg/s", "volflow": "m3/d", "stdliquid": "Sm3/d", "stdgas": "Sm3/d", "gor": "Sm3/Sm3", "fraction": "m3/m3",
         "density": "kg/m3", "viscosity": "cP", "power": "kW", "frequency": "Hz", "angle": "degree",
         "volume": "m3", "mass": "kg", "gradient": "bar/m", "conductivity": "W/(m.K)",
         "heattransfer": "W/(m2.K)", "specificheat": "J/(kg.K)", "expansion": "1/K", "compressibility": "1/bar",
         "productivity": "(Sm3/d)/bar", "surfacetension": "N/m", "permeability": "mD"},
    FIELD: {"length": "ft", "diameter": "in", "pressure": "psi", "temperature": "F", "time": "s", "velocity": "ft/s",
            "massflow": "lb/s", "volflow": "bbl/d", "stdliquid": "STB/d", "stdgas": "Mscf/d", "gor": "scf/STB",
            "fraction": "m3/m3", "density": "lb/ft3", "viscosity": "cP", "power": "hp", "frequency": "Hz",
            "angle": "degree", "volume": "bbl", "mass": "lb", "gradient": "psi/ft",
            "conductivity": "Btu/(h.ft.F)", "heattransfer": "Btu/(h.ft2.F)", "specificheat": "Btu/(lb.F)",
            "expansion": "1/F", "compressibility": "1/psi", "productivity": "(STB/d)/psi", "surfacetension": "dyn/cm",
            "permeability": "mD"},
}
DIGITS = 12  # significant digits a converted value keeps
NOISE = 1e-12  # relative to the terms of a conversion, below this it is zero (32 °F is 0 °C, not 7e-15)
_GAS = re.compile(r"g[aá]s", re.IGNORECASE)
_DIAMETER = re.compile(r"di[aâ]metr|diameter|rugosidade|roughness|espessura|thickness", re.IGNORECASE)
_EFFICIENCY = re.compile(r"(?<!co)eff?ic", re.IGNORECASE)  # eficiencia, eficLiq, efficiency; not coeficiente
# names of temperature differences: subcooling (Subresfriamento), steps (miniTabDinDt, dT), deltas
_DIFFERENCE = re.compile(r"subresfriamento|subcooling|superaquecimento|superheat|delta|Δ|diferen[cç]a|difference|dindt"
                         r"|(?:^|[^a-z])(?:dt|margin|margem)(?:$|[^a-z])", re.IGNORECASE)
_TYPED = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?)\s*((?:1/)?[^\d\s,;.+-].*?)?\s*$")


class UnitError(ValueError):
    """A typed unit the interface does not know, or one of another quantity."""


def quantity_of(unit: str | None, hint: str = "") -> str | None:
    """The quantity ``unit`` measures. ``hint``, the name of the value, tells the gas of the liquid standard flow
    rates and the diameters (roughness, thickness) of the other lengths; an efficiency in % is none: it is no
    volume fraction, and stays in %."""
    fam = units.family(unit)
    if fam is None:
        return None
    if fam == "stdflow":
        return "stdgas" if _GAS.search(hint or "") else "stdliquid"
    if fam == "length":
        return "diameter" if _DIAMETER.search(hint or "") else "length"
    if fam == "fraction" and _EFFICIENCY.search(hint or ""):
        return None
    return next((q for q, f in QUANTITIES.items() if f == fam), None)


def is_difference(unit: str | None, hint: str = "") -> bool:
    """A temperature named as a difference (``Subresfriamento``, ``miniTabDinDt``): converted without offset."""
    return units.family(unit) == "temperature" and bool(_DIFFERENCE.search(hint or ""))


def tidy(value: float, scale: float | None = None, digits: int = DIGITS) -> float | int:
    """A converted value without the noise of the conversion (12 significant digits); ``scale``: the size of
    the terms it was computed from, so a value that is only their rounding error is zero."""
    if not math.isfinite(value):
        return value
    if scale is not None and abs(value) <= NOISE * scale:
        return 0
    r = float(f"{value:.{digits}g}")
    return int(r) if r.is_integer() and abs(r) < 1e15 else r


@dataclass
class UnitSystem:
    preset: str = ENGINE
    overrides: dict[str, str] = field(default_factory=dict)  # quantity -> unit

    def unit_for(self, quantity: str) -> str | None:
        """The unit chosen for ``quantity`` (None: as the engine has it)."""
        unit = self.overrides.get(quantity) or PRESETS.get(self.preset, {}).get(quantity)
        return unit if unit and units.canonical(unit) else None

    def display_unit(self, engine_unit: str | None, hint: str = "") -> str | None:
        """The unit a value in ``engine_unit`` is shown in; None when it is shown as it is."""
        q = quantity_of(engine_unit, hint)
        unit = self.unit_for(q) if q else None
        if unit is None or units.canonical(unit) == units.canonical(engine_unit):
            return None
        return unit

    def shown(self, engine_unit: str | None, hint: str = "") -> str:
        """The unit's text on screen (with its symbol: °C for degC)."""
        unit = self.display_unit(engine_unit, hint)
        return units.label(unit or engine_unit)

    def to_display(self, value: float, engine_unit: str | None, hint: str = "") -> float | int:
        unit = self.display_unit(engine_unit, hint)
        if unit is None or engine_unit is None:
            return value
        return _convert(value, engine_unit, unit, is_difference(engine_unit, hint))

    def from_display(self, value: float, engine_unit: str | None, hint: str = "",
                     typed: str | None = None, difference: bool = False) -> float | int:
        """A value typed on screen (in ``typed``, else in the unit shown) in the engine's unit.

        ``difference``: an amount added to a value (also when ``hint`` names a difference)."""
        if engine_unit is None or not units.canonical(engine_unit):
            if typed:
                raise UnitError(typed)
            return value
        source = typed or self.display_unit(engine_unit, hint)
        if source is None:
            return value
        if units.canonical(source) is None or units.family(source) != units.family(engine_unit):
            raise UnitError(source)
        return _engine_value(value, source, engine_unit, difference or is_difference(engine_unit, hint))

    @property
    def converts(self) -> bool:
        return bool(self.overrides) or bool(PRESETS.get(self.preset))


def _convert(value: float, src: str, dst: str, difference: bool, digits: int = DIGITS) -> float | int:
    a, b = units.transform(src, dst, difference)
    return tidy(a * float(value) + b, abs(a * float(value)) + abs(b), digits)


def _engine_value(value: float, source: str, engine_unit: str, difference: bool) -> float | int:
    """``value``, typed in ``source``, in the engine's unit: with the fewest digits (12 or more) that read back
    as what was typed (9.1 STB/d is 1.446784383845 Sm3/d: with 12 digits it would read 9.09999999997)."""
    typed = tidy(float(value))
    stored: float | int = 0
    for digits in range(DIGITS, 18):  # 17 digits tell any two numbers apart
        stored = _convert(value, source, engine_unit, difference, digits)
        if _convert(stored, engine_unit, source, difference) == typed:
            break
    return stored


def parse(text: str) -> tuple[str, str | None]:
    """``"10 bar"`` → ``("10", "bar")``; a plain number → ``(text, None)``. The number is still text (the
    caller parses it). A decimal comma is no number: ``1,5 psi`` is not parsed."""
    m = _TYPED.match(text or "")
    if not m or not m.group(2):
        return text, None
    return m.group(1), m.group(2)


def display_value(value: Any, engine_unit: str | None, hint: str = "", system: UnitSystem | None = None) -> Any:
    """A stored value in the unit shown: a number, or a list of numbers; anything else as it is."""
    system = system or current()
    if system.display_unit(engine_unit, hint) is None:
        return value
    if _is_number(value):
        return system.to_display(value, engine_unit, hint)
    if isinstance(value, list) and value and all(_is_number(v) for v in value):
        return [system.to_display(v, engine_unit, hint) for v in value]
    return value


def display_text(value: Any, engine_unit: str | None, hint: str = "", system: UnitSystem | None = None) -> str:
    """A stored value as a cell shows it: numbers (and lists of numbers) in the unit shown."""
    return format_cell(display_value(value, engine_unit, hint, system))


def engine_text(text: str, engine_unit: str | None, hint: str = "", system: UnitSystem | None = None,
                previous: Any = None) -> str:
    """Text typed in a cell (in the unit shown, or with its own unit: ``10 bar``) as the engine's text.

    A comma separates the values of a list, in every preset (``30,5`` is two values, never 30.5). Text that
    is not a number, or a list of numbers, is returned as typed (the editor explains what is wrong); a unit
    of another quantity raises ``UnitError``. ``previous``: the stored value; a value (or list element) whose
    shown text did not change keeps it exactly, so an edit does not rewrite what was not touched."""
    system = system or current()
    number, typed = parse(text)
    if typed is None and system.display_unit(engine_unit, hint) is None:
        return text
    try:
        value = parse_number(number)
    except CellError:
        value = None
    if value is not None:
        if typed is None and _is_number(previous) and _same(previous, value, engine_unit, hint, system):
            return format_cell(previous)
        return format_cell(system.from_display(value, engine_unit, hint, typed))
    if typed is None:  # a list, in the unit shown
        try:
            values = json.loads("[" + text.strip() + "]")
        except ValueError:
            return text
        if values and all(_is_number(v) for v in values):
            old = previous if isinstance(previous, list) else []
            return format_cell([old[i] if i < len(old) and _is_number(old[i])
                                and _same(old[i], v, engine_unit, hint, system)
                                else system.from_display(v, engine_unit, hint) for i, v in enumerate(values)])
    return text


def _same(stored: Any, shown: float, engine_unit: str | None, hint: str, system: UnitSystem) -> bool:
    """``shown`` is what ``stored`` reads on screen (the user did not change it)."""
    return format_cell(system.to_display(stored, engine_unit, hint)) == format_cell(shown) or \
        system.to_display(stored, engine_unit, hint) == shown


def engine_number(text: str, engine_unit: str | None, hint: str = "", system: UnitSystem | None = None,
                  difference: bool = False) -> float | int | None:
    """A number typed in a field (in the unit shown, or ``10 bar``) in the engine's unit; ``None`` if not a number.

    ``difference``: an amount added to a value, so a temperature step of 1 °F is 5/9 °C, not -17.2 °C."""
    system = system or current()
    number, typed = parse(text)
    try:
        value = parse_number(number)
    except CellError:
        return None
    if value is None:
        return None
    return system.from_display(value, engine_unit, hint, typed, difference)


def shown_dataset(ds: dat.Dataset, system: UnitSystem | None = None) -> dat.Dataset:
    """``ds`` with its columns and metrics in the units shown (names say so: ``Pressao (bar) C``); the
    dataset itself when nothing is converted. Its CSV and copies are then in the units shown too."""
    system = system or current()
    convert = [system.display_unit(c.unit, dat.variable_name(c)) for c in ds.columns]
    metric_units = [m.unit[1:-1] if m.unit.startswith("(") and m.unit.endswith(")") else m.unit for m in ds.metrics]
    metric_to = [system.display_unit(u, m.label) for u, m in zip(metric_units, ds.metrics)]
    if not any(convert) and not any(metric_to):
        return ds
    columns = []
    for c, to in zip(ds.columns, convert):
        if to is None:
            columns.append(c)
            continue
        head, sep, tail = c.name.rpartition(f"({c.unit})")
        name = f"{head}({units.label(to)}){tail}" if sep else c.name
        columns.append(replace(c, name=name, unit=units.label(to)))
    rows = _converted_rows(ds, convert)
    metrics = [replace(m, value=system.to_display(m.value, u, m.label),
                       unit=f"({units.label(to)})" if m.unit.startswith("(") else units.label(to))
               if to else m for m, u, to in zip(ds.metrics, metric_units, metric_to)]
    return replace(ds, columns=columns, rows=rows, metrics=metrics)


def _converted_rows(ds: dat.Dataset, convert: list[str | None]) -> list[list[float]]:
    """The rows with each converted column through its ``a * x + b``, worked out once per column."""
    width = len(ds.columns)
    steps = [units.transform(c.unit, to, is_difference(c.unit, dat.variable_name(c))) if to and c.unit else None
             for c, to in zip(ds.columns, convert)]
    columns = [list(col) for col in zip(*(r[:width] for r in ds.rows))] if ds.rows else []
    for j, step in enumerate(steps):
        if step is None or j >= len(columns):
            continue
        a, b = step
        columns[j] = [tidy(a * v + b, abs(a * v) + abs(b)) for v in columns[j]]
    return [list(r) + row[width:] for r, row in zip(zip(*columns), ds.rows)] if columns else [list(r) for r in ds.rows]


def titled(name: str, engine_unit: str | None, hint: str = "") -> str:
    """A header: ``name (unit)``, in the unit shown; ``name`` alone for a value without one."""
    return f"{name} ({current().shown(engine_unit, hint or name)})" if engine_unit else name


def measure(value: float, engine_unit: str, hint: str = "", decimals: int = 3) -> str:
    """A value with its unit, for a sentence: ``1234.5 m``, in the unit shown."""
    system = current()
    return f"{format_cell(tidy(round(system.to_display(value, engine_unit, hint), decimals)))} " \
           f"{system.shown(engine_unit, hint)}"


def key_of(pointer: str) -> str:
    """The last key of ``pointer`` that is not an index: the name that tells a gas flow from a liquid one."""
    names = [t for t in pointer.split("/") if t and not t.isdigit()]
    return names[-1] if names else ""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_current = UnitSystem()


def current() -> UnitSystem:
    return _current


def set_current(system: UnitSystem) -> None:
    global _current
    _current = system


__all__ = ["ENGINE", "FIELD", "PRESETS", "QUANTITIES", "SI", "UnitError", "UnitSystem", "current", "display_text",
           "display_value", "engine_number", "engine_text", "is_difference", "key_of", "measure", "shown_dataset", "parse",
           "quantity_of", "set_current", "tidy", "titled"]
