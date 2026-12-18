"""Planning a run (no side effects): the case, its dependencies, schema warnings, the destination."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, TYPE_CHECKING

from .. import jsonpointer as jp
from ..i18n import tr
from ..jsondoc import parse
from ..results import output_base
from ..settings import Engine
from .common import path_key, sha256_file
from .staging import Inventory
from ..model import as_dict

if TYPE_CHECKING:
    from ..schema import SchemaIndex

DEPENDENCY_KEYS = frozenset({"pvtsimArq", "SnapShotArq", "arquivoAP", "arquivoPvtsim", "arquivoWax", "arquivo"})
MESH_KEYS = frozenset({"elemento", "no", "poly"})  # files of a "malha" object (solver.cpp reads them from -p)
AP_DEFAULT = "leituraAP.json"
_CONTROL = re.compile(r"[\x00-\x1f]")


def destination(input_file: Path, engine_id: str, engine_count: int, setting: str | None) -> Path:
    """``base`` for one engine, sibling ``base_<id>`` for several (never a subfolder)."""
    base = output_base(input_file, setting)
    return base if engine_count <= 1 else base.with_name(f"{base.name}_{engine_id}")


@dataclass
class Dependency:
    pointer: str
    value: str
    source: Path
    digest: str
    owner: Path | None = None  # auxiliary JSON that references it (None: the model)
    is_json: bool = False


@dataclass
class PreparedCase:
    input: Path
    text: str
    input_hash: str
    injector: bool
    ap_default: bool
    schema_warnings: list[str]
    dependencies: list[Dependency]


def _pointer_tokens(obj: Any, base: str) -> Any:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield jp.child(base, k), k, v
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield jp.child(base, i), None, v


def collect_dependencies(value: Any, base_dir: Path) -> tuple[list[Dependency], list[str]]:
    deps: list[Dependency] = []
    errors: list[str] = []
    visited: set[str] = set()

    def visit(node: Any, ptr: str, base: Path, owner: Path | None) -> None:
        in_mesh = jp.split(ptr)[-1:] == ["malha"]
        for child_ptr, key, child in _pointer_tokens(node, ptr):
            if (key in DEPENDENCY_KEYS or (in_mesh and key in MESH_KEYS)) and isinstance(child, str):
                if not child.strip():
                    continue
                where = f"{owner} {jp.display(child_ptr)}" if owner else jp.display(child_ptr)
                if _CONTROL.search(child):
                    errors.append(tr("run.err.depPath", pointer=where))
                    continue
                if Path(child).is_absolute() or PureWindowsPath(child).is_absolute():
                    # the engine reads <model folder> + value: an absolute path cannot be found
                    errors.append(tr("run.err.depAbsolute", pointer=where, value=child))
                    continue
                source = (base / child).resolve()
                if not source.is_file():
                    errors.append(tr("run.err.depMissing", pointer=where, value=child, path=source))
                    continue
                try:
                    digest = sha256_file(source)
                except OSError as e:
                    errors.append(tr("run.err.depUnreadable", pointer=where, error=e))
                    continue
                dep = Dependency(child_ptr, child, source, digest, owner)
                deps.append(dep)
                if source.suffix.lower() == ".json":
                    try:
                        parsed = parse(source.read_text(encoding="utf-8"))
                    except (OSError, UnicodeDecodeError) as e:
                        errors.append(tr("run.err.depUnreadable", pointer=where, error=e))
                        continue
                    if not parsed.ok:
                        errors.append(tr("run.err.depInvalidJson", path=source, error=parsed.issues[-1].message))
                        continue
                    dep.is_json = True
                    if path_key(source) not in visited:
                        visited.add(path_key(source))
                        visit(parsed.root.to_python() if parsed.root else None, "", source.parent, source)
            elif isinstance(child, (dict, list)):
                visit(child, child_ptr, base, owner)

    visit(value, "", base_dir, None)
    return deps, errors


def schema_warnings(value: dict[str, Any], schema: SchemaIndex | None) -> list[str]:
    out: list[str] = []
    if schema is not None:
        out.extend(f"{jp.display(i.pointer)}: {i.message}" for i in schema.validate(value))
    cfg = as_dict(value.get("configuracaoInicial"))

    def blank(v: Any) -> bool:
        return not isinstance(v, str) or not v.strip()

    if cfg.get("modeloFluidoTabelaFlash") is True and value.get("sistema") != "INJETOR" and blank(cfg.get("pvtsimArq")):
        out.append("/configuracaoInicial/pvtsimArq: required by the PVT table fluid model but not informed.")
    if cfg.get("condicaoInicial") == 2 and blank(cfg.get("SnapShotArq")):
        out.append("/configuracaoInicial/SnapShotArq: required for snapshot initial conditions but not informed.")
    return out


def prepare_case(input_file: Path, schema: SchemaIndex | None = None) -> tuple[PreparedCase | None, list[str]]:
    input_file = Path(input_file).resolve()
    try:
        data = input_file.read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return None, [tr("run.err.inputUnreadable", path=input_file, error=e)]
    if text.startswith("\ufeff"):  # the engine's reader refuses it ("Valor indevido ou inesperado")
        return None, [tr("run.err.bom", path=input_file)]
    parsed = parse(text)
    root = parsed.root
    if not parsed.ok or root is None or root.kind != "object":
        msg = parsed.issues[-1].message if parsed.issues else "parse error"
        return None, [tr("run.err.inputInvalid", path=input_file, error=msg)]
    value = root.to_python()
    warnings = [f"{jp.display(i.pointer)}: {i.message}" for i in parsed.issues]
    warnings += schema_warnings(value, schema)
    raw_cfg = value.get("configuracaoInicial")
    cfg = raw_cfg if isinstance(raw_cfg, dict) else None
    ap_default = bool(cfg and cfg.get("AP") is True and "arquivoAP" not in cfg)
    working = value
    if ap_default and cfg is not None:
        working = dict(value, configuracaoInicial=dict(cfg, arquivoAP=AP_DEFAULT))
    deps, errors = collect_dependencies(working, input_file.parent)
    if errors:
        return None, errors
    return PreparedCase(
        input_file, text, hashlib.sha256(data).hexdigest(), value.get("sistema") == "INJETOR",
        ap_default, warnings, deps,
    ), []


@dataclass
class RunPlan:
    case: PreparedCase | None
    engine: Engine | None
    output: Path | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    existing: Inventory | None = None
    engine_version: str | None = None

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.existing and self.existing.files)
