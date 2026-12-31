"""Checks the schema cannot express: ids repeated in a list, ids that point at nothing, and values that are
physically implausible (warnings only: they never block a run)."""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

from . import jsonpointer as jp
from .i18n import tr
from .jsondoc import Issue
from .references import REFS, Resolver

SOURCE = "model"


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _walk(value: Any, pointer: str = "") -> Iterator[tuple[str, Any]]:
    yield pointer, value
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, jp.child(pointer, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, jp.child(pointer, i))


def duplicate_ids(model: Any) -> list[Issue]:
    """Every list of objects with an ``id`` where two items share one: the engine sees the first only."""
    out = []
    for pointer, value in _walk(model):
        if not isinstance(value, list) or not value or not all(isinstance(it, dict) and "id" in it for it in value):
            continue
        seen: dict[Any, int] = {}
        for i, item in enumerate(value):
            ident = item["id"]
            key = float(ident) if _number(ident) else repr(ident)
            if key in seen:
                out.append(Issue(jp.child(jp.child(pointer, i), "id"),
                                 tr("check.duplicateId", id=ident, first=jp.display(jp.child(pointer, seen[key]))),
                                 "error", SOURCE))
            else:
                seen[key] = i
    return out


def dangling_references(model: Any) -> list[Issue]:
    """Ids (``indiFluidoPro``, ``idMaterial``…) that no item of their list has."""
    out = []
    resolver = Resolver()
    for pointer, value in _walk(model):
        tokens = jp.split(pointer)
        if not tokens or tokens[-1] not in REFS:
            continue
        cells = value if isinstance(value, list) else [value]
        for i, cell in enumerate(cells):
            at = jp.child(pointer, i) if isinstance(value, list) else pointer
            ref = resolver.resolve(model, pointer, cell)
            if ref is not None and ref.dangling:
                out.append(Issue(at, tr("check.dangling", id=ref.text, list=jp.display(ref.collection)), "error",
                                 SOURCE))
    return out


def implausible(model: Any) -> list[Issue]:
    """Values no pipe or run can have: warnings, never a block."""
    out = []

    def warn(pointer: str, message: str, **params: Any) -> None:
        out.append(Issue(pointer, tr(message, **params), "warning", SOURCE))

    for pointer, value in _walk(model):
        if not isinstance(value, dict):
            continue
        for k, v in value.items():
            at = jp.child(pointer, k)
            low = k.lower()
            if low.startswith("diametro") and _number(v) and v <= 0:
                warn(at, "check.positive", key=k)
            elif low.startswith("condutividade") and _number(v) and v < 0:
                warn(at, "check.negative", key=k)
            elif k in ("tempoFinal", "comprimento", "espessura") and _number(v) and v < 0:
                warn(at, "check.negative", key=k)
            elif k == "comprimentoMedido" and _number(v) and v != round(v) and \
                    jp.split(pointer)[:1] in (["tendP"], ["tendS"]):
                warn(at, "check.trendLength", length=v)  # TENDP-864.dat holds the header, TENDP-864.175.dat the data
            elif k in ("tempos", "tempo") and isinstance(v, list) and len(v) > 1 and all(_number(t) for t in v) \
                    and any(b < a for a, b in zip(v, v[1:])):
                warn(at, "check.notIncreasing", key=k)
        rough = value.get("rugosidade")
        diameter = next((value[d] for d in ("diametroInterno", "diametro") if _number(value.get(d))), None)
        if _number(rough) and diameter is not None and diameter > 0 and rough >= diameter:
            warn(jp.child(pointer, "rugosidade"), "check.roughness")
    return out


def check(model: Any) -> list[Issue]:
    if not isinstance(model, dict):
        return []
    return duplicate_ids(model) + dangling_references(model) + implausible(model)
