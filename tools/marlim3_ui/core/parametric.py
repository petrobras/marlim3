"""Parametric analysis results: the cases of a VFP run (``tipoAP`` 1) or of a standard one (``tipoAP`` 0).

A VFP run (``tipoAP`` 1 in the parametric-analysis file) writes, whatever its ``vfp`` format:

* ``tabelaGenericaAP.dat``: a header naming the swept parameters (``Pressao Separador ; BSW fluido 0 ;
  …``), then one row per case: the parameter values and the bottomhole pressure (kgf/cm2 absolute),
  separated by ``;``. The engine writes the first row on the header's line, and ``-1e10`` for a case
  that failed;
* beside it, in the format chosen by ``vfp`` (IMEX ``whtsIMEX.imx``, Eclipse ``thtsEclipse.ecp`` and
  their ``new`` variants), the wellhead temperature (°C) of every case, in the same order as the rows
  of the table once the index columns are left out.

A standard run (``tipoAP`` 0) writes no such table, but per case ``N``:

* ``relacaoAP.dat``: the value of each swept parameter, one line per case and parameter
  (``3 :  indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 1 Vazao de Liquido= 4000``);
* ``sucessoAP.dat``: ``3 :  Resultado = sucesso`` (or ``falha``);
* ``resumoPermanente-seqAP-N.dat``: the steady-state summary (its columns and its "name = value" lines are
  the case's results);
* ``PERFISP-seqAP-N-T.dat`` and ``PERFISG-seqAP-N-T.dat`` (with ``imprimePerfil``): its production and
  service profiles at instant ``T``.

``read`` never raises for data problems: the table carries ``error`` and ``partial`` instead.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import dat

TABLE_FILE = "tabelaGenericaAP.dat"
RELATION_FILE = "relacaoAP.dat"  # the parameters of each case (every run; the only table of tipoAP 0)
SUCCESS_FILE = "sucessoAP.dat"
#: per ``vfp`` value (0 IMEX, 1 Eclipse, 2 IMEX new, 3 Eclipse new): the wellhead-temperature file
TEMPERATURE_FILES = ("whtsIMEX.imx", "thtsEclipse.ecp", "whtsIMEXnew.imx", "thtsEclipsenew.ecp")
#: the bottomhole-pressure file of the same format, named in the interface
PRESSURE_FILES = ("bhpsIMEX.imx", "bhpsEclipse.ecp", "bhpsIMEXnew.imx", "bhpsEclipsenew.ecp")
FORMATS = ("IMEX", "Eclipse", "IMEX (new)", "Eclipse (new)")
FAILED_BELOW = -1e9  # the engine writes -1e10 for the result of a failed case
RESULTS = (("bhp", "kgf/cm2"), ("wht", "C"))  # result key, unit
_RESULT_COLUMN_RE = re.compile(r"^(?:BHP|WHT|THT)\d+$", re.IGNORECASE)
_INDEX_RE = re.compile(r"^indice\s+(.+?)\s*=\s*(\d+)\s+(.*)$", re.IGNORECASE)
_RELATION_RE = re.compile(r"^\s*(\d+)\s*:\s*(.*?)=\s*(\S+)\s*$")
_GROUP_RE = re.compile(r"indice\s+(.+?)\s*=\s*(\d+)\s*", re.IGNORECASE)
_SUCCESS_RE = re.compile(r"^\s*(\d+)\s*:\s*Resultado\s*=\s*(\w+)", re.IGNORECASE)
_SUMMARY_RE = re.compile(r"^resumoPermanente-seqAP-(\d+)\.dat$", re.IGNORECASE)
_PROFILE_RE = re.compile(r"^PERFIS([PG])-seqAP-(\d+)-(\d+)\.dat$", re.IGNORECASE)

# (a word the folded name starts with, unit): the first match gives a parameter's unit; none, no unit.
# Correction factors ("Corr Pres Hidro") and anything else stay without one.
_UNITS: tuple[tuple[str, str], ...] = (
    ("corr", ""), ("bsw", "-"), ("rgo", "Sm3/Sm3"), ("abertura", "-"), ("cd", "-"), ("beta", "-"),
    ("titulo", "-"), ("frequencia", "Hz"), ("temp", "C"), ("pres", "kgf/cm2"),
)


@dataclass
class Parameter:
    name: str  # as the interface shows it: "Fonte Liquido 0 · Vazao de Liquido"
    raw: str  # as the file writes it
    unit: str
    values: list[float] = field(default_factory=list)  # the distinct values swept, ascending


@dataclass(frozen=True)
class Result:
    key: str  # "bhp", "wht" (VFP) or the summary's column or line (standard)
    name: str  # "" for the VFP results, which the interface names (``parametric.result.<key>``)
    unit: str


@dataclass(frozen=True)
class ProfileColumn:
    name: str  # as the file writes it: "Pressao (kgf/cm2) C"
    unit: str
    location: str  # "F" boundary, "C" cell centre


@dataclass
class ParametricTable:
    file: str
    parameters: list[Parameter] = field(default_factory=list)
    rows: list[list[float]] = field(default_factory=list)  # per case: the value of each parameter
    results: dict[str, list[float]] = field(default_factory=dict)  # result key -> per case (nan: failed)
    info: dict[str, Result] = field(default_factory=dict)  # result key -> its name and unit, in order
    failed: list[bool] = field(default_factory=list)
    format: str = ""  # IMEX, Eclipse… (from the files beside the table); "" for a standard run
    mode: str = "vfp"  # "vfp" (tipoAP 1) or "standard" (tipoAP 0)
    # standard runs: case -> line ("production", "service") -> instant -> file
    profiles: dict[int, dict[str, dict[float, str]]] = field(default_factory=dict)
    profile_columns: dict[str, list[ProfileColumn]] = field(default_factory=dict)  # line -> plottable columns
    partial: bool = False  # an incomplete last row (a run still writing)
    error: str | None = None

    @property
    def cases(self) -> int:
        return len(self.rows)

    def add_result(self, key: str, name: str, unit: str, values: list[float]) -> None:
        self.info[key] = Result(key, name, unit)
        self.results[key] = values

    def columns(self) -> list[tuple[str, str]]:
        """``(name, unit)`` of every column of ``table_rows``: the case, the parameters, the results (a VFP
        result by its key, which the interface names)."""
        return ([("#", "")] + [(p.name, p.unit) for p in self.parameters]
                + [(r.name or r.key, r.unit) for r in self.info.values()])

    def table_rows(self) -> list[list[float]]:
        """One row per case: its number, the parameter values and the results (nan where it failed)."""
        return [[float(i)] + row + [self.results[k][i] for k in self.info] for i, row in enumerate(self.rows)]

    def lines(self) -> list[str]:
        """The lines with profiles, production first."""
        found = {line for per_line in self.profiles.values() for line in per_line}
        return [line for line in ("production", "service") if line in found]

    def instants(self, line: str) -> list[float]:
        return sorted({t for per_line in self.profiles.values() for t in per_line.get(line, {})})


@dataclass(frozen=True)
class Curve:
    """The cases of one curve: every parameter but the X one held at ``fixed`` (index -> value)."""

    fixed: tuple[tuple[int, float], ...]
    xs: list[float]
    ys: list[float]


def clean_name(raw: str) -> str:
    """``indice Fonte Liquido = 0 Vazao de Liquido`` -> ``Fonte Liquido 0 · Vazao de Liquido``."""
    text = " ".join(raw.split())
    m = _INDEX_RE.match(text)
    return f"{m.group(1)} {m.group(2)} · {m.group(3)}" if m else text


def unit_of(name: str) -> str:
    """The unit of a parameter, from its name (the file gives none); "" when not known for sure."""
    words = re.findall(r"[a-z]+", dat.fold(name.rpartition(" · ")[2]))
    if words and words[0].startswith("vaz") and any(w.startswith(("liq", "gas")) for w in words[1:]):
        return "Sm3/d"  # liquid and gas rates of the sources, at standard conditions
    for word in words:
        for key, unit in _UNITS:
            if word.startswith(key):
                return unit
    return ""


def _number(text: str) -> float | None:
    return dat.cell_number(text.strip())  # the engine writes nan for a case that failed


def parse_table(text: str, file: str = "") -> ParametricTable:
    """The header and the rows of ``tabelaGenericaAP.dat`` (see the module's note)."""
    table = ParametricTable(file)
    fields = [f.strip() for f in text.replace("\r", "").replace("\n", ";").split(";")]
    names: list[str] = []
    numbers: list[float] = []
    for f in fields:
        if not f:
            continue
        value = _number(f)
        if value is None:
            if numbers:  # text after the data: not this format
                table.error = f"unexpected text: {f[:40]}"
                break
            names.append(f)
        else:
            numbers.append(value)
    if not names:
        table.error = table.error or "no header"
        return table
    width = len(names) + 1
    complete = len(numbers) // width
    table.partial = len(numbers) % width != 0
    bhp: list[float] = []
    for i in range(complete):
        row = numbers[i * width:(i + 1) * width]
        table.rows.append(row[:-1])
        failed = not math.isfinite(row[-1]) or row[-1] <= FAILED_BELOW
        table.failed.append(failed)
        bhp.append(math.nan if failed else row[-1])
    table.add_result("bhp", "", dict(RESULTS)["bhp"], bhp)
    for k, raw in enumerate(names):
        name = clean_name(raw)
        values = sorted({r[k] for r in table.rows})
        table.parameters.append(Parameter(name, raw, unit_of(name), values))
    return table


def parse_vfp_values(text: str) -> list[float]:
    """The result values of an IMEX or Eclipse table (``BHP1 BHP2 …`` or ``WHT1 …`` columns), in the order
    written: per data row, the last values (as many as the header names result columns)."""
    out: list[float] = []
    width = 0
    for line in text.replace("\r", "").split("\n"):
        tokens = line.replace("/", " ").split()
        if not tokens:
            continue
        if tokens[0].startswith(("**", "--")):
            named = [t for t in tokens if _RESULT_COLUMN_RE.match(t)]
            if named:
                width = len(named)
            continue
        if not width:
            continue
        values = [_number(t) for t in tokens]
        if len(values) < width or any(v is None for v in values):
            continue
        out.extend(float(v) for v in values[-width:] if v is not None)
    return out


def _vfp_format(folder: Path) -> int | None:
    for i, (bhp, wht) in enumerate(zip(PRESSURE_FILES, TEMPERATURE_FILES)):
        if (folder / bhp).is_file() or (folder / wht).is_file():
            return i
    return None


def read(path: str | Path) -> ParametricTable:
    """The table at ``path`` and, when the file beside it has one value per case, the wellhead temperature;
    for ``relacaoAP.dat``, the cases of a standard run (``read_standard``)."""
    path = Path(path)
    if path.name.casefold() == RELATION_FILE.casefold():
        return read_standard(path)
    try:
        text, _enc = dat.decode(path.read_bytes())
    except OSError as e:
        return ParametricTable(str(path), error=str(e))
    table = parse_table(text, str(path))
    fmt = _vfp_format(path.parent)
    if fmt is None:
        return table
    table.format = FORMATS[fmt]
    try:
        temps, _enc = dat.decode((path.parent / TEMPERATURE_FILES[fmt]).read_bytes())
    except OSError:
        return table
    values = parse_vfp_values(temps)
    if len(values) == table.cases and table.cases:
        table.add_result("wht", "", dict(RESULTS)["wht"],
                         [math.nan if failed else v for v, failed in zip(values, table.failed)])
    return table


def relation_name(text: str) -> str:
    """The parameter a ``relacaoAP.dat`` line names, as ``clean_name`` gives it for the VFP table:
    ``indice PSep = 0 Pressao Separador`` -> ``Pressao Separador``; ``indice Fonte Liquido = 0 celula Fonte 0
    indice Vazao Liq = 1 Vazao de Liquido`` -> ``Fonte Liquido 0 · Vazao de Liquido`` (the first index names
    the object, the last one the value swept)."""
    groups = list(_GROUP_RE.finditer(text))
    tail = " ".join(text[groups[-1].end():].split()) if groups else " ".join(text.split())
    if len(groups) > 1:
        return f"{' '.join(groups[0].group(1).split())} {groups[0].group(2)} · {tail}"
    return tail


def parse_relation(text: str) -> tuple[list[str], dict[int, dict[str, float]]]:
    """The parameter names, in the order written, and per case the value of each."""
    names: list[str] = []
    cases: dict[int, dict[str, float]] = {}
    for line in text.replace("\r", "").split("\n"):
        m = _RELATION_RE.match(line)
        value = _number(m.group(3)) if m else None
        if m is None or value is None:
            continue
        name = relation_name(m.group(2))
        if name not in names:
            names.append(name)
        cases.setdefault(int(m.group(1)), {})[name] = value
    return names, cases


def parse_success(text: str) -> dict[int, bool]:
    """Case -> whether it failed, from ``sucessoAP.dat``."""
    out = {}
    for line in text.replace("\r", "").split("\n"):
        m = _SUCCESS_RE.match(line)
        if m:
            out[int(m.group(1))] = dat.fold(m.group(2)) != "sucesso"
    return out


def _text(path: Path) -> str | None:
    try:
        return dat.decode(path.read_bytes())[0]
    except OSError:
        return None


def read_standard(path: str | Path) -> ParametricTable:
    """The cases of a standard (``tipoAP`` 0) run from ``relacaoAP.dat`` at ``path`` and the files beside it
    (see the module's note). A case whose summary is missing or that failed has no results (nan)."""
    path = Path(path)
    table = ParametricTable(str(path), mode="standard")
    text = _text(path)
    if text is None:
        table.error = f"cannot read {path.name}"
        return table
    names, by_case = parse_relation(text)
    if not by_case:
        table.error = "no cases"
        return table
    order = sorted(by_case)
    table.rows = [[by_case[i].get(n, math.nan) for n in names] for i in order]
    for k, name in enumerate(names):
        values = sorted({r[k] for r in table.rows if math.isfinite(r[k])})
        table.parameters.append(Parameter(name, name, unit_of(name), values))
    success_text = _text(path.parent / SUCCESS_FILE)
    failed = parse_success(success_text) if success_text is not None else {}
    summaries: dict[int, Path] = {}
    profiles: dict[int, dict[str, dict[float, str]]] = {}
    try:
        entries = sorted(path.parent.iterdir())
    except OSError:
        entries = []
    for f in entries:
        m = _SUMMARY_RE.match(f.name)
        if m:
            summaries[int(m.group(1))] = f
        m = _PROFILE_RE.match(f.name)
        if m:
            line = "production" if m.group(1).upper() == "P" else "service"
            profiles.setdefault(int(m.group(2)), {}).setdefault(line, {})[float(m.group(3))] = str(f)
    table.failed = [failed.get(i, i not in summaries) for i in order]
    table.partial = any(i not in summaries and i not in failed for i in order)  # a run still writing
    _summary_results(table, order, summaries)
    table.profiles = {order.index(i): per_line for i, per_line in profiles.items() if i in by_case}
    for line in table.lines():
        first = next(iter(sorted(next(per[line] for per in table.profiles.values() if line in per).items())))[1]
        header = dat.read_header(first)
        table.profile_columns[line] = [ProfileColumn(c.name, c.unit, c.location) for c in header.columns
                                       if not dat.is_length_column(c.name) and not dat.is_time_column(c.name)
                                       and c.unit]
    return table


def _summary_results(table: ParametricTable, order: list[int], summaries: dict[int, Path]) -> None:
    """Every column and "name = value" line of the cases' summaries, a result each (nan where missing)."""
    values: dict[str, dict[int, float]] = {}
    for n, i in enumerate(order):
        f = summaries.get(i)
        if f is None or table.failed[n]:
            continue
        ds = dat.read(f)
        row = ds.rows[0] if ds.rows else []
        for k, c in enumerate(ds.columns):
            if k < len(row):
                if c.name not in table.info:
                    table.info[c.name] = Result(c.name, dat.variable_name(c), c.unit)
                values.setdefault(c.name, {})[n] = row[k]
        for metric in ds.metrics:
            if metric.label not in table.info:
                table.info[metric.label] = Result(metric.label, metric.label, metric.unit.strip("()"))
            values.setdefault(metric.label, {})[n] = metric.value
    for key in table.info:
        table.results[key] = [values.get(key, {}).get(n, math.nan) for n in range(len(order))]


def curves(table: ParametricTable, x: int, result: str,
           chosen: dict[int, list[float]] | None = None) -> list[Curve]:
    """The curves of ``result`` against parameter ``x``: one per combination of the other parameters'
    values (``chosen[k]`` limits parameter ``k`` to some values), each with its cases sorted by X.
    Failed cases leave a gap (nan)."""
    ys_all = table.results.get(result)  # a parameter missing in a case (nan) keeps the case out
    if ys_all is None or not 0 <= x < len(table.parameters):
        return []
    others = [k for k in range(len(table.parameters)) if k != x]
    groups: dict[tuple[float, ...], list[tuple[float, float]]] = {}
    for row, y in zip(table.rows, ys_all):
        if chosen and any(k in chosen and row[k] not in chosen[k] for k in others):
            continue
        groups.setdefault(tuple(row[k] for k in others), []).append((row[x], y))
    out = []
    for key in sorted(groups):
        points = sorted(groups[key], key=lambda p: p[0])
        out.append(Curve(tuple(zip(others, key)), [p[0] for p in points], [p[1] for p in points]))
    return out


def combinations(table: ParametricTable, x: int, chosen: dict[int, list[float]]) -> int:
    """How many curves ``curves`` would draw for ``chosen``."""
    sizes = [len(chosen.get(k, p.values)) for k, p in enumerate(table.parameters) if k != x]
    return math.prod(sizes) if sizes else 1


def curve_label(table: ParametricTable, curve: Curve, only: set[int] | None = None) -> str:
    """``BSW fluido 0 = 0.5 · RGO fluido 0 = 100 Sm3/Sm3``: the values the curve holds (short names), only
    of the parameters in ``only`` when given (those that change from one curve to the next)."""
    bits = []
    for k, value in curve.fixed:
        if only is not None and k not in only:
            continue
        p = table.parameters[k]
        unit = f" {p.unit}" if p.unit and p.unit != "-" else ""
        bits.append(f"{short_name(p.name)} = {value:g}{unit}")
    return " · ".join(bits)


def short_name(name: str) -> str:
    """The last part of a cleaned name (``Vazao de Liquido``), with its object's index when there is one."""
    head, sep, tail = name.partition(" · ")
    if not sep:
        return name
    index = head.split()[-1] if head.split() and head.split()[-1].isdigit() else ""
    return f"{tail} {index}".strip() if index else tail


def first_varying(table: ParametricTable) -> int:
    """The first parameter swept over more than one value (the default X axis)."""
    return next((k for k, p in enumerate(table.parameters) if len(p.values) > 1), 0)


def matching_cases(table: ParametricTable, chosen: dict[int, list[float]]) -> list[int]:
    """The cases whose parameters all take a chosen value (``chosen[k]``; a parameter not in it: any)."""
    return [i for i, row in enumerate(table.rows) if all(row[k] in values for k, values in chosen.items())]


def case_label(table: ParametricTable, case: int, only: set[int] | None = None) -> str:
    """``Pressao Separador = 70 kgf/cm2 · …``: the case's parameters (those in ``only`` when given)."""
    return curve_label(table, Curve(tuple(enumerate(table.rows[case])), [], []), only)


__all__ = ["Curve", "ParametricTable", "Parameter", "ProfileColumn", "RELATION_FILE", "Result", "TABLE_FILE",
           "case_label", "clean_name", "combinations", "curve_label", "curves", "first_varying", "matching_cases",
           "parse_relation", "parse_success", "parse_table", "parse_vfp_values", "read", "read_standard",
           "relation_name", "short_name", "unit_of"]
