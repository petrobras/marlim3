"""What changed between two models: the values that are not the same, whatever the order of the keys, the language the
file is in or the way a number is written.

Both models have Portuguese keys (``parse_model``). The items of a list (ducts, materials, valves…) are paired by
their identifier or by what they hold, whichever tells the smaller difference: a duct put in the middle of the line is one
item more, not a change in each of those after it. A list of numbers (a schedule, a curve) is one value. A property written
in one model only, with the value the schema gives it, is no change: the engine takes the same.
"""

from __future__ import annotations

import difflib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from . import jsonpointer as jp
from .model import is_obj
from .schema import SchemaIndex

CHANGED, ADDED, REMOVED, ORDER = "changed", "added", "removed", "order"
NAMES = ("id", "rotulo")  # what tells an item of a list from the others


@dataclass(frozen=True)
class Change:
    kind: str
    pointer_a: str  # in each model; where it would be, in the one without it
    pointer_b: str
    where: tuple[str, ...]  # the items of lists it is in, as a person tells them (``2``, ``Fundo``)
    a: Any = None
    b: Any = None
    default: str = ""  # the side, ``a`` or ``b``, that has no value: what is here is the schema's

    @property
    def section(self) -> str:
        """The root key."""
        return jp.split(self.pointer_b or self.pointer_a)[0]

    @property
    def key(self) -> str:
        """The property, from the item it is in: ``condicoesIniciais.tempExterna``; "" for a whole item."""
        tokens = jp.split(self.pointer_b or self.pointer_a)[1:]
        last = max((i for i, t in enumerate(tokens) if t.isdigit()), default=-1)
        return ".".join(tokens[last + 1:])


def compare(a: Any, b: Any, schema: SchemaIndex | None = None) -> list[Change]:
    """The changes from ``a`` to ``b``, in the order of the schema and then of the models."""
    found = list(_values(a, b, "", "", (), schema))
    order = {name: i for i, name in enumerate(schema.property_names(""))} if schema is not None else {}
    return sorted(found, key=lambda c: order.get(c.section, len(order)))


def same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-15)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same, a, b))
    if is_obj(a) and is_obj(b):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    return type(a) is type(b) and bool(a == b)


def _values(a: Any, b: Any, pa: str, pb: str, where: tuple[str, ...], schema: SchemaIndex | None) -> Iterable[Change]:
    if is_obj(a) and is_obj(b):
        for key in [*a, *(k for k in b if k not in a)]:
            ka, kb = jp.child(pa, key), jp.child(pb, key)
            if key in a and key in b:
                yield from _values(a[key], b[key], ka, kb, where, schema)
            else:
                yield from _one_side(key in b, a.get(key), b.get(key), ka, kb, where, schema)
    elif _of_objects(a) and _of_objects(b) and (a or b):
        yield from _items(a, b, pa, pb, where, schema)
    elif not same(a, b):
        yield Change(CHANGED, pa, pb, where, a, b)


def _one_side(in_b: bool, a: Any, b: Any, pa: str, pb: str, where: tuple[str, ...],
              schema: SchemaIndex | None) -> Iterable[Change]:
    """A key of one of the models."""
    value = b if in_b else a
    help_ = schema.help(pb if in_b else pa) if schema is not None else None
    if value in ([], {}):
        return
    if _of_objects(value):  # each of its items
        yield from _items(a or [], b or [], pa, pb, where, schema)
    elif help_ is not None and help_.has_default and not isinstance(value, (dict, list)):
        if not same(value, help_.default):
            yield Change(CHANGED, pa, pb, where, help_.default if in_b else a, b if in_b else help_.default,
                         "a" if in_b else "b")
    else:
        yield Change(ADDED if in_b else REMOVED, pa, pb, where, a, b)


def _of_objects(value: Any) -> bool:
    return isinstance(value, list) and all(map(is_obj, value))


Pairs = list[tuple[int | None, int | None]]


def _items(a: list[Any], b: list[Any], pa: str, pb: str, where: tuple[str, ...],
           schema: SchemaIndex | None) -> list[Change]:
    ways = [w for w in (_by_name(a, b), _by_content(a, b)) if w is not None]
    told = [_told(pairs, a, b, pa, pb, where, schema) for pairs in ways]
    return min(told, key=lambda changes: sum(map(_weight, changes)))


def _weight(change: Change) -> float:
    """A whole item is more of a change than one of its values, and less than all of them; another number for an item
    is less of one."""
    return 3 if change.kind in (ADDED, REMOVED) else 0.5 if change.key == "id" else 1


def _told(pairs: Pairs, a: list[Any], b: list[Any], pa: str, pb: str, where: tuple[str, ...],
          schema: SchemaIndex | None) -> list[Change]:
    out: list[Change] = []
    for i, j in pairs:
        ia, jb = jp.child(pa, str(i if i is not None else len(a))), jp.child(pb, str(j if j is not None else len(b)))
        if i is None and j is not None:
            out.append(Change(ADDED, ia, jb, (*where, label(b[j], j)), None, b[j]))
        elif j is None and i is not None:
            out.append(Change(REMOVED, ia, jb, (*where, label(a[i], i)), a[i], None))
        elif i is not None and j is not None:
            out += _values(a[i], b[j], ia, jb, (*where, label(b[j], j)), schema)
    both = [i for i, j in pairs if i is not None and j is not None]
    if both != sorted(both):
        out.append(Change(ORDER, pa, pb, where, [label(a[i], i) for i in sorted(both)], [label(a[i], i) for i in both]))
    return out


def label(item: Any, index: int) -> str:
    """How a person tells an item of a list: its label, its identifier, or its place."""
    names = [str(item[k]).strip() for k in reversed(NAMES) if is_obj(item) and item.get(k) not in (None, "")]
    return names[0] if names else f"#{index + 1}"


def _by_name(a: list[Any], b: list[Any]) -> Pairs | None:
    """Items with the same identifier, or label; None when they do not tell the items of a list apart."""
    for key in NAMES:
        ka, kb = ([_name(item.get(key)) for item in items] for items in (a, b))
        if all(ka) and all(kb) and len(set(ka)) == len(ka) and len(set(kb)) == len(kb):
            return [*((ka.index(k) if k in ka else None, j) for j, k in enumerate(kb)),
                    *((i, None) for i, k in enumerate(ka) if k not in kb)]
    return None


def _name(value: Any) -> str:
    return "" if value is None else str(value)


def _by_content(a: list[Any], b: list[Any]) -> Pairs:
    """Items that hold the same (their identifiers apart), in order; between two of them, one after the other."""
    wa, wb = ([json.dumps({k: v for k, v in item.items() if k != "id"}, sort_keys=True) for item in items]
              for items in (a, b))
    out: Pairs = []
    for _tag, i0, i1, j0, j1 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        n = min(i1 - i0, j1 - j0)
        out += [(i0 + k, j0 + k) for k in range(n)]
        out += [(i, None) for i in range(i0 + n, i1)]
        out += [(None, j) for j in range(j0 + n, j1)]
    return out
