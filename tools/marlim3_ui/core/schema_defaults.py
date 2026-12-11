"""Initial values from the schema for "Adicionar chave/objeto".

Priority: ``default``, then ``const``, then the first ``enum``. Otherwise
objects get their required and defaulted properties (recursively), lists get
``minItems`` items, booleans ``false``, null ``null``, numbers a candidate
within bounds/multiples and strings an empty (or minimum-length) text. This
is not a general JSON Schema solver: unsupported schemas raise an explicit
error and candidates are still validated by the editor before writing.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

_MISSING = object()


class NoInitialValue(ValueError):
    pass


@dataclass
class PropertyOption:
    key: str
    type: str
    description: str
    unit: str | None


def _types(schema: dict[str, Any]) -> list[str]:
    t = schema.get("type")
    if isinstance(t, list):
        return [x for x in t if isinstance(x, str)]
    return [t] if isinstance(t, str) else []


def _number(schema: dict[str, Any], integer: bool) -> int | float:
    lo, hi = schema.get("minimum"), schema.get("maximum")
    xlo, xhi = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
    if isinstance(xlo, bool):  # draft-4 boolean form
        xlo, xhi = (lo if xlo else None), (hi if schema.get("exclusiveMaximum") is True else None)
    mult = schema.get("multipleOf")
    candidate: float = 0
    if isinstance(lo, (int, float)) and candidate < lo:
        candidate = lo
    if isinstance(xlo, (int, float)) and candidate <= xlo:
        candidate = xlo + (mult or 1 if integer else (mult or (abs(xlo) * 1e-6 or 1e-6)))
    if isinstance(mult, (int, float)) and mult > 0:
        candidate = math.ceil(candidate / mult) * mult
    if integer:
        candidate = math.ceil(candidate)
    for bound, strict in ((hi, False), (xhi, True)):
        if isinstance(bound, (int, float)) and (candidate > bound or (strict and candidate >= bound)):
            raise NoInitialValue("bounds")
    return int(candidate) if integer or float(candidate).is_integer() else candidate


def initial_value(schema: dict[str, Any] | None, depth: int = 0) -> Any:
    if not isinstance(schema, dict):
        raise NoInitialValue("schema")
    if depth > 32:
        raise NoInitialValue("depth")
    for key in ("default", "const"):
        if key in schema:
            return copy.deepcopy(schema[key])
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return copy.deepcopy(enum[0])
    types = _types(schema)
    if not types:
        if isinstance(schema.get("properties"), dict):
            types = ["object"]
        elif "items" in schema:
            types = ["array"]
    t = types[0] if types else None
    if t == "object":
        out: dict[str, Any] = {}
        raw_props, raw_required = schema.get("properties"), schema.get("required")
        props: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
        required: list[Any] = raw_required if isinstance(raw_required, list) else []
        for key, sub in props.items():
            if key in required or (isinstance(sub, dict) and "default" in sub):
                out[key] = initial_value(sub, depth + 1)
        for key in required:
            if key not in out:
                raise NoInitialValue(f"required {key}")
        return out
    if t == "array":
        n = schema.get("minItems", 0)
        items = schema.get("items")
        if not isinstance(n, int) or n < 0:
            n = 0
        if n and isinstance(items, list):
            return [initial_value(items[i] if i < len(items) else schema.get("additionalItems"), depth + 1)
                    for i in range(n)]
        return [initial_value(items, depth + 1) for _ in range(n)]
    if t == "boolean":
        return False
    if t == "null":
        return None
    if t in ("number", "integer"):
        return _number(schema, t == "integer")
    if t == "string":
        return " " * int(schema.get("minLength", 0) or 0) if schema.get("minLength") else ""
    raise NoInitialValue("type")


def missing_properties(schema: dict[str, Any] | None, present: dict[str, Any],
                       root_objects_only: bool = False) -> list[PropertyOption]:
    """Schema properties absent from ``present`` (root: only objects / lists of objects)."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict):
        return []
    out = []
    for key, sub in props.items():
        if key in present or not isinstance(sub, dict):
            continue
        types = _types(sub) or (["object"] if "properties" in sub else ["array"] if "items" in sub else [])
        t = types[0] if types else ""
        if root_objects_only:
            items = sub.get("items")
            is_obj_list = t == "array" and isinstance(items, dict) and (
                "object" in _types(items) or "properties" in items)
            if t != "object" and not is_obj_list:
                continue
        raw_desc, raw_unit = sub.get("description"), sub.get("unit")
        desc = raw_desc if isinstance(raw_desc, str) else ""
        unit = raw_unit if isinstance(raw_unit, str) and raw_unit.strip() else None
        out.append(PropertyOption(key, t, desc, unit))
    return out


def new_item(schema: dict[str, Any] | None) -> Any:
    """A list item for "add object at root" of a list-of-objects property: one initialised item."""
    if isinstance(schema, dict) and isinstance(schema.get("items"), dict):
        return initial_value(schema["items"])
    raise NoInitialValue("items")
