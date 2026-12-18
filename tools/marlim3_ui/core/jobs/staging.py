"""Before a run: the destination's inventory, the re-check of the inputs, clearing the previous run's files; reference
rewriting."""

from __future__ import annotations

from collections.abc import Callable

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .. import jsonpointer as jp
from ..i18n import tr
from ..jsondoc import parse
from ..results import DAT_RE, MANIFEST_FILE
from .common import RunError, sha256_file

if TYPE_CHECKING:
    from .plan import RunPlan

RESULT_RE = re.compile(
    r"^(?:.*\.(?:dat|ppl|tpl|snp)|simulacao\.log|resultado\.log|execution_log(?:\.txt)?|stdout\.log|stderr\.log"
    r"|.*(?:event|evento).*\.log)$",
    re.IGNORECASE,
)


def rewrite_references(text: str, sets: list[tuple[str, str]]) -> str:
    """Rewrite string references (pointer → new value) in a JSON text copy."""
    if not sets:
        return text
    parsed = parse(text)
    if not parsed.ok:
        raise RunError("Cannot rewrite file references: the JSON is invalid.")
    from ..jsondoc import TextEdit, apply_edits, dumps, insert_member

    edits = []
    for pointer, new_value in sets:
        node = parsed.root
        tokens = jp.split(pointer)
        for i, token in enumerate(tokens):
            if node is None:  # the root of a valid document, or a node found on the previous token
                raise RunError(f"File reference {pointer} not found.")
            idx = jp.array_index(token)
            if node.kind == "object":
                matches = [m for m in node.members or [] if m.key == token]
                if len(matches) > 1:
                    raise RunError(f"Ambiguous file reference {pointer}: duplicate key {token!r}.")
                if not matches:
                    if i != len(tokens) - 1:
                        raise RunError(f"File reference {pointer} not found.")
                    edits.append(insert_member(text, node, token, dumps(new_value)))
                    node = None
                    break
                node = matches[0].value
            elif node.kind == "array" and idx is not None and idx < len(node.items or []):
                node = (node.items or [])[idx]
            else:
                raise RunError(f"File reference {pointer} not found.")
        if node is not None:
            if node.kind != "string":
                raise RunError(f"File reference {pointer} is not a string.")
            edits.append(TextEdit(node.start, node.end, dumps(new_value)))
    out = apply_edits(text, edits)
    if not parse(out).ok:
        raise RunError("Rewriting file references produced invalid JSON.")
    return out


@dataclass
class Inventory:
    exists: bool
    files: list[tuple[str, int, int]] = field(default_factory=list)  # name, size, mtime_ns
    errors: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [f[0] for f in self.files]


def inventory(folder: Path) -> Inventory:
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return Inventory(False)
    except OSError as e:
        return Inventory(False, errors=[str(e)])
    import stat as _stat

    if _stat.S_ISLNK(st.st_mode):
        return Inventory(True, errors=[tr("run.err.destLink", path=folder)])
    if not _stat.S_ISDIR(st.st_mode):
        return Inventory(True, errors=[tr("run.err.destNotDir", path=folder)])
    inv = Inventory(True)
    names: set[str] = set()
    manifest = folder / MANIFEST_FILE
    if manifest.exists():
        names.add(MANIFEST_FILE)
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
            listed = m.get("outputs") if isinstance(m, dict) else None
            for n in listed if isinstance(listed, list) else []:
                parts = re.split(r"[\\/]", n) if isinstance(n, str) else []
                if isinstance(n, str) and n and not os.path.isabs(n) and not any(p in ("..", ".", "") for p in parts):
                    names.add(n.replace("\\", "/"))
        except (OSError, ValueError):
            pass
    try:
        for entry in os.scandir(folder):
            if RESULT_RE.match(entry.name) or DAT_RE.match(entry.name):
                names.add(entry.name)
    except OSError as e:
        inv.errors.append(str(e))
        return inv
    real_root = os.path.realpath(folder)
    for name in sorted(names):
        p = folder / name
        try:
            s = os.lstat(p)
        except FileNotFoundError:
            continue
        except OSError as e:
            inv.errors.append(f"{p}: {e}")
            continue
        if _stat.S_ISLNK(s.st_mode) or not os.path.realpath(p).startswith(real_root.rstrip(os.sep) + os.sep):
            inv.errors.append(tr("run.err.destLink", path=p))
            continue
        if _stat.S_ISREG(s.st_mode):
            inv.files.append((name, s.st_size, s.st_mtime_ns))
    return inv


def revalidate(plan: RunPlan) -> None:
    case = plan.case
    if case is None or plan.output is None:  # start() accepts only complete plans
        raise RunError("Invalid plan")
    if sha256_file(case.input) != case.input_hash:
        raise RunError(tr("run.err.changed", path=case.input))
    for d in case.dependencies:
        if sha256_file(d.source) != d.digest:
            raise RunError(tr("run.err.changed", path=d.source))
    now = inventory(plan.output)
    if now.errors:
        raise RunError(now.errors[0])
    if now.files != (plan.existing.files if plan.existing else []):
        raise RunError(tr("run.err.changed", path=plan.output))


def listing(folder: Path, limit: int = 50_000) -> dict[str, tuple[int, int]]:
    """Every regular file under ``folder`` (``a/b.dat`` style names) with its size and mtime: a run's
    outputs are what this changed between the start and the end."""
    out: dict[str, tuple[int, int]] = {}
    root = Path(folder)
    stack = [root]
    while stack and len(out) < limit:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_symlink():
                    continue
                if e.is_dir():
                    stack.append(Path(e.path))
                elif e.is_file():
                    st = e.stat()
                    out[Path(e.path).relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
            except OSError:
                continue
    return out


def clear_previous(output: Path, names: list[str], discard: Callable[[Path], bool] | None = None) -> None:
    """Remove the files the previous run wrote (``names``, from its manifest or the result patterns) before
    a new run writes in the same folder: the engine overwrites what it writes again but never deletes what
    it no longer writes (profiles of instants removed, trends of points moved…). ``discard`` sends a file
    to the Recycle Bin when it can (True), else it is deleted. Other files of the folder are not touched."""
    root = os.path.realpath(output)
    for name in names:
        p = Path(output) / name
        try:
            if p.is_symlink() or not p.is_file() or not os.path.realpath(p).startswith(root + os.sep):
                continue
            if discard is None or not discard(p):
                p.unlink()
        except OSError as e:
            raise RunError(tr("run.err.clear", path=p, error=e)) from None
