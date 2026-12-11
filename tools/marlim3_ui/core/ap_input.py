"""The parametric analysis input (``leituraAP.json``, schema ``docs/schemas/leituraAP.pt.json``).

The engine reads it when the model has ``configuracaoInicial.AP: true``, from the model's folder
(``configuracaoInicial.arquivoAP``, ``leituraAP.json`` by default); steady state only. It holds a
few general settings (``tipoAP``: 0 standard, 1 VFP tables; ``vfp``; ``combinacao``; …) and
*sections* of sweeps: a single object (``psep``, ``GasLift``, ``RGO-fluido0`` …) or a list of
objects that pick a model item by position among its active items (``IPR`` with ``indiceIPR``,
``BCS`` with ``indiceBCS`` …). Each sweep is a list of numbers.

Cases: with ``combinacao`` every combination of every sweep (the product of their lengths, as
``LerAP.cpp`` counts them); without it the sweeps go together, so they must all have the same length.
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

from .model import as_dict, as_list, is_active, is_obj

SCHEMA_NAME = "leituraAP.pt.json"
DEFAULT_FILE = "leituraAP.json"
GENERAL = ("tipoAP", "vfp", "combinacao", "imprimePerfil", "nthread")
VFP_REQUIRED = ("FonteLiquido", "psep", "RGO-fluido0", "BSW-fluido0")
VFP_OPTIONAL = ("FonteGas", "BCS")
# section -> the model list its index points into (positions among the active items)
MODEL_LISTS = {"IPR": "ipr", "FonteLiquido": "fonteLiquido", "FonteGas": "fonteGas", "FonteMassa": "fonteMassa",
               "BCS": "bcs", "MultiBCS": "multibcs", "BVol": "bombaVolumetrica", "DP": "deltaPressao",
               "Valvula": "valvula", "Vazamento": "fontePressao", "secaoTransversal": "secaoTransversal",
               "Condutividade": "material"}
MAX_CASES_SHOWN = 10**9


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

_SPLIT = re.compile(r"[;,\s]+")
_RANGE = re.compile(r"^(-?[\d.eE+-]+):(-?[\d.eE+-]+):(-?[\d.eE+-]+)$")


class SeriesError(ValueError):
    pass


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


def parse_series(text: str, integer: bool = False) -> list[int | float]:
    """``"10, 20 30"`` → ``[10, 20, 30]``; ``"10:50:10"`` (start:end:step) → ``[10, 20, 30, 40, 50]``.

    Raises ``SeriesError`` with the offending piece."""
    out: list[int | float] = []
    for piece in (p for p in _SPLIT.split(text.strip()) if p):
        m = _RANGE.match(piece)
        if m is None:
            out.append(_number(piece, integer))
            continue
        start, end, step = (_number(g, integer) for g in m.groups())
        if step == 0 or (end - start) / step < 0 or (end - start) / step > 10_000:
            raise SeriesError(piece)
        n = int(math.floor((end - start) / step + 1e-9)) + 1
        out += [_clean(start + i * step) for i in range(n)]
    return out


def _clean(v: float) -> int | float:
    r = round(v, 10)
    return int(r) if float(r).is_integer() and isinstance(v, int) else r


def format_series(values: Any) -> str:
    if not isinstance(values, list):
        return "" if values is None else str(values)
    return ", ".join(str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in values)


# ---------------------------------------------------------------- the file


def new() -> dict[str, Any]:
    return {"tipoAP": 0, "combinacao": True}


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
        self.dirty = False

    def change(self, fn: Callable[[dict[str, Any]], None]) -> None:
        before = copy.deepcopy(self.data)
        fn(self.data)
        if self.data != before:
            self._undo.append(before)
            self._redo.clear()
            self.dirty = True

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
    issues = _schema_issues(data, schema)
    vfp = data.get("tipoAP") == 1
    known = {s.key for s in all_sections}
    if vfp:
        for key in VFP_REQUIRED:
            if key not in data:
                issues.append(Issue(f"/{key}", "ap.issue.vfpRequired", "error", (("section", key),)))
        for key in data:
            if key in known and key not in VFP_REQUIRED and key not in VFP_OPTIONAL:
                issues.append(Issue(f"/{key}", "ap.issue.vfpNotRecommended", "warning", (("section", key),)))
    n = count(data, all_sections)
    if n.mismatch:
        issues.append(Issue("/combinacao", "ap.issue.lengths", "error"))
    if model is not None:
        issues += _model_issues(data, all_sections, model)
    return issues


def _schema_issues(data: dict[str, Any], schema: dict[str, Any]) -> list[Issue]:
    try:
        from jsonschema import Draft7Validator
    except ImportError:  # pragma: no cover - jsonschema is a dependency
        return []
    out = []
    for err in sorted(Draft7Validator(schema).iter_errors(data), key=lambda e: list(e.absolute_path)):
        pointer = "".join(f"/{p}" for p in err.absolute_path)
        out.append(Issue(pointer, err.message, "error"))
    return out


def _model_issues(data: dict[str, Any], all_sections: list[Section], model: Any) -> list[Issue]:
    out = []
    cfg = as_dict(as_dict(model).get("configuracaoInicial"))
    if cfg.get("transiente") is True:
        out.append(Issue("", "ap.issue.transient", "error"))
    if cfg.get("AP") is not True:
        out.append(Issue("", "ap.issue.notEnabled", "info"))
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
