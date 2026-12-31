"""Permanente: the few settings of a model that matter in a steady-state run, read and written together.

Every pointer has Portuguese keys (``DocumentController.model``); the controller maps them back for an
English document. Each ``*_changes`` function returns the (pointer, value) pairs for one
``set_values`` call (one undo step), and an empty list when nothing would change.

* **Settings**: ``configuracaoInicial`` keys in two groups, the geometry (``GEOMETRY``: the service line,
  XY mode and the line origins) and the selected settings (``SELECTED``), nested ones written with their
  object when it is missing. ``START`` names each line's origin keys.
* **Flow model**: ``configuracaoInicial.tipoModeloDrift``. With the drift model, one slip correlation
  for every flow pattern (``correlacoesPorArranjo``; only the options the three patterns share are
  offered). Without it, each production duct takes the vertical or the horizontal black-box
  correlation (``correlacaoMR2``) by its inclination from the horizontal, as the XY draws it.
* **Boundary conditions**: the pressures, temperatures and flow rates of the boundary objects
  (``boundary_rows``). A steady-state run reads the first value of a time series, so a row stands for
  that value; ``adjust`` gives the changes of one operation over several rows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from . import geometry
from . import jsonpointer as jp
from .model import as_dict, finite, is_active, is_obj

CONFIG = "configuracaoInicial"
DRIFT = "tipoModeloDrift"
PATTERNS_KEY = "correlacoesPorArranjo"
PATTERNS = ("estratificado", "bolhaGolfada", "anularChurn")
SS_MODEL = "correlacaoMR2"
PRODUCTION_DUCTS = "dutosProducao"

SERVICE_LINE = "linhaGas"
XY_MODE = "modoXY"
# Each line's origin, (x, y) under configuracaoInicial: the start of its first duct with modoXY.
START: dict[str, tuple[str, str]] = {
    geometry.PRODUCTION: ("xProdInicio", "yProdInicio"),
    geometry.SERVICE: ("xServInicio", "yServInicio"),
}
# (path under configuracaoInicial, kind)
GEOMETRY: tuple[tuple[str, str], ...] = (
    (SERVICE_LINE, "bool"), (XY_MODE, "bool"),
    *((key, "number") for line in START.values() for key in line),
)
SELECTED: tuple[tuple[str, str], ...] = (
    ("Avancado/acopColAnulPermForte", "int"), ("Formacao/TempoProducao", "number"),
)

# Slip correlations every flow pattern accepts (the schema enums of the three patterns share these).
DRIFT_CORRELATIONS: tuple[tuple[int, str], ...] = (
    (0, "Choi et al."), (1, "Bhagwat & Ghajar"), (4, "Bhagwat & Ghajar (mod.)"),
)
# Black-box correlations of ``correlacaoMR2`` (proper names, the same in every language).
SS_MODELS: tuple[tuple[int, str], ...] = (
    (0, "Poettmann-Carpenter"), (1, "Baxendell-Thomas"), (2, "Fancher-Brown"), (3, "Hagedorn-Brown"),
    (4, "Duns-Ros"), (5, "Orkiszewski"), (6, "Beggs & Brill"), (7, "Mukherjee-Brill"), (8, "Aziz"), (9, "Gray"),
    (10, "Oliemans"), (11, "Dukler"), (12, "Beggs & Brill + Palmer"), (13, "Dukler, Eaton & Flanigan"),
    (14, "Dukler & Minami I"), (15, "Dukler & Minami II"), (16, "Gomez"), (51, "TUFFP UM 2026"),
)
TUFFP_MODEL = 51  # TUFFP's unified model: the engine loads it from an external library (not in the schema yet)
DEFAULT_VERTICAL, DEFAULT_HORIZONTAL, DEFAULT_ANGLE = 3, 6, 45.0  # Hagedorn-Brown, Beggs & Brill, 45°

# Boundary objects: (key, is a list, group name, quantities as (key, kind)); kind: pressure, temperature, flow
BOUNDARIES: tuple[tuple[str, bool, str, tuple[tuple[str, str], ...]], ...] = (
    ("separador", False, "separator", (("pressao", "pressure"),)),
    ("ipr", True, "ipr", (("pressaoEstatica", "pressure"), ("temperaturas", "temperature"), ("qMax", "flow"))),
    ("gasInj", False, "gasInj", (("pressaoInjecao", "pressure"), ("temperatura", "temperature"),
                                 ("vazaoGas", "flow"))),
    ("fontePressao", True, "pressureSource", (("pressao", "pressure"), ("temperatura", "temperature"))),
    ("fonteGas", True, "gasSource", (("temperatura", "temperature"), ("vazaoGas", "flow"),
                                     ("vazaoFluidoComplementar", "flow"))),
    ("fonteLiquido", True, "liquidSource", (("temperatura", "temperature"), ("vazaoLiquido", "flow"))),
    ("fonteMassa", True, "massSource", (("temperatura", "temperature"), ("vazaoMassT", "flow"),
                                        ("vazaoMassC", "flow"), ("vazaoMassG", "flow"))),
    ("CondicaoContPocInjec", False, "injector", (("presInjec", "pressure"), ("presFundo", "pressure"),
                                                 ("tempInj", "temperature"), ("vazLiq", "flow"))),
)
KINDS = ("pressure", "temperature", "flow")
OPERATIONS = ("set", "add", "multiply")


def _get(doc: Any, pointer: str) -> Any:
    node = doc
    for token in jp.split(pointer):
        if isinstance(node, dict):
            node = node.get(token)
        elif isinstance(node, list):
            i = jp.array_index(token)
            node = node[i] if i is not None and i < len(node) else None
        else:
            return None
    return node


def setting_pointer(path: str) -> str:
    return jp.join([CONFIG, *path.split("/")])


def value(doc: Any, pointer: str) -> Any:
    """The value at ``pointer`` (``None`` when missing)."""
    return _get(doc, pointer)


def set_changes(doc: Any, pointer: str, new: Any) -> list[tuple[str, Any]]:
    """Write ``new`` at ``pointer``; a missing object on the way is written whole, with the value inside."""
    if not is_obj(doc):
        return []
    old = _get(doc, pointer)
    if old is not None and old == new and type(old) is type(new):
        return []
    tokens = jp.split(pointer)
    for depth in range(1, len(tokens)):  # the first missing object on the way is written whole
        if not isinstance(_get(doc, jp.join(tokens[:depth])), (dict, list)):
            obj: Any = new
            for token in reversed(tokens[depth:]):
                obj = {token: obj}
            return [(jp.join(tokens[:depth]), obj)]
    return [(pointer, new)]


# ---- flow model

def drift_enabled(doc: Any) -> bool:
    cfg = as_dict(as_dict(doc).get(CONFIG))
    return cfg.get(DRIFT, True) is not False  # the schema default is true


def drift_correlation(doc: Any) -> int | None:
    """The slip correlation of every flow pattern; ``None`` when they differ (or one is not offered)."""
    patterns = as_dict(as_dict(as_dict(doc).get(CONFIG)).get(PATTERNS_KEY))
    found = {patterns.get(p, 1) for p in PATTERNS}  # the schema default is 1 for each pattern
    only = found.pop() if len(found) == 1 else None
    return only if only in dict(DRIFT_CORRELATIONS) else None


def drift_changes(doc: Any, correlation: int) -> list[tuple[str, Any]]:
    """The drift model on, with ``correlation`` for every flow pattern."""
    out = set_changes(doc, setting_pointer(DRIFT), True)
    patterns = _get(doc, setting_pointer(PATTERNS_KEY))
    if not is_obj(patterns):  # with the drift flag, possibly inside a configuracaoInicial written whole
        whole = set_changes(doc, setting_pointer(PATTERNS_KEY), {p: correlation for p in PATTERNS})
        if not is_obj(as_dict(doc).get(CONFIG)):  # both inside one new configuracaoInicial
            return [(jp.join([CONFIG]), {DRIFT: True, PATTERNS_KEY: {p: correlation for p in PATTERNS}})]
        return out + whole
    return out + [(setting_pointer(f"{PATTERNS_KEY}/{p}"), correlation) for p in PATTERNS
                  if patterns.get(p) != correlation]


@dataclass(frozen=True)
class DuctModel:
    pointer: str  # the duct
    label: str
    inclination: float  # degrees from the horizontal, 0 to 90
    current: Any  # its correlacaoMR2 (None when unset)


def production_ducts(doc: Any) -> list[DuctModel]:
    """Active production ducts with their inclination as the geometry draws them (angles or XY)."""
    line = geometry.build_line(doc, geometry.PRODUCTION)
    out = []
    for seg in line.segments:
        dx, dy = seg.end.x - seg.start.x, seg.end.y - seg.start.y
        incl = math.degrees(math.atan2(abs(dy), abs(dx))) if dx or dy else 0.0
        out.append(DuctModel(seg.pointer, seg.label, incl, as_dict(_get(doc, seg.pointer)).get(SS_MODEL)))
    return out


def flow_model_changes(doc: Any, vertical: int, horizontal: int, angle: float) -> list[tuple[str, Any]]:
    """Each production duct inclined ``angle`` degrees or more takes ``vertical``, the others ``horizontal``."""
    out = []
    for duct in production_ducts(doc):
        wanted = vertical if duct.inclination >= angle - 1e-9 else horizontal
        if duct.current != wanted:
            out.append((jp.child(duct.pointer, SS_MODEL), wanted))
    return out


def black_box_changes(doc: Any, vertical: int, horizontal: int, angle: float) -> list[tuple[str, Any]]:
    """``flow_model_changes`` with the drift model turned off."""
    return set_changes(doc, setting_pointer(DRIFT), False) + flow_model_changes(doc, vertical, horizontal, angle)


# ---- boundary conditions

@dataclass(frozen=True)
class Boundary:
    pointer: str  # the value a steady-state run reads (a series' first item, or the scalar)
    group: str  # BOUNDARIES group name
    item: str  # the object's label, or its id
    quantity: str  # the key, e.g. "pressaoEstatica"
    kind: str  # pressure | temperature | flow
    value: float | None
    active: bool
    owner: str  # the boundary object (for ``ativo``)
    series: int  # values in the series (0 for a scalar)


def _item_label(obj: dict[str, Any], index: int | None) -> str:
    label = obj.get("rotulo")
    if isinstance(label, str) and label.strip():
        return label.strip()
    ident = obj.get("id", index)
    return "" if ident is None else str(ident)


def boundary_rows(doc: Any) -> list[Boundary]:
    """Every boundary value the model has (keys it does not have are not added)."""
    rows: list[Boundary] = []
    if not is_obj(doc):
        return rows
    for key, many, group, quantities in BOUNDARIES:
        raw = doc.get(key)
        objects = list(enumerate(raw)) if many and isinstance(raw, list) else ([(None, raw)] if not many else [])
        for index, obj in objects:
            if not is_obj(obj):
                continue
            owner = jp.join([key] if index is None else [key, index])
            for q, kind in quantities:
                v = obj.get(q)
                if isinstance(v, list):
                    if not v:
                        continue
                    pointer, first, series = jp.child(owner, q) + "/0", v[0], len(v)
                elif finite(v):
                    pointer, first, series = jp.child(owner, q), v, 0
                else:
                    continue
                rows.append(Boundary(pointer, group, _item_label(obj, index), q, kind,
                                     float(first) if finite(first) else None, is_active(obj), owner, series))
    return rows


def adjust(rows: list[Boundary], operation: str, amount: float) -> list[tuple[str, Any]]:
    """One operation over ``rows``: ``set`` to ``amount``, ``add`` it, or ``multiply`` by it."""
    if operation not in OPERATIONS or not finite(amount):
        raise ValueError(operation)
    out: list[tuple[str, Any]] = []
    for row in rows:
        if operation == "set":
            new = amount
        elif row.value is None:
            continue
        else:
            new = row.value + amount if operation == "add" else row.value * amount
        new = tidy(new)
        if row.value is None or not math.isclose(new, row.value, rel_tol=0, abs_tol=0):
            out.append((row.pointer, new))
    return out


def tidy(v: float) -> float | int:
    """Whole numbers as integers, others without float noise (0.1 * 3 → 0.3)."""
    r = float(f"{v:.12g}")
    return int(r) if r.is_integer() and abs(r) < 1e15 else r
