"""The model behind a case of Resultados: what its run read, for what the result files do not say.

The model is found from the run's manifest, else beside the folder, else by the name in a result file
(``results.input_model``). It can change after the run: the manifest keeps the digest of the file that ran, and
what chose the flow patterns (``flowPatterns``, ``flow_patterns.LineCriteria``) as it was then.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import dat, restart, results, translation
from . import flow_patterns as fp
from .model import as_dict, as_list, is_obj
from .results_service import CaseFolder, file_stamp
from .schema import detect_language


@dataclass(frozen=True)
class CaseModel:
    path: Path | None = None  # None: no model found
    criteria: fp.LineCriteria = field(default_factory=fp.LineCriteria)  # of the production line
    recorded: bool = False  # the criteria come from the run's manifest: the run's own, whatever the model says now
    changed: bool = False  # the file is not the one that ran
    origin: float = 0.0  # s: when, on the clock of the whole simulation, a run that went on from a state starts

    @property
    def criteria_changed(self) -> bool:
        """The criteria may not be the run's: they were read from a model changed since."""
        return self.changed and not self.recorded


def parse_model(data: bytes) -> dict[str, Any] | None:
    """A model file's content with Portuguese keys, as the engine reads it; ``None`` when it is not one."""
    try:
        value = json.loads(data.decode("utf-8"))
    except ValueError:  # not UTF-8, not JSON
        return None
    if not is_obj(value):
        return None
    return as_dict(translation.to_pt(value)) if detect_language(value) == "en" else value


def flow_patterns(text: str) -> list[list[Any]] | None:
    """What the manifest of a run of the model ``text`` keeps of its flow pattern criteria."""
    doc = parse_model(text.encode("utf-8"))
    return fp.line_criteria(doc).to_record() if doc is not None else None


def read_model(path: Path | None) -> dict[str, Any] | None:
    try:
        return parse_model(path.read_bytes()) if path is not None else None
    except OSError:
        return None


def _manifest(folder: Path) -> dict[str, Any]:
    try:
        return as_dict(json.loads((folder / results.MANIFEST_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def _ran(manifest: dict[str, Any], path: Path) -> Any:
    """The digest of a network's branch at ``path`` when the network ran."""
    return next((d.get("digest") for d in as_list(manifest.get("dependencies"))
                 if is_obj(d) and isinstance(d.get("source"), str) and Path(d["source"]) == path.resolve()), None)


def load(folder: Path, path: Path | None, branch: bool = False) -> CaseModel:
    """The case in ``folder``, whose model is ``path``; ``branch``: one of the network that ran."""
    manifest = _manifest(folder)
    record = None if branch else fp.from_record(manifest.get(results.FLOW_PATTERNS))
    try:
        data = path.read_bytes() if path is not None else None
    except OSError:
        data = None
    if data is None:
        return CaseModel(None, record or fp.LineCriteria(), record is not None)
    ran = _ran(manifest, path) if branch and path is not None else manifest.get("inputHash")
    changed = isinstance(ran, str) and ran != hashlib.sha256(data).hexdigest()
    model = parse_model(data)
    return CaseModel(path, record or fp.line_criteria(model), record is not None, changed,
                     restart.origin_of(model, path.parent) if path is not None else 0.0)


class ModelStore:
    """The model of each case shown, read once and again only when it or the run's manifest changes. ``get``
    reads files, so the views call it in a worker; ``peek`` never does."""

    def __init__(self) -> None:
        self._known: dict[str, tuple[tuple[Any, ...], CaseModel]] = {}
        self._lock = threading.Lock()

    def get(self, case: CaseFolder) -> CaseModel:
        try:
            path = case.model or results.input_model(case.path)
        except OSError:  # a result file that cannot be read
            path = None
        signature = (path, file_stamp(path) if path is not None else None,
                     file_stamp(case.path / results.MANIFEST_FILE))
        with self._lock:
            known = self._known.get(case.key)
        if known is not None and known[0] == signature:
            return known[1]
        model = load(case.path, path, bool(case.branch))
        with self._lock:
            self._known[case.key] = (signature, model)
        return model

    def peek(self, case: CaseFolder) -> CaseModel:
        """What ``get`` last found (no model when it was never asked)."""
        with self._lock:
            known = self._known.get(case.key)
        return known[1] if known is not None else CaseModel()

    def retain(self, cases: Iterable[str]) -> None:
        """Forget every case but ``cases`` (case keys)."""
        keep = set(cases)
        with self._lock:
            self._known = {k: v for k, v in self._known.items() if k in keep}


HOLDUP_NAMES = ("holdup", "liquid holdup")


def shown_patterns(name: str, model: CaseModel, ds: dat.Dataset, column: int, at: float | None = None) -> fp.Shown:
    """``column`` of ``ds`` (flow pattern numbers of the case ``name``) for the legend of a chart. ``at``: the
    position of a trend (m); a profile has its own lengths."""
    if at is not None:
        numbers = [r[column] for r in ds.rows[:1] if len(r) > column]
        return fp.Shown(name, model.criteria, [at] * len(numbers), numbers, None, model.criteria_changed)
    where = ds.columns[column].location
    lengths = [i for i, c in enumerate(ds.columns) if dat.is_length_column(c.name)]
    x = next((i for i in lengths if ds.columns[i].location == where), lengths[0] if lengths else -1)
    holdup = ds.column_index(lambda n: dat.fold(n).startswith(HOLDUP_NAMES))
    rows = [r for r in ds.rows if len(r) > max(column, x, holdup)]
    return fp.Shown(name, model.criteria, [r[x] if x >= 0 else 0.0 for r in rows], [r[column] for r in rows],
                    [r[holdup] for r in rows] if holdup >= 0 else None, model.criteria_changed)
