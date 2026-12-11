"""Transientes: every input of a model that changes over simulated time, as series to plot.

Two shapes of schedule are read:

* a ``tempo`` list with value lists of the same length (``master1.abertura``, ``bcs[0].frequencia``,
  ``separador.pressao``, the time-step table ``tempo.tempos``/``dtmax``…), as the timeline reads them
  (``core/timeline.py``);
* paired keys ``tempo<Name>`` and ``<name>`` (``ipr[0].tempoPressaoEstatica`` with ``pressaoEstatica``,
  ``tempoip`` with ``ip``).

Only numeric columns whose value changes are kept. The engine ramps linearly between rows and holds the
last value, so a series is drawn through its points and carried to ``tempoFinal``. Units come from the
schema (``unit`` of the series' items), filled in by the caller.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from . import jsonpointer as jp
from . import timeline as tl
from .model import finite, is_active, is_obj

PREFIX = "tempo"


@dataclass(frozen=True)
class Series:
    owner: str  # the object's pointer ("/master1", "/ipr/0")
    label: str  # the object's label ("master1", "ipr[0]")
    key: str  # the column ("abertura")
    pointer: str  # the column's pointer
    times: tuple[float, ...]
    values: tuple[float, ...]
    unit: str = ""
    group: str = field(default="")  # the model key ("master1", "ipr")

    @property
    def name(self) -> str:
        return f"{self.label} · {self.key}"


def _numeric_changing(values: list[Any]) -> bool:
    if not values or not all(finite(v) and not isinstance(v, bool) for v in values):
        return False
    return any(abs(float(v) - float(values[0])) > 1e-12 * max(1.0, abs(float(values[0]))) for v in values)


def _paired(owner: str, label: str, group: str, raw: dict[str, Any]) -> list[Series]:
    out = []
    lowered = {k.lower(): k for k in raw}
    for key, times in raw.items():
        if not key.startswith(PREFIX) or key == PREFIX or not isinstance(times, list):
            continue
        name = lowered.get(key[len(PREFIX):].lower())
        values = raw.get(name) if name else None
        if not isinstance(values, list) or len(values) != len(times) or not all(finite(t) for t in times):
            continue
        if _numeric_changing(values):
            out.append(Series(owner, label, name or "", jp.child(owner, name or ""),
                              tuple(float(t) for t in times), tuple(float(v) for v in values), group=group))
    return out


def series(doc: Any) -> list[Series]:
    """The changing inputs of a model with Portuguese keys, in model order."""
    if not is_obj(doc):
        return []
    out: list[Series] = []
    for track in tl.build(doc).tracks:
        if track.event:
            continue
        for j, column in enumerate(track.columns):
            values = [row[j] for row in track.rows]
            if _numeric_changing(values):
                out.append(Series(track.pointer, track.label, column, jp.child(track.pointer, column), track.times,
                                  tuple(float(v) for v in values), group=track.key))
    seen = {s.pointer for s in out}
    for key, value in doc.items():
        if key in tl.OUTPUT_KEYS or key.endswith("_reserva"):
            continue
        items = ([(v, jp.join([key, i]), f"{key}[{i}]") for i, v in enumerate(value) if is_obj(v)]
                 if isinstance(value, list) else [(value, jp.join([key]), key)] if is_obj(value) else [])
        for raw, pointer, label in items:
            if is_active(raw):
                out += [s for s in _paired(pointer, label, key, raw) if s.pointer not in seen]
    return out


def with_units(found: list[Series], unit_of: Callable[[str], str]) -> list[Series]:
    """``unit_of(pointer)`` gives the unit of a series' items (``""`` when the schema has none)."""
    return [replace(s, unit=unit_of(s.pointer + "/0") or unit_of(s.pointer) or "") for s in found]


def by_unit(found: list[Series]) -> list[tuple[str, list[Series]]]:
    """Series grouped by unit, in the order units first appear (one chart each)."""
    groups: dict[str, list[Series]] = {}
    for s in found:
        groups.setdefault(s.unit, []).append(s)
    return list(groups.items())


def extended(s: Series, final: float | None) -> tuple[list[float], list[float]]:
    """The points of ``s`` with the last value held to ``final`` (when later)."""
    xs, ys = list(s.times), list(s.values)
    if final is not None and xs and final > xs[-1]:
        xs.append(final)
        ys.append(ys[-1])
    return xs, ys
