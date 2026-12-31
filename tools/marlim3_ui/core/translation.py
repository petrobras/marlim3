"""English-key models seen with Portuguese keys, as the engine reads them.

The engine translates an input with English keys before reading it (``JSONKeyTranslator.cpp``) from
one table, ``tools/marlim3/translations.json``: a flat key map (the same English name gives the same
Portuguese name at any depth) and a few value maps (``system: PROD`` → ``MULTIFASICO`` …). The views
that read the model (XY, timeline, summary, sections, fluids, the command bar) work on the Portuguese
form; the pointers they select or write are mapped back to the document's own keys here, and the
values they insert are translated back, so the file keeps its English keys.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

from . import jsonpointer as jp


@dataclass(frozen=True)
class Table:
    keys: dict[str, str] = field(default_factory=dict)  # English -> Portuguese
    values: dict[str, dict[str, str]] = field(default_factory=dict)  # English key -> {English value: Portuguese}

    @cached_property
    def back(self) -> dict[str, str]:
        """Portuguese -> English (the map is one-to-one)."""
        return {pt: en for en, pt in self.keys.items()}


@lru_cache(maxsize=1)
def table() -> Table:
    """The engine's table, read once."""
    return load(_table_path())


def _table_path() -> Path | None:
    from ..resources import marlim3_tools_dir

    d = marlim3_tools_dir()
    return d / "translations.json" if d is not None else None


def load(path: Path | None) -> Table:
    if path is None or not path.is_file():
        return Table()
    data = json.loads(path.read_text(encoding="utf-8"))
    keys = data.get("keys") if isinstance(data, dict) else None
    values = data.get("values") if isinstance(data, dict) else None
    return Table({str(k): str(v) for k, v in (keys or {}).items()},
                 {str(k): {str(a).upper(): str(b) for a, b in v.items()} for k, v in (values or {}).items()
                  if isinstance(v, dict)})


def to_pt(value: Any, t: Table | None = None) -> Any:
    """``value`` with Portuguese keys (and the translated enumerated values), as the engine reads it."""
    t = t or table()
    if isinstance(value, list):
        return [to_pt(v, t) for v in value]
    if not isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    for k, v in value.items():
        key = str(k)
        if key in t.values and isinstance(v, str):
            v = t.values[key].get(v.upper(), v)
        out[t.keys.get(key) or key] = to_pt(v, t)
    return out


def to_en(value: Any, t: Table | None = None) -> Any:
    """The inverse of ``to_pt``: what a view built with Portuguese keys writes into an English document."""
    t = t or table()
    back = t.back
    if isinstance(value, list):
        return [to_en(v, t) for v in value]
    if not isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    for k, v in value.items():
        en = back.get(str(k)) or str(k)
        if en in t.values and isinstance(v, str):
            v = next((a for a, b in t.values[en].items() if b == v), v)
        out[en] = to_en(v, t)
    return out


def doc_pointer(doc: Any, pointer: str, t: Table | None = None) -> str:
    """The pointer in ``doc`` (English keys) of a Portuguese ``pointer``: each key is the document's own key
    that translates to it, else the English name of a key not written yet."""
    t = t or table()
    back = t.back
    node, out = doc, []
    for token in jp.split(pointer):
        if isinstance(node, list):
            out.append(token)
            i = jp.array_index(token)
            node = node[i] if i is not None and 0 <= i < len(node) else None
            continue
        own = next((k for k in node if t.keys.get(k, k) == token), None) if isinstance(node, dict) else None
        key = own if own is not None else back.get(token, token)
        out.append(key)
        node = node.get(key) if isinstance(node, dict) else None
    return jp.join(out)


def model_pointer(pointer: str, t: Table | None = None) -> str:
    """The Portuguese pointer of a document ``pointer`` with English keys."""
    t = t or table()
    return jp.join([t.keys.get(token, token) for token in jp.split(pointer)])
