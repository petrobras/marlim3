"""Text helpers for the JSON editor: bracket pairs (outside strings) and plain-text search. No Qt."""

from __future__ import annotations

import bisect
import re

_WIDE = re.compile("[\U00010000-\U0010ffff]")


class Positions:
    """Offsets of ``text`` against the positions of a Qt editor that shows it: Python counts a character such as
    an emoji once, Qt counts its two UTF-16 units."""

    def __init__(self, text: str):
        self.wide = [] if text.isascii() else [m.start() for m in _WIDE.finditer(text)]
        self._shown = [offset + n for n, offset in enumerate(self.wide)]

    def shown(self, offset: int) -> int:
        """The editor's position of ``offset``."""
        return offset + bisect.bisect_left(self.wide, offset)

    def offset(self, position: int) -> int:
        """The offset at the editor's ``position``."""
        return position - bisect.bisect_left(self._shown, position)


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
    if len(hay) != len(text) or len(needle) != len(query):  # casefold changed the length (ß → ss)
        return [m.start() for m in re.finditer(re.escape(query), text, re.IGNORECASE)]
    out, i = [], hay.find(needle)
    while i >= 0:
        out.append(i)
        i = hay.find(needle, i + max(1, len(needle)))
    return out


# ---- the editor's text and the file's text
#
# A text editor shows a file normalised: no byte-order mark, every line end (\r\n, \r) a plain \n. Writing
# its text back whole would rewrite every line of a Windows file and drop the mark. Instead only the range
# the user changed is spliced into the file's own text, with the file's own line end.

BOM = "﻿"


def newline_of(text: str) -> str:
    """The line end most of ``text`` uses (``\\r\\n`` or ``\\n``)."""
    crlf = text.count("\r\n")
    return "\r\n" if crlf and crlf >= text.count("\n") - crlf else "\n"


def shown_text(original: str) -> tuple[str, list[int]]:
    """``original`` as an editor shows it, and for every position of that (and its end) the position in
    ``original``."""
    out: list[str] = []
    where: list[int] = []
    i = 1 if original.startswith(BOM) else 0
    n = len(original)
    while i < n:
        ch = original[i]
        where.append(i)
        if ch == "\r":
            out.append("\n")
            i += 2 if i + 1 < n and original[i + 1] == "\n" else 1
            continue
        out.append(ch)
        i += 1
    where.append(n)
    return "".join(out), where


def splice(original: str, before: str, after: str) -> str:
    """The file's text once the editor's text went from ``before`` to ``after``: only the changed range is
    replaced, and the lines typed take the file's line end. When ``before`` is not what the editor shows of
    ``original`` the editor's whole text is taken, still with the file's line end and mark."""
    shown, where = shown_text(original)
    newline = newline_of(original)
    if shown != before:
        whole = after.replace("\n", newline)
        return (BOM + whole) if original.startswith(BOM) and not whole.startswith(BOM) else whole
    start = 0
    limit = min(len(before), len(after))
    while start < limit and before[start] == after[start]:
        start += 1
    end = 0
    while end < limit - start and before[-1 - end] == after[-1 - end]:
        end += 1
    # a change that starts right after a \r\n's \r, or ends inside one, is moved to its edges
    a, b = where[start], where[len(before) - end]
    return original[:a] + after[start:len(after) - end].replace("\n", newline) + original[b:]
