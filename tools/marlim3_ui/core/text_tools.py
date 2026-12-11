"""Text helpers for the JSON editor: bracket pairs (outside strings) and plain-text search. No Qt."""

from __future__ import annotations

OPEN = {"{": "}", "[": "]"}
CLOSE = {"}": "{", "]": "["}


def bracket_pairs(text: str) -> dict[int, int]:
    """Every matched bracket outside strings, both ways: ``{open: close, close: open}``."""
    pairs: dict[int, int] = {}
    stack: list[tuple[str, int]] = []
    in_string = escaped = False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in OPEN:
            stack.append((ch, i))
        elif ch in CLOSE:
            if stack and stack[-1][0] == CLOSE[ch]:
                _ch, start = stack.pop()
                pairs[start] = i
                pairs[i] = start
            else:
                stack.clear()  # a stray bracket: what follows cannot be matched reliably
    return pairs


def bracket_at(pairs: dict[int, int], text: str, cursor: int) -> tuple[int, int] | None:
    """The bracket next to ``cursor`` (after it first, then before it) and its match."""
    for pos in (cursor, cursor - 1):
        if 0 <= pos < len(text) and text[pos] in "{}[]":
            match = pairs.get(pos)
            return (pos, match) if match is not None else (pos, -1)
    return None


def fold_ranges(text: str, pairs: dict[int, int]) -> dict[int, int]:
    """Lines (0-based) that open an object or array closed on a later line: ``{first line: last line}``."""
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)

    def line_of(offset: int) -> int:
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo

    out: dict[int, int] = {}
    for start, end in pairs.items():
        if start < end and text[start] in OPEN:
            first, last = line_of(start), line_of(end)
            if last > first and first not in out:
                out[first] = last
    return out


def find_all(text: str, query: str, case: bool = False) -> list[int]:
    """Offsets of every occurrence of ``query`` (not overlapping)."""
    if not query:
        return []
    hay, needle = (text, query) if case else (text.casefold(), query.casefold())
    if len(hay) != len(text):  # casefold changed the length (ß → ss): search as typed instead
        hay, needle = text.lower(), query.lower()
    out, i = [], hay.find(needle)
    while i >= 0:
        out.append(i)
        i = hay.find(needle, i + max(1, len(needle)))
    return out
