"""Gerador de casos: the columns of a study and the rules between them.

A column is a plain dict (``new_column``): its path, its relation to the column
before it (mixed mode), and the key/value matching (the paths it found, those
the user kept). The grid's values stay in the grid widget; this module turns
columns and values into a ``study.StudyConfig`` and back, and pages the preview.

The grid's texts are in the units of Preferências (``ColumnUnits``): the header says which, the names
(``%v1``) and the preview read the same, and the study, the cases and a saved configuration are in the
engine's units. A cell may carry its own unit (``10 bar``).
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

import copy
import json
import re
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from ...core import ap_input as ap
from ...core import jsonpointer as jp
from ...core import study as st
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.presentation import CellError, format_cell, parse_number

if TYPE_CHECKING:
    from ...core.schema import SchemaIndex

MAX_SUGGESTIONS = 20000
MAX_COLUMNS = 64


def pointers(value: Any, limit: int = MAX_SUGGESTIONS) -> list[str]:
    """Every path of ``value`` (depth first), at most ``limit``."""
    out: list[str] = []

    def visit(node: Any, ptr: str) -> None:
        if len(out) >= limit:
            return
        if ptr:
            out.append(ptr)
        if isinstance(node, dict):
            for k, v in node.items():
                visit(v, jp.child(ptr, k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                visit(v, jp.child(ptr, i))

    visit(value, "")
    return out


class ColumnUnits:
    """The unit the texts of one column are in, and the way from them to the engine's values and back."""

    def __init__(self, unit: str | None = None, hint: str = "") -> None:
        self.unit, self.hint = unit, hint  # the engine's (None: no unit, or not the same in every target)
        self.system = us.current()
        self.known: dict[str, str] = {}  # the text of a stored value -> the value, to its last digit

    def same(self, other: ColumnUnits) -> bool:
        """The texts read the same in both: no unit in either, or the same one."""
        if self.unit is None and other.unit is None:
            return True
        return (self.unit, self.hint, self.system) == (other.unit, other.hint, other.system)

    @property
    def label(self) -> str:
        return self.system.shown(self.unit, self.hint) if self.unit else ""

    def shown(self, value: Any) -> Any:
        return us.display_value(value, self.unit, self.hint, self.system)

    def text(self, value: Any) -> str:
        """The cell of a value of the model, or of a saved study."""
        text = format_cell(self.shown(value))
        if self.system.display_unit(self.unit, self.hint) is not None:
            self.known[text] = format_cell(value)
        return text

    def engine(self, text: str, previous: Any = None) -> str:
        """The text of a cell in the engine's unit; ``us.UnitError`` for a unit of another quantity.
        ``previous``: the base's value (a list keeps the elements that were not touched)."""
        if self.unit is None:
            return text
        known = self.known.get(text.strip())
        return known if known is not None else us.engine_text(text, self.unit, self.hint, self.system, previous)


def _plain(text: str) -> Any:
    """The number, or the list of numbers, a cell's text reads as; None for any other text."""
    try:
        return parse_number(text)
    except CellError:
        pass
    try:
        values = json.loads(f"[{text}]")
    except ValueError:
        return None
    return values if values and all(st.category(v) == "number" for v in values) else None


def new_column() -> dict[str, Any]:
    return {"path": "", "relation": "combination", "match": False, "key": "", "value": "",
            "found": [], "selected": set(),
            "sought": None,  # the value found by the match, in the engine's unit
            "units": ColumnUnits()}


def targets_of(c: dict[str, Any]) -> list[str]:
    """The paths the column changes."""
    if c["match"]:
        return [p for p in c["found"] if p in c["selected"]]
    return [c["path"]] if c["path"] else []


def page_count(total: int) -> int:
    return max(1, -(-total // st.PREVIEW_PAGE)) if total else 0


class GeneratorViewModel(QObject):
    headersChanged = Signal()  # a path, a relation or the matching of a column changed
    targetsChanged = Signal()  # the paths kept of a match changed: its unit may be another

    def __init__(self, parent: QObject | None = None, unit_of: Callable[[str], str | None] | None = None):
        """``unit_of(pointer)``: the engine's unit of the base's value there."""
        super().__init__(parent)
        self.unit_of = unit_of or (lambda _pointer: None)
        self.columns: list[dict[str, Any]] = [new_column()]
        self.page_index = 0

    # ---- the columns

    def resize(self, count: int) -> bool:
        """``count`` columns; whether one was added."""
        added = count > len(self.columns)
        while len(self.columns) < count:
            self.columns.append(new_column())
        del self.columns[count:]
        return added

    def duplicate(self, col: int, values: list[list[str]]) -> bool:
        if not 0 <= col < len(self.columns) or len(self.columns) >= MAX_COLUMNS:
            return False
        self.columns.insert(col + 1, copy.deepcopy(self.columns[col]))
        values.insert(col + 1, list(values[col]))
        return True

    def remove(self, col: int, values: list[list[str]]) -> bool:
        if not 0 <= col < len(self.columns) or len(self.columns) <= 1:
            return False
        del self.columns[col]
        del values[col]
        return True

    def headers(self, mode: str) -> list[tuple[str, bool]]:
        """(label, grouped with the column before it) per column."""
        out = []
        for i, c in enumerate(self.columns):
            name = st.key_name([c["path"]]) if c["path"] else "—"
            tag = "≈" if c["match"] else ""
            unit = f" ({c['units'].label})" if c["units"].unit else ""
            out.append((f"{i + 1}. {tag}{name}{unit}", bool(i and mode == "mixed" and c["relation"] == "grouped")))
        return out

    # ---- the units

    def _units(self, c: dict[str, Any]) -> ColumnUnits:
        """The unit every target of the column has; none when they differ (the values are then the engine's)."""
        units: dict[str, str | None] = {}  # by path without its indexes: a match may have hundreds of them
        found: dict[tuple[str | None, str | None], tuple[str | None, str]] = {}
        for p in targets_of(c) or filter(None, [c["path"]]):  # a match still to be searched: its path's
            kind, key = re.sub(r"/\d+(?=/|$)", "/0", p), us.key_of(p)
            if kind not in units:
                units[kind] = self.unit_of(p)
            found[units[kind], us.quantity_of(units[kind], key)] = (units[kind], key)
        return ColumnUnits(*next(iter(found.values()))) if len(found) == 1 else ColumnUnits()

    def restate(self, cells: Callable[[int], list[str]]) -> dict[int, list[str]]:
        """The columns whose texts (``cells(col)``) change to say the same values in the units shown now:
        after Preferências › Unidades, the model that tells the units or the targets of a match changed."""
        out = {}
        for col, c in enumerate(self.columns):
            old, new = c["units"], self._units(c)
            if old.same(new):
                continue
            c["units"] = new
            out[col] = [self._restated(text, old, new) for text in cells(col)]
            if c["sought"] is not None:
                c["value"] = json.dumps(new.shown(c["sought"]), ensure_ascii=False)
        return out

    @staticmethod
    def _restated(text: str, old: ColumnUnits, new: ColumnUnits) -> str:
        if not text.strip() or new.unit is not None and us.parse(text)[1]:
            return text  # blank, or with its own unit: it reads the same in any
        try:
            value = _plain(old.engine(text))
        except us.UnitError:
            return text
        return new.text(value) if value is not None else text

    # ---- one column

    def set_path(self, col: int, raw: str, base: Any) -> tuple[str, str | None]:
        """(error, the base value to put in the first cell, or None)."""
        p = st.normalize_path(raw.strip())
        if p is None:
            return tr("gen.err.path", path=raw.strip()), None
        c = self.columns[col]
        if p == c["path"]:
            return "", None
        c["path"] = p
        if not c["match"]:
            c["units"] = self._units(c)  # numbers typed before are read in the new key's unit
        self.headersChanged.emit()
        ok, value = st.lookup(base, p) if base is not None and p else (False, None)
        return "", c["units"].text(value) if ok else None

    def set_relation(self, col: int, grouped: bool) -> None:
        self.columns[col]["relation"] = "grouped" if grouped else "combination"
        self.headersChanged.emit()

    def set_match(self, col: int, on: bool) -> None:
        self.columns[col]["match"] = on
        self.targetsChanged.emit()
        self.headersChanged.emit()

    def search(self, col: int, key: str, value: str, base: Any) -> tuple[str, str | None]:
        """Find ``key == value``, in the unit shown, in the base (never in generated cases): (error, the first
        cell's value or None)."""
        c = self.columns[col]
        c["key"], c["value"], c["sought"] = key, value, None
        if base is None:
            return tr("gen.noBase"), None
        try:
            found = st.find_matches(base, key, value, self._read)
        except st.StudyError as e:
            c["found"], c["selected"] = [], set()
            return str(e), None
        if found:  # two stored values may read the same: the ones equal to the first
            c["sought"] = st.lookup(base, found[0])[1]
            found = [p for p in found if st.deep_equal(st.lookup(base, p)[1], c["sought"])]
        c["found"], c["selected"] = found, set(found)  # a new search selects all
        if found and not c["path"]:
            c["path"] = found[0]
        c["units"] = self._units(c)
        self.headersChanged.emit()
        return "", c["units"].text(c["sought"]) if found else None

    def _read(self, pointer: str, value: Any) -> Any:
        """A value of the base as the tables show it."""
        return us.display_value(value, self.unit_of(pointer), us.key_of(pointer))

    def keep(self, col: int, path: str, on: bool) -> None:
        c = self.columns[col]
        (c["selected"].add if on else c["selected"].discard)(path)
        self.targetsChanged.emit()

    def keep_all(self, col: int) -> None:
        c = self.columns[col]
        c["selected"] = set(c["found"])
        self.targetsChanged.emit()

    @staticmethod
    def match_count(c: dict[str, Any]) -> str:
        return tr("gen.match.count", selected=len(c["selected"]), total=len(c["found"]))

    def series(self, col: int, text: str, base: Any) -> list[str] | None:
        """The cells a series typed in one gives (``10:50:10``, ``1::1000::10``), down the rows; one cell for a
        key that takes a list. None: no series. ``ap.SeriesError`` or ``us.UnitError`` when it is a wrong one."""
        if not ap.has_range(text):
            return None
        c = self.columns[col]
        targets, units = targets_of(c), c["units"]
        ok, previous = st.lookup(base, targets[0]) if targets and base is not None else (False, None)
        kind = st.category(previous) if ok else "number"
        if kind == "array":
            return [units.text(ap.typed_series(text, units.unit, units.hint))]
        if kind not in ("number", "null"):
            return None  # a name with colons
        numbers, unit = ap.split_unit(text)
        return [format_cell(v) + (f" {unit}" if unit else "") for v in ap.parse_series(numbers)]

    # ---- configuration

    def config(self, base: Any, schema: SchemaIndex | None, directory: str, mode: str, template: str,
               values: list[list[str]]) -> st.StudyConfig:
        if base is None:
            raise st.StudyError(tr("gen.noBase"))
        cols = []
        for i, c in enumerate(self.columns):
            path, match, targets = c["path"], None, None
            if c["match"]:
                try:
                    match = st.Match(c["key"].strip(), c["sought"] if c["found"] else json.loads(c["value"]))
                except ValueError:
                    raise st.StudyError(tr("gen.err.matchValue", n=i + 1)) from None
                targets = targets_of(c)
                if not targets:
                    raise st.StudyError(tr("gen.err.noTargets", n=i + 1))
                path = path or targets[0]
            ok, previous = st.lookup(base, targets[0] if targets else path) if (targets or path) else (False, None)
            sub = schema.subschema(path) if schema and path else None
            units: ColumnUnits = c["units"]
            try:
                cells = self._engine_cells(units, values[i], previous if ok else None)
                column = st.column_values(cells, previous if ok else ..., sub)
            except st.StudyError as e:
                raise st.StudyError(tr("gen.column", n=i + 1) + f": {e}") from None
            shown = [text.strip() if units.unit and us.parse(text)[1] else units.shown(value)
                     for text, value in zip(values[i], column)]
            cols.append(st.StudyColumn(path, column, c["relation"] if i else "combination", match, targets,
                                       shown, units.label))
        return st.StudyConfig(directory.strip(), mode, template, cols)

    @staticmethod
    def _engine_cells(units: ColumnUnits, cells: list[str], previous: Any) -> list[str]:
        out = []
        for row, text in enumerate(cells, 1):
            try:
                out.append(units.engine(text, previous))
            except us.UnitError as e:
                raise st.StudyError(tr("gen.err.row", row=row) + ": "
                                    + tr("units.err.typed", unit=str(e), expected=units.label)) from None
        return out

    def load(self, cfg: st.StudyConfig) -> list[list[str]]:
        """Take the columns of ``cfg``; its values as the cells show them, one list per column."""
        self.columns = []
        for c in cfg.columns:
            col = new_column()
            col.update(path=c.path, relation=c.relation)
            if c.match is not None:
                col.update(match=True, key=c.match.key, sought=c.match.value,
                           found=list(c.targets or []), selected=set(c.targets or []))
            col["units"] = self._units(col)
            if c.match is not None:
                col["value"] = json.dumps(col["units"].shown(c.match.value), ensure_ascii=False)
            self.columns.append(col)
        if not self.columns:
            self.columns = [new_column()]
        self.headersChanged.emit()
        return [[col["units"].text(v) for v in c.values] for col, c in zip(self.columns, cfg.columns)]

    # ---- preview

    def preview(self, cfg: st.StudyConfig, base: Any, name: str) -> tuple[st.StudyPlan, list[st.PlannedCase]]:
        """(plan, the cases of the current page); raises ``StudyError``."""
        plan = st.plan(cfg, base, name)
        self.page_index = min(self.page_index, page_count(plan.total) - 1) if plan.total else 0
        return plan, plan.page(self.page_index * st.PREVIEW_PAGE)

    @staticmethod
    def case_text(plan: st.StudyPlan, case: st.PlannedCase) -> tuple[str, str]:
        parts = []
        for key, value, column in zip(plan.keys, case.shown, plan.config.columns):
            unit = f" {column.unit}" if column.unit and not isinstance(value, str) else ""  # typed with its own
            parts.append(f"{key or '?'}={format_cell(value)}{unit}")
        summary = "; ".join(parts)
        return f"{case.ordinal + 1}. {case.name}\n    {summary}", summary
