"""One rule for numbers written as text, for every cell and field that takes one.

* **Typed**: a dot makes the decimals, a comma or a space separates the values of a list. What could be read
  both ways (``1,5``: 1.5, or 1 and 5?) is refused with the reason, never guessed.
* **Pasted from a spreadsheet**: a cell is one value, so a comma in it makes the decimals (``1,5``;
  ``1.234,5``), and the thousands separators go (``pasted``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .i18n import tr

NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"

_EXPONENT = r"(?:[eE][+-]?\d+)?"
_NO_BREAK = "\u00a0\u202f\u2009"  # spaces that only group thousands: nobody types one between two values
# one number in a notation with commas, or two values: "1,5", "1.234,5", "1,234.5"
_EITHER = re.compile(rf"[+-]?(?:\d+,\d+|\d{{1,3}}(?:\.\d{{3}})+,\d+|\d{{1,3}}(?:,\d{{3}})+\.\d+){_EXPONENT}")
_BETWEEN = re.compile(r"\s*;\s*|\s*,\s+|\s+,\s*|\s+|:+")  # what surely separates two values
_COMMA = re.compile(r"\d\s*,\s*\d")

_CELL = re.compile(rf"\s*([+-]?[\d.,{_NO_BREAK}]*\d[.,]?)({_EXPONENT})(\s*(?:1/)?[^\d\s.,:;+-].*|\s*)")
_SPACED = re.compile(r"\s*[+-]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?\s*")  # "2 500": one number, or 2 and 500
_DOT_GROUPS = re.compile(r"[+-]?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d*)?")
_COMMA_GROUPS = re.compile(r"[+-]?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d*)?")
_DOT_DECIMALS = re.compile(r"[+-]?\d*\.\d*")
_COMMA_DECIMALS = re.compile(r"[+-]?\d*,\d*")


class AmbiguousNumber(ValueError):
    """Text that could be one number or several, or 1234 as well as 1.234 (``str`` of it: the text)."""


def refusal(text: str) -> str:
    """Why ``text`` is not taken as a number."""
    return tr("edit.commaNumber" if _COMMA.search(text) else "edit.notNumber", text=text.strip())


def ambiguous(text: str) -> str | None:
    """The part of a typed list that could be one number or two (``"10, 2,5"`` → ``"2,5"``); None if there is none."""
    return next((part for part in _BETWEEN.split(text.strip()) if part and _EITHER.fullmatch(part)), None)


def pasted(cells: Sequence[str]) -> list[str]:
    """The cells of one spreadsheet column with their numbers written with a dot (``"1.234,5"`` →
    ``"1234.5"``; the unit after one stays); a text that is no number stays as it is.

    ``1.234`` alone is 1.234 and ``1,234`` too: another cell of the column that has decimals tells when the
    separator groups thousands instead (``1.234`` beside ``10,5`` is 1234). ``AmbiguousNumber`` when the
    column has both notations, or for a cell with a space in its number (``2 500``)."""
    found = [_CELL.fullmatch(cell) for cell in cells]
    for cell in cells:
        if _SPACED.fullmatch(cell):
            raise AmbiguousNumber(cell.strip())
    bodies = [_ungrouped(m) if m else "" for m in found]
    dots, commas = any(map(_surely_dot, bodies)), any(map(_surely_comma, bodies))
    unsure = [body for body in bodies if _groups_or_decimals(body)]
    if not dots and not commas and len({"," in body for body in unsure}) > 1:  # one of them groups thousands
        raise AmbiguousNumber(unsure[0])
    out = []
    for cell, m, body in zip(cells, found, bodies):
        number = _dotted(body, dots, commas) if body else None
        out.append(cell if m is None or number is None else f"{number}{m.group(2)}{m.group(3)}".strip())
    return out


def _ungrouped(m: re.Match[str]) -> str:
    return re.sub(f"[{_NO_BREAK}]", "", m.group(1))


def _groups_or_decimals(body: str) -> bool:
    """``1.234`` or ``1,234``: thousands, or three decimals."""
    return re.fullmatch(r"[+-]?[1-9]\d{0,2}[.,]\d{3}", body) is not None


def _surely_dot(body: str) -> bool:
    return not _groups_or_decimals(body) and "." in body and bool(
        _DOT_DECIMALS.fullmatch(body) or _COMMA_GROUPS.fullmatch(body)) or body.count(",") > 1


def _surely_comma(body: str) -> bool:
    return not _groups_or_decimals(body) and "," in body and bool(
        _COMMA_DECIMALS.fullmatch(body) or _DOT_GROUPS.fullmatch(body)) or body.count(".") > 1


def _dotted(body: str, dots: bool, commas: bool) -> str | None:
    """``body`` with a dot for its decimals, in a column that surely has decimal ``dots``, ``commas``; None: no number."""
    if _groups_or_decimals(body):
        if dots and commas:
            raise AmbiguousNumber(body)
        thousands = commas if "." in body else dots
        return re.sub("[.,]", "" if thousands else ".", body)
    if "," not in body and body.count(".") <= 1:
        return body
    if _COMMA_DECIMALS.fullmatch(body) or _DOT_GROUPS.fullmatch(body):
        return body.replace(".", "").replace(",", ".")
    if _COMMA_GROUPS.fullmatch(body):
        return body.replace(",", "")
    return None
