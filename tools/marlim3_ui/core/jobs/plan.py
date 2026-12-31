"""Planning a run (no side effects): the case, its dependencies, schema warnings, the destination."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, TYPE_CHECKING

from .. import jsonpointer as jp
from .. import translation
from ..file_refs import references, with_ap_file
from ..i18n import tr
from ..jsondoc import Issue, parse
from ..network import is_network, structure
from ..schema import detect_language
from ..results import output_base
from ..settings import Engine
from .common import path_key, sha256_file
from .staging import Inventory
from ..model import as_dict

if TYPE_CHECKING:
    from ..schema import SchemaIndex

FILES = "files"  # the ``source`` of an issue about a file the model names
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
    system: str  # the engine's -s: "" (a producer), INJETOR or REDE
    ap_default: bool
    schema_warnings: list[str]
    dependencies: list[Dependency]


PVT_POINTER = "/configuracaoInicial/pvtsimArq"
# the options that make the engine open the PVT table (Leitura.cpp, RN-042 and RN-043)
PVT_READERS = ("modeloFluidoTabelaFlash", "modeloFluidoComposicional", "modeloTabelaDinamica", "latente", "modeloCp",
               "modeloJTL")


def unread_table(model: Any) -> str | None:
    """The pointer of a PVT table that ``model`` (Portuguese keys) names and the engine doesn't open: it runs
    without the file."""
    cfg = as_dict(as_dict(model).get("configuracaoInicial"))
    return None if any(cfg.get(k) for k in PVT_READERS) else PVT_POINTER


def model_files(value: Any, base_dir: Path, shown: Callable[[str], str] = jp.display,
                hashed: bool = True) -> tuple[list[Dependency], list[Issue]]:
    """The files ``value`` names, looked for as the engine does (from the model's folder), and what is wrong
    with them, each at the pointer of ``value`` that leads to the file. ``hashed=False`` only looks: no digest."""
    deps: list[Dependency] = []
    issues: list[Issue] = []
    visited: set[str] = set()
    unread: dict[Path | None, str | None] = {None: unread_table(value)}  # per file that names it: a network's branches too

    def visit(node: Any, base: Path, owner: Path | None, origin: str) -> None:
        if owner is not None and owner.suffix.lower() == ".mr3" and isinstance(node, dict):
            node = with_ap_file(translation.to_pt(node) if detect_language(node) == "en" else node)
            unread[owner] = unread_table(node)
        for pointer, name in references(node):
            check(name, pointer, base, owner, origin or pointer)

    def check(name: str, ptr: str, base: Path, owner: Path | None, origin: str) -> None:
        where = f"{owner} {jp.display(ptr)}" if owner else shown(ptr)

        def wrong(key: str, **params: Any) -> None:
            issues.append(Issue(origin, tr(key, **params), "error", FILES))

        if _CONTROL.search(name):
            return wrong("run.err.depPath", pointer=where)
        if Path(name).is_absolute() or PureWindowsPath(name).is_absolute():
            # the engine reads <model folder> + value: an absolute path cannot be found
            return wrong("run.err.depAbsolute", pointer=where, value=name)
        source = base / name
        try:
            source = source.resolve()
            found = source.is_file()
        except OSError:  # a name longer than the system takes (Python before 3.14)
            found = False
        if not found and ptr == unread.get(owner):
            issues.append(Issue(origin, tr("run.warn.depUnread", pointer=where, value=name), "warning", FILES))
            return None
        if not found:
            return wrong("run.err.depMissing", pointer=where, value=name, path=source)
        try:
            digest = sha256_file(source) if hashed else ""
            dep = Dependency(ptr, name, source, digest, owner)
            deps.append(dep)
            if source.suffix.lower() not in (".json", ".mr3"):  # the latter: the branches of a network
                return None
            parsed = parse(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            return wrong("run.err.depUnreadable", pointer=where, error=e)
        if not parsed.ok:
            return wrong("run.err.depInvalidJson", path=source, error=parsed.issues[-1].message)
        dep.is_json = True
        if path_key(source) not in visited:
            visited.add(path_key(source))
            visit(parsed.root.to_python() if parsed.root else None, source.parent, source, origin)
        return None

    visit(value, base_dir, None, "")
    return deps, issues


def collect_dependencies(value: Any, base_dir: Path) -> tuple[list[Dependency], list[str]]:
    """``model_files`` with the messages alone of what keeps a run from starting."""
    deps, issues = model_files(value, base_dir)
    return deps, [i.message for i in issues if i.severity == "error"]


def ap_file(input_file: Path) -> Path | None:
    """The parametric analysis file that a run of the model at ``input_file`` reads, there or not."""
    try:
        parsed = parse(Path(input_file).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    value = parsed.root.to_python() if parsed.ok and parsed.root is not None else None
    if not isinstance(value, dict):
        return None
    model = translation.to_pt(value) if detect_language(value) == "en" else value
    cfg = as_dict(with_ap_file(model).get("configuracaoInicial"))
    name = cfg.get("arquivoAP")
    return Path(input_file).parent / name if cfg.get("AP") is True and isinstance(name, str) and name.strip() else None


def file_issues(model: Any, folder: Path) -> list[Issue]:
    """What is wrong with the files a ``model`` (Portuguese keys) kept in ``folder`` names: with any error of
    these, a run does not start."""
    return model_files(with_ap_file(model), folder, hashed=False)[1] if isinstance(model, dict) else []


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


def prepare_case(input_file: Path, schema: SchemaIndex | None = None,
                 data: bytes | None = None) -> tuple[PreparedCase | None, list[str]]:
    """The case at ``input_file`` ready to run, or what keeps it from running. ``data`` stands for the file's
    content (a model with changes not saved yet, only checked)."""
    input_file = Path(input_file).resolve()
    try:
        data = input_file.read_bytes() if data is None else data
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
    english = detect_language(value) == "en"  # read with Portuguese keys, as the engine does
    model = translation.to_pt(value) if english else value
    working = with_ap_file(model)
    deps, issues = model_files(
        working, input_file.parent, lambda p: jp.display(translation.doc_pointer(value, p) if english else p))
    errors = [i.message for i in issues if i.severity == "error"]
    network = is_network(model)
    if network:
        errors += [f"{jp.display(i.pointer)}: {i.message}" for i in structure(model)]
        if english:  # the engine translates a branch model, not a network
            errors.append(tr("network.err.english"))
    if errors:
        return None, errors
    warnings += [i.message for i in issues]
    return PreparedCase(
        input_file, text, hashlib.sha256(data).hexdigest(),
        "REDE" if network else "INJETOR" if model.get("sistema") == "INJETOR" else "",
        working is not model, warnings, deps,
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
    input: Path | None = None  # the model, also when ``case`` could not be prepared

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.existing and self.existing.files)
