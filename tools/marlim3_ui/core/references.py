"""Keys that hold the id of an item in another list, and the label of that item.

The schema does not say which list an id points to (``ipr/indiFluidoPro`` →
``fluidosProducao``), so the interface keeps the table below until the schema
carries it (a future ``x-ref``). A reference shows as ``2 · Corte do poço``:
the stored value stays the id.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence
from typing import Any

from . import jsonpointer as jp

# key -> pointer of the list whose items carry the "id"
REFS: dict[str, str] = {
    "indiFluidoPro": "/fluidosProducao",
    "indFluidoPro": "/fluidosProducao",
    "indFluido": "/fluidosProducao",
    "idMaterial": "/material",
    "idCorte": "/secaoTransversal",
    "indSecTrans": "/secaoTransversal",
    "idFormacao": "/configuracaoInicial/Formacao/Propriedades",
}
SEP = " · "
_SUMMARY_KEYS = {"/fluidosProducao": (("api", "API"), ("rgo", "RGO"), ("bsw", "BSW"))}


@dataclass(frozen=True)
class Target:
    id: Any
    pointer: str  # the referenced item
    label: str  # "" when the item has no rotulo and no summary


@dataclass(frozen=True)
class Reference:
    collection: str
    value: Any
    target: Target | None  # None: no item has this id (dangling)

    @property
    def dangling(self) -> bool:
        """No item has this id (the UI marks the cell with a warning icon and says why in its tooltip)."""
        return self.target is None

    @property
    def text(self) -> str:
        """Cell text: ``2 · Corte do poço``; only the id (``2``) when nothing has it."""
        if self.target is None:
            return _fmt(self.value)
        return _fmt(self.value) + (SEP + self.target.label if self.target.label else "")


def _fmt(v: Any) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _same_id(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return False
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return False


def _label(collection: str, item: dict[str, Any]) -> str:
    rotulo = item.get("rotulo")
    if isinstance(rotulo, str) and rotulo.strip():
        return rotulo.strip()
    pairs: Sequence[tuple[str, str]] | None = _SUMMARY_KEYS.get(collection)
    if pairs is None:  # first scalar fields other than id
        pairs = [(k, k) for k, v in item.items() if k != "id" and isinstance(v, (int, float, str))
                 and not isinstance(v, bool)][:2]
    bits = [f"{name} {_fmt(item[k])}" for k, name in pairs if k in item and not isinstance(item[k], (list, dict))]
    return SEP.join(bits)


class Resolver:
    """Looks references up in one document value; the index is rebuilt when the value object changes."""

    def __init__(self) -> None:
        self._value_id: int | None = None
        self._index: dict[str, list[Target]] = {}

    def _targets(self, value: Any, collection: str) -> list[Target]:
        if id(value) != self._value_id:
            self._value_id, self._index = id(value), {}
        if collection not in self._index:
            ok, items = jp_get(value, collection)
            found = []
            if ok and isinstance(items, list):
                for i, item in enumerate(items):
                    if isinstance(item, dict) and "id" in item:
                        found.append(Target(item["id"], jp.child(collection, i), _label(collection, item)))
            self._index[collection] = found
        return self._index[collection]

    def choices(self, value: Any, key: str) -> list[Target]:
        """Every item the key may point to (for the editor's list)."""
        collection = REFS.get(key)
        return self._targets(value, collection) if collection and value is not None else []

    def resolve(self, value: Any, pointer: str | None, cell: Any) -> Reference | None:
        """The reference at ``pointer`` holding ``cell``; None when the key is not a reference."""
        if value is None or not pointer:
            return None
        key = jp.split(pointer)[-1] if jp.split(pointer) else ""
        collection = REFS.get(key)
        if collection is None or isinstance(cell, (bool, list, dict)) or cell is None or cell == "":
            return None
        target = next((t for t in self._targets(value, collection) if _same_id(t.id, cell)), None)
        return Reference(collection, cell, target)


def users(value: Any, item_pointer: str) -> list[str]:
    """Pointers of the references to the item at ``item_pointer`` (a fluid, a material…): what a delete
    would leave pointing at nothing."""
    collection = jp.parent(item_pointer) or ""
    keys = {k for k, c in REFS.items() if c == collection}
    ok, item = jp_get(value, item_pointer)
    if not keys or not ok or not isinstance(item, dict) or "id" not in item:
        return []
    ident = item["id"]
    out: list[str] = []

    def walk(node: Any, pointer: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                at = jp.child(pointer, k)
                if k in keys:
                    cells = v if isinstance(v, list) else [v]
                    out.extend(at for c in cells if _same_id(c, ident))
                else:
                    walk(v, at)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, jp.child(pointer, i))

    walk(value, "")
    return out


def jp_get(value: Any, pointer: str) -> tuple[bool, Any]:
    node = value
    for token in jp.split(pointer):
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            return False, None
    return True, node
