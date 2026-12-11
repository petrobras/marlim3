"""Gerador de casos: the columns of a study and the rules between them.

A column is a plain dict (``new_column``): its path, its relation to the column
before it (mixed mode), and the key/value matching (the paths it found, those
the user kept). The grid's values stay in the grid widget; this module turns
columns and values into a ``study.StudyConfig`` and back, and pages the preview.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

import copy
import json

from PySide6.QtCore import QObject, Signal

from ...core import jsonpointer as jp
from ...core import study as st
from ...core.i18n import tr
from ...core.presentation import format_cell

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


def new_column() -> dict[str, Any]:
    return {"path": "", "relation": "combination", "match": False, "key": "", "value": "",
            "found": [], "selected": set()}


def page_count(total: int) -> int:
    return max(1, -(-total // st.PREVIEW_PAGE)) if total else 0


class GeneratorViewModel(QObject):
    headersChanged = Signal()  # a path, a relation or the matching of a column changed

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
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
            out.append((f"{i + 1}. {tag}{name}", bool(i and mode == "mixed" and c["relation"] == "grouped")))
        return out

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
        self.headersChanged.emit()
        ok, value = st.lookup(base, p) if base is not None and p else (False, None)
        return "", format_cell(value) if ok else None

    def set_relation(self, col: int, grouped: bool) -> None:
        self.columns[col]["relation"] = "grouped" if grouped else "combination"
        self.headersChanged.emit()

    def set_match(self, col: int, on: bool) -> None:
        self.columns[col]["match"] = on
        self.headersChanged.emit()

    def search(self, col: int, key: str, value: str, base: Any) -> tuple[str, str | None]:
        """Find ``key == value`` in the base (never in generated cases): (error, the first cell's value or None)."""
        c = self.columns[col]
        c["key"], c["value"] = key, value
        if base is None:
            return tr("gen.noBase"), None
        try:
            found = st.find_matches(base, key, value)
        except st.StudyError as e:
            c["found"], c["selected"] = [], set()
            return str(e), None
        c["found"], c["selected"] = found, set(found)  # a new search selects all
        if found and not c["path"]:
            c["path"] = found[0]
        self.headersChanged.emit()
        return "", format_cell(json.loads(value)) if found else None

    def keep(self, col: int, path: str, on: bool) -> None:
        c = self.columns[col]
        (c["selected"].add if on else c["selected"].discard)(path)

    def keep_all(self, col: int) -> None:
        c = self.columns[col]
        c["selected"] = set(c["found"])

    @staticmethod
    def match_count(c: dict[str, Any]) -> str:
        return tr("gen.match.count", selected=len(c["selected"]), total=len(c["found"]))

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
                    match = st.Match(c["key"].strip(), json.loads(c["value"]))
                except ValueError:
                    raise st.StudyError(tr("gen.err.matchValue", n=i + 1)) from None
                targets = [p for p in c["found"] if p in c["selected"]]
                if not targets:
                    raise st.StudyError(tr("gen.err.noTargets", n=i + 1))
                path = path or targets[0]
            ok, previous = st.lookup(base, targets[0] if targets else path) if (targets or path) else (False, None)
            sub = schema.subschema(path) if schema and path else None
            try:
                column = st.column_values(values[i], previous if ok else ..., sub)
            except st.StudyError as e:
                raise st.StudyError(tr("gen.column", n=i + 1) + f": {e}") from None
            cols.append(st.StudyColumn(path, column, c["relation"] if i else "combination", match, targets))
        return st.StudyConfig(directory.strip(), mode, template, cols)

    def load(self, cfg: st.StudyConfig) -> list[list[str]]:
        """Take the columns of ``cfg``; its values, one list per column."""
        self.columns = []
        for c in cfg.columns:
            col = new_column()
            col.update(path=c.path, relation=c.relation)
            if c.match is not None:
                col.update(match=True, key=c.match.key, value=json.dumps(c.match.value, ensure_ascii=False),
                           found=list(c.targets or []), selected=set(c.targets or []))
            self.columns.append(col)
        if not self.columns:
            self.columns = [new_column()]
        self.headersChanged.emit()
        return [[format_cell(v) for v in c.values] for c in cfg.columns]

    # ---- preview

    def preview(self, cfg: st.StudyConfig, base: Any, name: str) -> tuple[st.StudyPlan, list[st.PlannedCase]]:
        """(plan, the cases of the current page); raises ``StudyError``."""
        plan = st.plan(cfg, base, name)
        self.page_index = min(self.page_index, page_count(plan.total) - 1) if plan.total else 0
        return plan, plan.page(self.page_index * st.PREVIEW_PAGE)

    @staticmethod
    def case_text(plan: st.StudyPlan, case: st.PlannedCase) -> tuple[str, str]:
        summary = "; ".join(f"{plan.keys[i] or '?'}={format_cell(v)}" for i, v in enumerate(case.values))
        return f"{case.ordinal + 1}. {case.name}\n    {summary}", summary
