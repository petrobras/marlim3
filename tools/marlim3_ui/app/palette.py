"""What the command palette lists and how it ranks a query (no widgets: tested on its own).

The palette (Ctrl+K, or Ctrl+Shift+P for commands only) searches four kinds of entry:

* ``command``: every window command that is enabled now;
* ``tab``: the open tabs of every window;
* ``recent``: recent files that still exist;
* ``path``: JSON paths of the current model (objects, arrays and fields).

A query starting with ``>`` searches commands only; one starting with ``/`` or ``@`` searches
paths only. Matching is fuzzy (the query's letters in order), case- and accent-insensitive;
a match at the start of a word, or a run of letters, ranks higher. A path matches by its last
name, or by its whole pointer when the query has a ``/``; a file also matches by its folder.
"""

from __future__ import annotations

import unicodedata
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from ..core import jsonpointer as jp

KINDS = ("tab", "command", "recent", "path")
COMMANDS_ONLY, PATHS_ONLY = ">", ("/", "@")
MAX_PATHS = 5000  # a model larger than this lists only its first paths
MAX_RESULTS = 60


@dataclass(frozen=True)
class Entry:
    kind: str  # one of KINDS
    title: str
    detail: str = ""  # shown muted on the right: shortcut, folder, pointer
    key: Any = None  # what running it needs: command id, tab, path, pointer
    icon: str = ""
    enabled: bool = True


def fold(text: str) -> str:
    """Lower case without accents: "Ação" -> "acao"."""
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def score(query: str, text: str) -> int | None:
    """How well folded ``query`` matches ``text`` (higher is better), or ``None`` for no match."""
    if not query:
        return 0
    t = fold(text)
    if query in t:
        i = t.index(query)
        return 1000 - i + (200 if i == 0 or not t[i - 1].isalnum() else 0)
    total, pos, prev = 0, 0, -2
    for ch in query:
        i = t.find(ch, pos)
        if i < 0:
            return None
        if i == prev + 1:
            total += 8  # a run of letters
        if i == 0 or not t[i - 1].isalnum():
            total += 10  # the start of a word
        total -= min(i - pos, 10)  # a gap
        prev, pos = i, i + 1
    return total


def mode(query: str) -> tuple[tuple[str, ...], str]:
    """The kinds a query searches and the query without its prefix."""
    if query.startswith(COMMANDS_ONLY):
        return ("command",), query[1:].strip()
    if query[:1] in PATHS_ONLY:
        return ("path",), query[1:].strip() if query[0] == "@" else query.strip()
    return KINDS, query.strip()


def rank(entries: Iterable[Entry], query: str, limit: int = MAX_RESULTS) -> list[Entry]:
    """The entries the query selects, best first; with no query, in their given order (paths left out)."""
    kinds, q = mode(query)
    q = fold(q)
    scored: list[tuple[int, int, Entry]] = []
    for n, e in enumerate(entries):
        if e.kind not in kinds or (not q and e.kind == "path" and kinds != ("path",)):
            continue
        if e.kind == "path" and "/" in q:  # "/dutos/0": the whole pointer
            s = score(q, fold(e.detail))
        else:
            s = score(q, e.title)
            if s is None and e.kind in ("tab", "recent") and e.detail:  # a file by its folder
                d = score(q, e.detail)
                s = None if d is None else d - 50
        if s is None:
            continue
        scored.append((-s, n, e))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [e for _s, _n, e in scored[:limit]]


def json_paths(value: Any, limit: int = MAX_PATHS) -> Iterator[Entry]:
    """Entries for the pointers of ``value`` (breadth first, so top levels come first)."""
    queue: deque[tuple[str, Any, str]] = deque([("", value, "")])
    count = 0
    while queue and count < limit:
        pointer, node, name = queue.popleft()
        if isinstance(node, dict):
            children = [(jp.child(pointer, k), v, str(k)) for k, v in node.items()]
        elif isinstance(node, list):
            children = [(jp.child(pointer, i), v, str(i)) for i, v in enumerate(node)]
        else:
            continue
        for child, v, label in children:
            if count >= limit:
                break
            kind = "object" if isinstance(v, dict) else "array" if isinstance(v, list) else "field"
            title = f"{name} › {label}" if isinstance(node, list) and name else label  # "dutos › 0"
            yield Entry("path", title, child, child, kind)
            count += 1
            queue.append((child, v, label if isinstance(v, list) else title))
