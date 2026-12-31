"""Case generator output: writing the cases (dependencies rebased) and the study manifest."""

from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TYPE_CHECKING
from collections.abc import Callable

from .. import file_refs
from ..i18n import tr
from .config import (
    MANIFEST, StudyConfig, StudyError, config_file, default_directory, output_directory, replaces_only_a_study, save_config,
)
from .naming import NameRegistry, effective_template
from .planner import apply_case, plan

if TYPE_CHECKING:
    from ..schema import SchemaIndex


# ---------------------------------------------------------------- generation


@dataclass
class GenerationResult:
    state: str  # completed | failed | cancelled
    files: list[str]
    destination: Path
    manifest: Path
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


class StudyExists(StudyError):
    """The study's folder already has files with the names of its cases: nothing was written. ``replaceable``: an
    earlier study wrote all of them (its manifest lists them)."""

    def __init__(self, folder: Path, count: int, replaceable: bool):
        super().__init__(tr("study.err.folderTaken", path=folder, count=count))
        self.folder, self.count, self.replaceable = folder, count, replaceable


def _earlier_files(dest: Path) -> list[str]:
    """The case files an earlier study wrote in ``dest``, by its manifest."""
    try:
        files = json.loads((dest / MANIFEST).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [f for f in files if isinstance(f, str) and f == Path(f).name] if isinstance(files, list) else []


def _clear_folder(dest: Path, names: set[str], replace: bool, discard: Callable[[Path], bool] | None) -> None:
    """Make room for the cases ``names`` (case folded): refuse when ``dest`` has some of them, or with ``replace``
    take the earlier study's case files away (to the Recycle Bin when ``discard`` can)."""
    try:
        taken = {f for f in os.listdir(dest) if f.casefold() in names}
    except FileNotFoundError:
        return
    if not taken:
        return
    earlier = _earlier_files(dest)
    if not replace or not taken <= set(earlier):
        raise StudyExists(dest, len(taken), taken <= set(earlier))
    for name in earlier:
        path = dest / name
        if path.is_file() and (discard is None or not discard(path)):
            path.unlink()


def free_directory(base_path: Path, directory: str) -> str:
    """``directory`` with the first number that names a new folder (``estudo_2``)."""
    name = (directory or default_directory(Path(base_path).name)).strip().rstrip("/\\")
    n = 2
    while output_directory(base_path, f"{name}_{n}").exists() or config_file(base_path, f"{name}_{n}").exists():
        n += 1
    return f"{name}_{n}"


def _rebase_dependencies(doc: Any, base_dir: Path, dest: Path, warnings: list[str]) -> list[dict[str, Any]]:
    """Make file references relative to the destination; never copy or run them."""
    deps: list[dict[str, Any]] = []
    for file in file_refs.rebase(doc, base_dir, dest):
        if file.reference is None:
            raise StudyError(tr("study.err.volume", pointer=file.pointer, source=file.source, dest=dest))
        deps.append({"pointer": file.pointer, "source": str(file.source), "reference": file.reference})
        if not file.source.exists():
            msg = tr("study.err.missingFile", pointer=file.pointer, source=file.source)
            if msg not in warnings:  # the same for every case: reported once per study
                warnings.append(msg)
    return deps


def generate(config: StudyConfig, base: Any, base_text: str, base_path: Path, schema: SchemaIndex | None = None,
             cancel: threading.Event | None = None,
             progress: Callable[[int, int, str], None] | None = None, replace: bool = False,
             discard: Callable[[Path], bool] | None = None) -> GenerationResult:
    """Generate the study incrementally. Cancel keeps generated files; a failure stops publishing.

    The names of all cases and the files of the folder are checked before anything is written: a repeated name
    or a taken file (``StudyExists``) leaves the earlier study, its configuration and its manifest as they were."""
    base_path = Path(base_path)
    frozen = copy.deepcopy(base)  # frozen before any asynchronous step
    config = copy.deepcopy(config)
    sp = plan(config, frozen, base_path.name)
    dest = output_directory(base_path, config.directory)
    if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(os.path.abspath(base_path.parent)):
        raise StudyError(tr("study.err.destIsBase"))
    reg = NameRegistry()
    for case in sp.iterate():
        if cancel is not None and cancel.is_set():
            return GenerationResult("cancelled", [], dest, dest / MANIFEST)
        reg.add(case.name, case.ordinal)
    replaces_only_a_study(config, base_path)
    _clear_folder(dest, reg.names, replace, discard)
    save_config(config, base_path)
    dest.mkdir(parents=True, exist_ok=True)
    manifest_path = dest / MANIFEST
    base_issues = set()
    if schema is not None:
        base_issues = {key for key, _p, _m in schema.violations(frozen)}
    manifest: dict[str, Any] = {
        "version": 1,
        "base": str(base_path),
        "baseHash": hashlib.sha256(base_text.encode("utf-8")).hexdigest(),
        "mode": config.mode,
        "nameTemplate": effective_template(config.nameTemplate),
        "columns": [{"path": c.path, "pointers": t, "values": c.values, "relation": c.relation,
                     **({"match": {"key": c.match.key, "value": c.match.value}} if c.match else {})}
                    for c, t in zip(config.columns, sp.targets)],
        "total": str(sp.total),
        "files": [],
        "warnings": [],
        "dependencies": [],
        "partial": True,
        "cancelled": False,
        "state": "running",
        "error": None,
        "startedAt": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
    }

    def write_manifest() -> None:
        tmp = manifest_path.with_name(f".{MANIFEST}.tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, manifest_path)

    write_manifest()
    warnings: list[str] = manifest["warnings"]
    state, error = "completed", None
    try:
        for case in sp.iterate():
            if cancel is not None and cancel.is_set():
                state = "cancelled"
                break
            doc = apply_case(frozen, sp.targets, config, case.indices)
            if schema is not None:
                fresh = [(p, m) for key, p, m in schema.violations(doc) if key not in base_issues]
                if fresh:
                    raise StudyError(tr("study.err.schema", name=case.name, pointer=fresh[0][0] or "/", message=fresh[0][1]))
            deps = _rebase_dependencies(doc, base_path.parent, dest, warnings)
            if case.ordinal == 0:
                manifest["dependencies"] = deps
            target = dest / case.name
            try:
                with open(target, "x", encoding="utf-8", newline="\n") as fh:
                    json.dump(doc, fh, ensure_ascii=False, indent=2, allow_nan=False)
                    fh.write("\n")
            except FileExistsError:
                raise StudyError(tr("study.err.exists", path=target)) from None
            manifest["files"].append(case.name)
            if progress:
                progress(case.ordinal + 1, sp.total, case.name)
            if (case.ordinal + 1) % 50 == 0:
                write_manifest()
    except (StudyError, OSError, ValueError) as e:
        state, error = "failed", str(e)
    manifest.update(state=state, error=error, cancelled=state == "cancelled", partial=state != "completed",
                    finishedAt=_dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"))
    write_manifest()
    return GenerationResult(state, list(manifest["files"]), dest, manifest_path, error, list(warnings))
