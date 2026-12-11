"""Small helpers over the Portuguese branch model (``.mr3``)."""

from __future__ import annotations

import math
from typing import Any, TypeGuard


def is_obj(v: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(v, dict)


def finite(v: Any) -> TypeGuard[float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def as_list(v: Any) -> list[Any]:
    """``v`` when it is a list, else an empty list (JSON values are not trusted to have the expected type)."""
    return v if isinstance(v, list) else []


def as_dict(v: Any) -> dict[str, Any]:
    """``v`` when it is an object, else an empty one."""
    return v if isinstance(v, dict) else {}


def safe_int(v: Any) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool) and abs(v) <= 2**53 - 1


def is_active(obj: Any) -> bool:
    """A missing ``ativo`` means active (for visualization)."""
    return not isinstance(obj, dict) or obj.get("ativo") is not False


def config(doc: Any) -> dict[str, Any]:
    cfg = doc.get("configuracaoInicial") if isinstance(doc, dict) else None
    return cfg if isinstance(cfg, dict) else {}


def is_injector(doc: Any) -> bool:
    return isinstance(doc, dict) and doc.get("sistema") == "INJETOR"


def service_enabled(doc: Any) -> bool:
    return config(doc).get("linhaGas") is True
