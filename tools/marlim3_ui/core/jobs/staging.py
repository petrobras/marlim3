"""Before a run: the destination's inventory, the re-check of the inputs, the backup; reference rewriting."""

from __future__ import annotations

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


def backup(job_dir: Path, output: Path, names: list[str]) -> None:
    """Move the inventoried results to ``job_dir/previous-results``; put them back if a move fails."""
    backup = job_dir / "previous-results"
    moved: list[tuple[Path, Path]] = []
    try:
        for name in names:
            src, dst = output / name, backup / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)
            moved.append((src, dst))
    except OSError as e:
        failed = []
        for src, dst in reversed(moved):
            try:
                if src.exists():
                    raise FileExistsError(src)
                os.replace(dst, src)
            except OSError:
                failed.append(str(src))
        msg = tr("run.err.backup", error=e)
        if failed:
            msg += " " + tr("run.err.rollback", count=len(failed), path=backup)
        raise RunError(msg) from None
