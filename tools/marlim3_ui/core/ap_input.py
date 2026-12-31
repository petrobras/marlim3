"""The parametric analysis input (``leituraAP.json``, schema ``docs/schemas/leituraAP.pt.json``).

The engine reads it when the model has ``configuracaoInicial.AP: true``, from the model's folder
(``configuracaoInicial.arquivoAP``, ``leituraAP.json`` by default); steady state only. It holds a
few general settings (``tipoAP``: 0 standard, 1 VFP tables; ``vfp``; ``combinacao``; …) and
*sections* of sweeps: a single object (``psep``, ``GasLift``, ``RGO-fluido0`` …) or a list of
objects that pick a model item by position among its active items (``IPR`` with ``indiceIPR``,
``BCS`` with ``indiceBCS`` …). Each sweep is a list of numbers.

Cases: with ``combinacao`` every combination of every sweep (the product of their lengths, as
``LerAP.cpp`` counts them); without it the sweeps go together, so they must all have the same length.

The file is always in the engine's units (``sweep_unit``); the interface shows and reads the values in the
units of Preferências (``shown_series``, ``typed_series``).
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import numbers
from . import unit_system as us
from .model import as_dict, as_list, is_active, is_obj

SCHEMA_NAME = "leituraAP.pt.json"
DEFAULT_FILE = "leituraAP.json"
GENERAL = ("tipoAP", "vfp", "combinacao", "imprimePerfil", "nthread")
DEFAULT_VFP = "VFP.json"  # the name offered for a new VFP file beside a model whose AP file is not one
# What a VFP table varies: the four it always needs and, at most, one artificial lift quantity
VFP_SWEEPS = {"FonteLiquido": "vazLiq", "psep": "pressao", "RGO-fluido0": "RGO", "BSW-fluido0": "BSW"}
VFP_LIFT = {"FonteGas": "vazGas", "BCS": "frequencia"}
# vfp -> the tables the engine writes: bottom-hole pressures and outlet temperatures
VFP_FILES = {0: ("bhpsIMEX.imx", "whtsIMEX.imx"), 1: ("bhpsEclipse.ecp", "thtsEclipse.ecp"),
             2: ("bhpsIMEXnew.imx", "whtsIMEXnew.imx"), 3: ("bhpsEclipsenew.ecp", "thtsEclipsenew.ecp")}
# section -> the model list its index points into (positions among the active items)
MODEL_LISTS = {"IPR": "ipr", "FonteLiquido": "fonteLiquido", "FonteGas": "fonteGas", "FonteMassa": "fonteMassa",
               "BCS": "bcs", "MultiBCS": "multibcs", "BVol": "bombaVolumetrica", "DP": "deltaPressao",
               "Valvula": "valvula", "Vazamento": "fontePressao", "secaoTransversal": "secaoTransversal",
               "Condutividade": "material"}
# Section -> sweep -> the unit the engine takes the values in (the AP schema declares none). ``LerAP.cpp`` puts
# them in the model as they are, so it is the unit of the model's key, but for two: ``BVol.capacidade`` is in m³
# (the model's key is in cm³) and ``FonteGas.vazComp`` a fraction (ppm in the model). Not here: no unit.
SWEEP_UNITS: dict[str, dict[str, str]] = {
    "IPR": {"presEstatica": "kgf/cm2", "tempRes": "degC", "IP": "(sm3/d)/(kgf/cm2)", "II": "(sm3/d)/(kgf/cm2)",
            "qMax": "sm3/d"},
    "GasLift": {"vazGas": "sm3/d", "presInj": "kgf/cm2", "temperatura": "degC"},
    "psep": {"pressao": "kgf/cm2"},
    "FonteLiquido": {"temperatura": "degC", "vazLiq": "sm3/d"},
    "FonteGas": {"temperatura": "degC", "vazGas": "sm3/d", "vazComp": "m3/m3"},
    "FonteMassa": {"temperatura": "degC", "vazaoProd": "kg/s", "VazaoComp": "kg/s", "VazaoGas": "kg/s"},
    "BCS": {"frequencia": "Hz"},
    "MultiBCS": {"frequencia": "Hz"},
    "BVol": {"frequencia": "Hz", "capacidade": "m3"},
    "DP": {"deltapressao": "kgf/cm2"},
    "Vazamento": {"pressao": "kgf/cm2", "temperatura": "degC"},
    "secaoTransversal": {"DiamIntMaior": "m", "DiamIntMenor": "m", "Rugosidade": "m"},
    "Condutividade": {"condutividade": "W/m.K"},
    "pentrada": {"pressao": "kgf/cm2", "temperatura": "degC"},
    "vazpentrada": {"pressao": "kgf/cm2", "temperatura": "degC", "vazMass": "kg/s"},
    "RGO-fluido0": {"RGO": "Sm3/Sm3"},
    "BSW-fluido0": {"BSW": "m3/m3"},
    "pocoInjetor": {"pressaoInj": "kgf/cm2", "pressaoFinal": "kgf/cm2", "temperatura": "degC", "vazao": "sm3/d"},
}
MAX_CASES_SHOWN = 10**9
MAX_SERIES = 10_000  # values one start:end:step or start::end::multiplier may give


@dataclass(frozen=True)
class Section:
    key: str
    multiple: bool  # a list of objects, each choosing a model item by index
    index_key: str | None
    sweeps: tuple[str, ...]
    required: tuple[str, ...]  # keys that must be there
    description: str
    integer_sweeps: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Issue:
    pointer: str
    message: str  # i18n key or a schema message
    severity: str = "error"  # error | warning | info
    args: tuple[tuple[str, Any], ...] = ()


@dataclass
class Count:
    cases: int
    sweeps: int  # how many sweeps (lists) take part
    mismatch: bool = False  # grouped sweeps of different lengths


def sections(schema: dict[str, Any]) -> list[Section]:
    """The sweep sections of the schema, in its order."""
    out = []
    for key, sub in as_dict(schema.get("properties")).items():
        kind = sub.get("type")
        if kind not in ("object", "array"):
            continue
        body = as_dict(sub.get("items")) if kind == "array" else sub
        props = as_dict(body.get("properties"))
        index = next((k for k in props if k.startswith("indice")), None) if kind == "array" else None
        sweeps = tuple(k for k in props if k != index)
        integers = frozenset(k for k in sweeps if as_dict(as_dict(props[k]).get("items")).get("type") == "integer")
        out.append(Section(key, kind == "array", index, sweeps, tuple(as_list(body.get("required"))),
                           str(sub.get("description", "")), integers))
    return out


# ---------------------------------------------------------------- series text

_NUM = numbers.NUMBER
_SPLIT = re.compile(r"[;,\s]+")
_COLONS = re.compile(r"\s*(:+)\s*")
_STEPS = re.compile(rf"({_NUM}):({_NUM}):({_NUM})")
_TIMES = re.compile(rf"({_NUM})::({_NUM})::({_NUM})")
_ONLY_NUMBERS = re.compile(rf"\s*{_NUM}(?:[\s,;:]+{_NUM})*\s*")
_WITH_UNIT = re.compile(rf"\s*({_NUM}(?:[\s,;:]+{_NUM})*)\s*((?:1/)?[^\d\s,;:.+-].*?)\s*")


class SeriesError(ValueError):
    pass


class DecimalComma(SeriesError):
    """``1,5`` in a series: 1.5, or 1 and 5 (``numbers``)."""


def _number(text: str, integer: bool) -> int | float:
    try:
        value = float(text)
    except ValueError:
        raise SeriesError(text) from None
    if not math.isfinite(value):
        raise SeriesError(text)
    if integer:
        if not value.is_integer():
            raise SeriesError(text)
        return int(value)
    return int(value) if value.is_integer() and "." not in text and "e" not in text.lower() else value


def _pieces(text: str) -> list[str]:
    return [p for p in _SPLIT.split(_COLONS.sub(r"\1", text.strip())) if p]


def split_unit(text: str) -> tuple[str, str | None]:
    """``"10:50:10 psi"`` → ``("10:50:10", "psi")``: the values, and the unit typed after them."""
    m = None if _ONLY_NUMBERS.fullmatch(text) else _WITH_UNIT.fullmatch(text)  # "1e3" has no unit "e3"
    return (m.group(1), m.group(2)) if m else (text, None)


def has_range(text: str) -> bool:
    """Whether a ``start:end:step`` or a ``start::end::multiplier`` is among the values typed."""
    return any(_STEPS.fullmatch(p) or _TIMES.fullmatch(p) for p in _pieces(split_unit(text)[0]))


def parse_series(text: str, integer: bool = False) -> list[int | float]:
    """``"10, 20 30"`` → ``[10, 20, 30]``; ``"10:50:10"`` (start:end:step) → ``[10, 20, 30, 40, 50]``;
    ``"1::1000::10"`` (start::end::multiplier) → ``[1, 10, 100, 1000]``.

    Raises ``SeriesError`` with the offending piece, ``DecimalComma`` when it is a ``1,5``."""
    if (comma := numbers.ambiguous(text)) is not None:
        raise DecimalComma(comma)
    out: list[int | float] = []
    for piece in _pieces(text):
        if m := _STEPS.fullmatch(piece):
            out += _steps(piece, *(_number(g, integer) for g in m.groups()))
        elif m := _TIMES.fullmatch(piece):
            start, end, factor = m.groups()  # the multiplier may be 1.5 where the values are whole
            out += _multiples(piece, _number(start, integer), _number(end, integer), _number(factor, False), integer)
        else:
            out.append(_number(piece, integer))
    return out


def _steps(piece: str, start: float, end: float, step: float) -> list[int | float]:
    """start, start + step … up to ``end``."""
    if step == 0 or not 0 <= (end - start) / step <= MAX_SERIES:
        raise SeriesError(piece)
    n = int(math.floor((end - start) / step + 1e-9)) + 1
    return [_clean(start + i * step) for i in range(n)]


def _multiples(piece: str, start: float, end: float, factor: float, integer: bool) -> list[int | float]:
    """start, start × factor, start × factor² … up to ``end``: a multiplier below 1 goes down."""
    if factor <= 0 or factor == 1 or start * end <= 0:
        raise SeriesError(piece)
    count = math.log(end / start) / math.log(factor)
    if not -1e-9 <= count <= MAX_SERIES:
        raise SeriesError(piece)
    values = [us.tidy(start * factor**i) for i in range(int(math.floor(count + 1e-9)) + 1)]
    if integer and not all(isinstance(v, int) for v in values):
        raise SeriesError(piece)
    return values


def _clean(v: float) -> int | float:
    r = round(v, 10)
    return int(r) if float(r).is_integer() and isinstance(v, int) else r


def sweep_unit(section: str, sweep: str) -> str | None:
    """The engine's unit of ``sweep`` in ``section`` (None: a factor, an index, a coefficient)."""
    return SWEEP_UNITS.get(section, {}).get(sweep)


def typed_series(text: str, unit: str | None = None, hint: str = "", integer: bool = False,
                 previous: Any = None) -> list[int | float]:
    """A series typed in the unit shown, or with its own (``10:50:10 psi``), in the engine's ``unit``.

    The steps and multiples are those of the values typed (10, 20, 30 psi), converted one by one. A value
    whose text is in ``previous`` already keeps the number stored. Raises ``SeriesError``, or ``us.UnitError``
    for a unit of another quantity."""
    text, typed = split_unit(text)
    values = parse_series(text, integer)
    system = us.current()
    if typed is None and system.display_unit(unit, hint) is None:
        return values
    stored = {}
    if typed is None and isinstance(previous, list):
        stored = {format_series([system.to_display(v, unit, hint)]): v for v in previous if _is_number(v)}
    return [stored[key] if (key := format_series([v])) in stored else system.from_display(v, unit, hint, typed)
            for v in values]


def shown_series(values: Any, unit: str | None = None, hint: str = "") -> str:
    """A stored series as a cell shows it: in the unit chosen in Preferências."""
    system = us.current()
    if isinstance(values, list) and system.display_unit(unit, hint) is not None:
        values = [system.to_display(v, unit, hint) if _is_number(v) else v for v in values]
    return format_series(values)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_series(values: Any) -> str:
    if not isinstance(values, list):
        return "" if values is None else str(values)
    return ", ".join(str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in values)


# ---------------------------------------------------------------- the file


def new(vfp: bool = False) -> dict[str, Any]:
    return {"tipoAP": 1, "vfp": 1, "combinacao": True, "nthread": 1} if vfp else {"tipoAP": 0, "combinacao": True}


def is_vfp(data: Any) -> bool:
    """The file builds VFP tables (``tipoAP`` 1)."""
    return bool(as_dict(data).get("tipoAP") == 1)


def as_vfp(data: dict[str, Any]) -> dict[str, Any]:
    """``data`` set to build VFP tables, which need every combination of the sweeps."""
    return {**data, "tipoAP": 1, "combinacao": True}


def load(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def dumps(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def model_file(model: Any, model_path: Path | None) -> Path | None:
    """Where the engine looks for the AP file of ``model`` (saved at ``model_path``)."""
    if model_path is None:
        return None
    name = as_dict(as_dict(model).get("configuracaoInicial")).get("arquivoAP")
    return Path(model_path).parent / (name if isinstance(name, str) and name.strip() else DEFAULT_FILE)


class History:
    """The edited AP data with undo and redo (snapshots: the file is small)."""

    def __init__(self, data: dict[str, Any] | None = None):
        self.data: dict[str, Any] = data if data is not None else new()
        self._undo: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []
        self._aside: dict[str, tuple[Any, list[str]]] = {}  # sections taken out: the value, the keys then in the file
        self.dirty = False

    def change(self, fn: Callable[[dict[str, Any]], None]) -> None:
        before = copy.deepcopy(self.data)
        fn(self.data)
        if self.data != before:
            self._undo.append(before)
            self._redo.clear()
            self.dirty = True

    def take_out(self, key: str) -> None:
        """Remove section ``key`` from the file, keeping its values for ``put_back``."""
        if key in self.data:
            self._aside[key] = (copy.deepcopy(self.data[key]), list(self.data))
            self.change(lambda data: data.pop(key))

    def put_back(self, key: str, empty: Any) -> None:
        """Section ``key`` in the file again, with the values and in the place it had; ``empty`` when it was
        not there before."""
        if key in self.data:
            return
        value, order = self._aside.pop(key, (empty, []))

        def apply(data: dict[str, Any]) -> None:
            data[key] = value
            after = order[order.index(key) + 1:] if key in order else []
            for k in [k for k in data if k in after]:
                data[k] = data.pop(k)

        self.change(apply)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.data)
        self.data = self._undo.pop()
        self.dirty = True
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.data)
        self.data = self._redo.pop()
        self.dirty = True
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)


# ---------------------------------------------------------------- cases and checks


def series_of(data: dict[str, Any], all_sections: list[Section]) -> list[tuple[str, list[Any]]]:
    """Every sweep in the file: (pointer, values)."""
    out = []
    for s in all_sections:
        value = data.get(s.key)
        items = [(f"/{s.key}/{i}", v) for i, v in enumerate(as_list(value))] if s.multiple else (
            [(f"/{s.key}", value)] if is_obj(value) else [])
        for ptr, item in items:
            for k in s.sweeps:
                if isinstance(as_dict(item).get(k), list):
                    out.append((f"{ptr}/{k}", item[k]))
    return out


def lift_of(data: dict[str, Any]) -> str | None:
    """The section of the artificial lift quantity a VFP file varies (the first, if it has both)."""
    return next((key for key in VFP_LIFT if key in data), None)


def vfp_series(data: dict[str, Any], all_sections: list[Section]) -> list[tuple[str, list[Any]]]:
    """The columns of a VFP file: what its tables vary, empty where there are no values yet, then any other sweep."""
    lift = lift_of(data)
    wanted = [*VFP_SWEEPS.items(), *([(lift, VFP_LIFT[lift])] if lift else [])]
    multiple = {s.key for s in all_sections if s.multiple}
    found = dict(series_of(data, all_sections))
    own = {f"/{key}/0/{sweep}" if key in multiple else f"/{key}/{sweep}": None for key, sweep in wanted}
    return [(p, found.pop(p, [])) for p in own] + list(found.items())


def put_values(data: dict[str, Any], section: Section, pointer: str, row: int, values: list[Any],
               replace: int = 1) -> None:
    """``values`` in the place of ``replace`` values of the sweep at ``pointer``, from ``row`` on (after the last
    one: added). The section, its item and the sweep are made when missing; a sweep left without values goes."""
    tokens = pointer.strip("/").split("/")
    if section.multiple:
        items = data.get(section.key) or []
        while len(items) <= int(tokens[1]):
            items.append({section.index_key: len(items)} if section.index_key else {})
        owner = items[int(tokens[1])]
    else:
        items = owner = data.get(section.key) or {}
    series = list(owner.get(tokens[-1]) or [])
    series[row:row + replace] = values
    if series:
        owner[tokens[-1]] = series
        data[section.key] = items
    else:
        owner.pop(tokens[-1], None)


def drop_empty(data: dict[str, Any], section: Section) -> None:
    """Remove from ``section`` the items without a sweep, and the section once nothing is left."""
    value = data.get(section.key)
    if section.multiple:
        value = data[section.key] = [i for i in as_list(value) if any(k in as_dict(i) for k in section.sweeps)]
    if not value or not section.multiple and not any(k in as_dict(value) for k in section.sweeps):
        data.pop(section.key, None)


def count(data: dict[str, Any], all_sections: list[Section]) -> Count:
    lengths = [len(v) for _p, v in series_of(data, all_sections)]
    if not lengths:
        return Count(0, 0)
    if data.get("combinacao", True) is not False:
        return Count(math.prod(lengths), len(lengths))
    return Count(lengths[0], len(lengths), mismatch=len(set(lengths)) > 1)


def active_items(model: Any, list_key: str) -> list[dict[str, Any]]:
    """The items the engine keeps (active ones), in order: what an AP index counts."""
    return [i for i in as_list(as_dict(model).get(list_key)) if is_obj(i) and is_active(i)]


def item_label(item: dict[str, Any]) -> str:
    for k in ("rotulo", "id"):
        if k in item:
            return f"{k} {item[k]}" if k == "id" else str(item[k])
    return ""


def check(data: dict[str, Any], schema: dict[str, Any], all_sections: list[Section], model: Any = None) -> list[Issue]:
    """Problems of the AP file: the schema's, the VFP rules, the grouped lengths, and indexes the model lacks."""
    empty = _without_values(data, all_sections)
    axes = {**VFP_SWEEPS, **VFP_LIFT} if is_vfp(data) else {}
    issues = [Issue(ptr, "ap.issue.noValues", "error", (("keys", axes.get(s.key) or ", ".join(s.sweeps)),))
              for ptr, s in empty.items()]
    issues += _schema_issues(data, schema, empty)
    if is_vfp(data):
        issues += _vfp_issues(data, all_sections)
    n = count(data, all_sections)
    if n.mismatch:
        issues.append(Issue("/combinacao", "ap.issue.lengths", "error"))
    if model is not None:
        issues += _model_issues(data, all_sections, model)
    return issues


def _vfp_issues(data: dict[str, Any], all_sections: list[Section]) -> list[Issue]:
    """What the VFP tables need, and what they have no axis for."""
    out = [Issue(f"/{key}", "ap.issue.vfpRequired", "error", (("section", key),))
           for key in VFP_SWEEPS if key not in data]
    for s in all_sections:
        if s.key in data and s.key not in VFP_SWEEPS and s.key not in VFP_LIFT:
            out.append(Issue(f"/{s.key}", "ap.issue.vfpNotRecommended", "warning", (("section", s.key),)))
    if all(key in data for key in VFP_LIFT):
        out.append(Issue("", "ap.issue.vfpLift", "warning", (("sections", ", ".join(VFP_LIFT)),)))
    sweeps = [p for p, _v in series_of(data, all_sections)]
    if any(p.startswith("/FonteLiquido/") for p in sweeps) and "/FonteLiquido/0/vazLiq" not in sweeps:
        out.append(Issue("/FonteLiquido/0", "ap.issue.vfpLiquid", "error"))  # the engine sizes the table by it
    axes = {p for p, _v in vfp_series(data, all_sections)[:len(VFP_SWEEPS) + bool(lift_of(data))]}
    for p in sweeps:
        if p not in axes and p.split("/")[1] in (*VFP_SWEEPS, lift_of(data)):
            out.append(Issue(p, "ap.issue.vfpExtra", "warning"))
    return out


def _without_values(data: dict[str, Any], all_sections: list[Section]) -> dict[str, Section]:
    """The sections (or their items) in the file with no sweep yet, by pointer."""
    out = {}
    for s in all_sections:
        value = data.get(s.key)
        items = {f"/{s.key}/{i}": v for i, v in enumerate(as_list(value))} if s.multiple else {f"/{s.key}": value}
        out.update({ptr: s for ptr, item in items.items() if is_obj(item) and not any(k in item for k in s.sweeps)})
    return out


def _schema_issues(data: dict[str, Any], schema: dict[str, Any], empty: dict[str, Section]) -> list[Issue]:
    """The schema's errors, but the missing sweeps of the sections in ``empty``: they have a message of their own."""
    try:
        from jsonschema import Draft7Validator
    except ImportError:  # pragma: no cover - jsonschema is a dependency
        return []
    out = []
    for err in sorted(Draft7Validator(schema).iter_errors(data), key=lambda e: list(e.absolute_path)):
        pointer = "".join(f"/{p}" for p in err.absolute_path)
        if pointer in empty and (err.validator == "anyOf" or err.validator == "required"
                                 and err.message.startswith(tuple(repr(k) for k in empty[pointer].sweeps))):
            continue
        out.append(Issue(pointer, err.message, "error"))
    return out


def _model_issues(data: dict[str, Any], all_sections: list[Section], model: Any) -> list[Issue]:
    out = []
    cfg = as_dict(as_dict(model).get("configuracaoInicial"))
    if cfg.get("transiente") is True:
        out.append(Issue("", "ap.issue.transient", "error"))
    if cfg.get("AP") is not True:
        out.append(Issue("", "ap.issue.notEnabled", "info"))
    threads: Any = data.get("nthread")
    if _is_number(threads) and threads > 1 and cfg.get("paralelizaAP") is not True:
        out.append(Issue("/nthread", "ap.issue.serial", "info", (("n", threads),)))
    for s in all_sections:
        list_key = MODEL_LISTS.get(s.key)
        if not s.multiple or s.index_key is None or list_key is None:
            continue
        n = len(active_items(model, list_key))
        for i, item in enumerate(as_list(data.get(s.key))):
            index = as_dict(item).get(s.index_key)
            if isinstance(index, int) and not isinstance(index, bool) and not 0 <= index < n:
                out.append(Issue(f"/{s.key}/{i}/{s.index_key}", "ap.issue.index", "warning",
                                 (("index", index), ("list", list_key), ("count", n))))
    return out


@dataclass
class Summary:
    count: Count
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")
