"""RFC 6901 JSON Pointers.

The UI addresses every node by pointer: ``""`` is the internal root,
``"/fonteGasLift/0"`` is the first gas-lift object. Pointers are the stable
identity shared by tree, table, plot and help; labels never replace them.
"""

from __future__ import annotations

from collections.abc import Iterable

Token = str | int


class PointerError(ValueError):
    pass


def escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def join(tokens: Iterable[Token]) -> str:
    return "".join("/" + escape(str(t)) for t in tokens)


def child(pointer: str, token: Token) -> str:
    return pointer + "/" + escape(str(token))


def split(pointer: str) -> list[str]:
    """Raw (string) tokens. ``""`` → ``[]``."""
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PointerError(f"Invalid JSON Pointer: {pointer!r}")
    return [unescape(t) for t in pointer[1:].split("/")]


def parent(pointer: str) -> str | None:
    """Pointer of the parent node, or ``None`` at the root."""
    if pointer == "":
        return None
    return pointer[: pointer.rfind("/")]


def last(pointer: str) -> str | None:
    tokens = split(pointer)
    return tokens[-1] if tokens else None


def leaf(pointer: str) -> str:
    """Last token of a pointer below the root (the root has none: ``ValueError``)."""
    tokens = split(pointer)
    if not tokens:
        raise ValueError("the root pointer has no last token")
    return tokens[-1]


def is_ancestor(ancestor: str, pointer: str) -> bool:
    """True when ``ancestor`` is a strict ancestor of ``pointer``."""
    return pointer != ancestor and pointer.startswith(ancestor + "/")


def ancestors(pointer: str) -> list[str]:
    """Ancestors from the root down, excluding ``pointer`` itself."""
    out = []
    p = parent(pointer)
    while p is not None:
        out.append(p)
        p = parent(p)
    return out[::-1]


def array_index(token: str) -> int | None:
    if token == "0" or (token.isdigit() and not token.startswith("0")):
        return int(token)
    return None


def display(pointer: str) -> str:
    """Visual label for a pointer: the root shows as ``/``."""
    return pointer or "/"
