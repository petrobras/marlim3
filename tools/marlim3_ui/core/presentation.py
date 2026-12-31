"""Cell presentation: values shown without their outer brackets.

What is shown is never what is stored: ``[100]`` shows as ``100`` but stays a
list on disk. Only the outermost brackets are removed; inner structure,
quotes and separators remain, so parsing is real JSON parsing, never a naive
split on commas.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from . import numbers
from .i18n import tr

_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?$")


class CellError(ValueError):
    pass


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def file_size(size: float) -> str:
    """``size`` bytes for reading: ``9 KB``, ``1.4 GB``."""
    size, unit = size / 1000, "KB"
    for larger in ("MB", "GB", "TB"):
        if size < 1000:
            break
        size, unit = size / 1000, larger
    return f"{size:.0f} {unit}" if size >= 10 or unit == "KB" else f"{size:.1f} {unit}"


def format_number(value: int | float) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if math.isfinite(value) and value == int(value) and abs(value) < 1e16:
        return repr(value)  # keep "100.0" distinguishable from the integer 100
    return repr(value)


def format_cell(value: Any) -> str:
    """Display text of a value in a table cell."""
    if isinstance(value, list):
        return ", ".join(_compact(v) for v in value)  # "20, 25": a list, never a decimal comma
    if isinstance(value, dict):
        return _compact(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return format_number(value)
    return str(value)


def _parse_number(text: str, integer: bool) -> int | float:
    t = text.strip()
    if not t:
        raise CellError(tr("edit.emptyNumber"))
    if not _NUMBER.match(t):
        raise CellError(numbers.refusal(text))
    t = t.replace("d", "e").replace("D", "e")
    if integer or (re.fullmatch(r"[+-]?\d+", t) is not None):
        try:
            return int(t)
        except ValueError:
            if integer:
                f = float(t)
                if math.isfinite(f) and f == int(f):
                    return int(f)
                raise CellError(tr("edit.notInteger", text=text)) from None
    value = float(t)
    if not math.isfinite(value):
        raise CellError(tr("edit.notNumber", text=text))
    return value


def parse_number(text: str) -> int | float:
    """A number as typed (decimal point, Fortran ``d`` exponents); ``CellError`` otherwise. A comma never
    makes a decimal: ``1,500`` is refused (in a list cell it is two values)."""
    return _parse_number(text, integer=False)


def _json(text: str) -> Any:
    def bad_constant(name: str) -> Any:
        raise ValueError(name)

    return json.loads(text, parse_constant=bad_constant)


def _schema_types(schema: dict[str, Any] | None) -> set[str]:
    if not schema:
        return set()
    t = schema.get("type")
    if isinstance(t, list):
        return set(t)
    return {t} if isinstance(t, str) else set()


def parse_cell(text: str, previous: Any = ..., schema: dict[str, Any] | None = None) -> Any:
    """Interpret edited cell text.

    The previous value's type wins (a list stays a list); when there is no
    previous value (``...``), the schema type decides.
    """
    types = _schema_types(schema)
    kind: str | None
    if previous is ...:
        kind = None
    elif isinstance(previous, bool):
        kind = "boolean"
    elif isinstance(previous, list):
        kind = "array"
    elif isinstance(previous, dict):
        kind = "object"
    elif isinstance(previous, int):
        kind = "integer"
    elif isinstance(previous, float):
        kind = "number"
    elif isinstance(previous, str):
        kind = "string"
    else:
        kind = "null"
    if kind is None or kind == "null":
        for candidate in ("array", "object", "boolean", "integer", "number", "string"):
            if candidate in types:
                kind = candidate
                break
    if kind == "integer" and "number" in types and "integer" not in types:
        kind = "number"

    if kind == "array":
        stripped = text.strip()
        if not stripped:
            return []
        try:
            value = _json("[" + stripped + "]")
        except ValueError as e:
            raise CellError(tr("edit.notList", error=e)) from None
        return value
    if kind == "object":
        try:
            value = _json(text)
        except ValueError as e:
            raise CellError(tr("edit.notJson", error=e)) from None
        if not isinstance(value, dict):
            raise CellError(tr("edit.notObject"))
        return value
    if kind == "boolean":
        t = text.strip().lower()
        if t in ("true", "false"):
            return t == "true"
        raise CellError(tr("edit.notBoolean"))
    if kind == "integer":
        # An integer field may legitimately receive a decimal if the schema says number.
        return _parse_number(text, integer="number" not in types and "integer" in types)
    if kind == "number":
        value = _parse_number(text, integer=False)
        return value
    if kind == "string":
        return text
    # Untyped / null previous value: accept JSON, otherwise keep as text.
    stripped = text.strip()
    if not stripped:
        return None if previous is None else ""
    try:
        return _json(stripped)
    except ValueError:
        return text
