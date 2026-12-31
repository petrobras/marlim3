"""Saída: what a run writes, profiles and trends (rules for Modelos › Saída and the XY trend marks).

Every pointer has Portuguese keys; each ``*_changes`` gives the (pointer, value) pairs of one
``set_values`` (one undo step).

* **Profiles** (``perfilProducao``, ``perfilServico``): the instants (``tempo``, transient runs) come from
  a sampling plan, rows of *from this instant, every this many seconds*, up to ``tempo.tempoFinal``
  (``profile_times``); the variables are the object's boolean keys.
* **Trends** (``tendP``, ``tendS``): points on the production or service line (``comprimentoMedido``,
  measured length from the line's start in input order, and ``dt``), each with its own boolean
  variables. ``distribute`` spreads new points evenly along a line.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from typing import Any

from . import geometry
from . import jsonpointer as jp
from .i18n import tr
from .model import as_dict, finite, is_active, is_obj
from .steady import set_changes

PROFILES = {"production": "perfilProducao", "service": "perfilServico"}
TRENDS = {"production": "tendP", "service": "tendS"}
LINES = {"production": geometry.PRODUCTION, "service": geometry.SERVICE}
NOT_VARIABLES = frozenset({"ativo", "tempo", "titulo", "correlacaoBB", "comprimentoMedido", "dt", "rotulo", "id",
                           "dadosParafina"})
DEFAULT_INTERVAL = 600.0  # s, the proposal for a transient model without a plan
MAX_INSTANTS = 100_000
DEFAULT_DT = 10.0  # s, trend points added without one to copy


def is_transient(doc: Any) -> bool:
    return as_dict(as_dict(doc).get("configuracaoInicial")).get("transiente") is True


def final_time(doc: Any) -> float | None:
    v = as_dict(as_dict(doc).get("tempo")).get("tempoFinal")
    return float(v) if finite(v) else None


def variable_keys(schema_props: list[str], types: dict[str, str | None]) -> list[str]:
    """The boolean keys of an output object, in the schema's order."""
    return [k for k in schema_props if k not in NOT_VARIABLES and types.get(k) == "boolean"]


# ---- profiles


class TooManyInstants(ValueError):
    """A plan of more than ``MAX_INSTANTS`` profiles; ``count`` is what it asks for."""

    def __init__(self, count: int):
        super().__init__(f"{count} instants")
        self.count = count


def profile_times(plan: list[tuple[float, float]], final: float) -> list[float]:
    """Instants from 0 to ``final``: each row ``(from, every)`` holds until the next row's ``from``.

    The first row starts at 0 whatever its ``from``; ``final`` is always the last instant. ``TooManyInstants``
    when they would be more than ``MAX_INSTANTS``: a cut plan would leave most of the simulation out."""
    rows = sorted((float(a), float(b)) for a, b in plan if finite(a) and finite(b) and b > 0)
    if not rows or not finite(final) or final <= 0:
        return [0.0]
    out: list[float] = []
    starts = [0.0, *(max(a, 0.0) for a, _b in rows[1:])]
    ends = [min(a, final) for a, _b in rows[1:]] + [final]
    count = sum(max(end - start, 0.0) / every for start, end, (_a, every) in zip(starts, ends, rows))
    if count > MAX_INSTANTS:
        raise TooManyInstants(math.ceil(count) + 1 if math.isfinite(count) else sys.maxsize)
    for start, end, (_a, every) in zip(starts, ends, rows):
        t = start
        while t < end - 1e-9:
            if not out or t > out[-1] + 1e-9:
                out.append(tidy(t))
            t += every
    if not out or abs(out[-1] - final) > 1e-9:
        out.append(tidy(final))
    return out


def default_plan(doc: Any) -> list[tuple[float, float]]:
    """A plan read back from the model's ``tempo`` of the production profile, else 600 s for a transient one."""
    for key in PROFILES.values():
        times = as_dict(as_dict(doc).get(key)).get("tempo")
        if isinstance(times, list) and len(times) > 2 and all(finite(t) for t in times):
            return plan_of([float(t) for t in times])
    return [(0.0, DEFAULT_INTERVAL)] if is_transient(doc) else []


def plan_of(times: list[float]) -> list[tuple[float, float]]:
    """The rows that describe ``times`` (a new row where the interval changes; the last interval may be
    shorter, cut by the final time)."""
    out: list[tuple[float, float]] = []
    for a, b in zip(times[:-2], times[1:-1]):
        step = tidy(b - a)
        if step > 0 and (not out or not math.isclose(out[-1][1], step, rel_tol=1e-6)):
            out.append((tidy(a), step))
    if not out and len(times) >= 2:
        out.append((tidy(times[0]), tidy(times[1] - times[0])))
    return out


def times_changes(doc: Any, which: list[str], times: list[float]) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for w in which:
        out += set_changes(doc, jp.join([PROFILES[w], "tempo"]), times)
    return out


def flags_changes(doc: Any, base: str, keys: list[str], on: bool) -> list[tuple[str, Any]]:
    """``keys`` of the object at ``base`` set to ``on`` (the object written whole when missing)."""
    obj = _get(doc, base)
    if not is_obj(obj):
        return set_changes(doc, base, {k: on for k in keys}) if on else []
    return [(jp.child(base, k), on) for k in keys if obj.get(k) is not on]


def flags(doc: Any, base: str) -> dict[str, bool]:
    obj = _get(doc, base)
    return {k: v for k, v in obj.items() if isinstance(v, bool)} if is_obj(obj) else {}


# ---- trends


@dataclass(frozen=True)
class TrendPoint:
    pointer: str
    index: int
    label: str
    length: float | None  # comprimentoMedido
    dt: float | None
    active: bool
    variables: tuple[str, ...]  # the keys set to true


def trend_points(doc: Any, line: str) -> list[TrendPoint]:
    key = TRENDS[line]
    raw = as_dict(doc).get(key) if is_obj(doc) else None
    out = []
    for i, item in enumerate(raw if isinstance(raw, list) else []):
        if not is_obj(item):
            continue
        cm, dt = item.get("comprimentoMedido"), item.get("dt")
        raw_label = item.get("rotulo")
        label = raw_label if isinstance(raw_label, str) else ""
        on = tuple(k for k, v in item.items() if v is True and k not in NOT_VARIABLES)
        out.append(TrendPoint(jp.join([key, i]), i, label, float(cm) if finite(cm) else None,
                              float(dt) if finite(dt) else None, is_active(item), on))
    return out


def line_length(doc: Any, line: str) -> float:
    built = geometry.build_line(doc, LINES[line])
    return built.total_length if built.usable else 0.0


def distribute(length: float, count: int) -> list[float]:
    """``count`` measured lengths spread evenly inside a line, ends included (one point: the end)."""
    if count <= 0 or length <= 0:
        return []
    if count == 1:
        return [round(length)]
    # whole metres: the engine names a trend file's header and its data differently for a fractional length
    # (TENDP-864.dat and TENDP-864.175.dat), so such a point would show no data
    return sorted({round(length * i / (count - 1)) for i in range(count)})


def new_items(doc: Any, line: str, lengths: list[float], template: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The points ``new_points`` appends, alone."""
    return new_points(doc, line, lengths, template)[0][1][-len(lengths):] if lengths else []


def new_points(doc: Any, line: str, lengths: list[float], template: dict[str, Any] | None) -> list[tuple[str, Any]]:
    """Append points at ``lengths`` (copying ``template``'s variables and ``dt``) to ``tendP``/``tendS``."""
    key = TRENDS[line]
    raw = as_dict(doc).get(key)
    items = list(raw) if isinstance(raw, list) else []
    base = {k: v for k, v in (template or {}).items() if isinstance(v, bool) and k != "ativo"}
    if not base:
        base = {"pressao": True, "temperatura": True}
    dt = (template or {}).get("dt")
    used = {i.get("id") for i in items if is_obj(i)}
    next_id = max([v for v in used if isinstance(v, int)] + [-1]) + 1
    for n, cm in enumerate(lengths):
        item: dict[str, Any] = {"id": next_id + n, "comprimentoMedido": cm, "dt": dt if finite(dt) else DEFAULT_DT,
                                "rotulo": f"{cm:g} m", "ativo": True}
        item.update(base)
        items.append(item)
    return [(jp.join([key]), items)]


def remove_points(doc: Any, line: str, indexes: list[int]) -> list[tuple[str, Any]]:
    key = TRENDS[line]
    raw = as_dict(doc).get(key)
    if not isinstance(raw, list):
        return []
    drop = set(indexes)
    return [(jp.join([key]), [v for i, v in enumerate(raw) if i not in drop])]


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


def tidy(v: float) -> float | int:
    r = float(f"{v:.10g}")
    return int(r) if r.is_integer() and abs(r) < 1e15 else r


def trend_marks(doc: Any, production: geometry.Line | None, service: geometry.Line | None) -> list[Any]:
    """The active trend points placed on their lines (``equipment.Accessory``, keys ``tendP``/``tendS``), at
    the cell centre the engine records, as the XY places its symbols."""
    from .equipment import Accessory, locate

    marks = []
    for which, line in (("production", production), ("service", service)):
        if line is None or not line.usable:
            continue
        for p in trend_points(doc, which):
            if not p.active or p.length is None:
                continue
            at = locate(line, p.length, "center", which == "production")
            if at is None:
                continue
            raw = _get(doc, p.pointer)
            requested = {k: raw.get(k) for k in ("rotulo", "comprimentoMedido", "dt")} if is_obj(raw) else {}
            requested[tr("out.vars.title")] = ", ".join(p.variables)
            marks.append(Accessory(TRENDS[which], p.pointer, LINES[which], at.s, at.x, at.y, "center", requested))
    return marks
