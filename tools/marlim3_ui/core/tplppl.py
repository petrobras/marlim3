"""Marlim3 → TPL/PPL export for one result folder.

The converter writes into a private temporary folder first. Publication to
the result folder happens only afterwards, with the list of files it would
replace known in advance, so the user confirms before anything is
overwritten and DAT files are never touched. Cancelling before publication
publishes nothing; it never undoes files already published.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import types
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from ..resources import marlim3_tools_dir, marlim3_version
from . import dat

_module: ModuleType | None = None
_module_lock = threading.Lock()


class ConversionUnavailable(RuntimeError):
    pass


class Cancelled(Exception):
    pass


class Busy(RuntimeError):
    """Only one TPL/PPL conversion (single or batch) at a time per application."""


_active = threading.Lock()


def begin() -> None:
    if not _active.acquire(blocking=False):
        raise Busy("A TPL/PPL conversion is already running.")


def end() -> None:
    try:
        _active.release()
    except RuntimeError:
        pass


def is_active() -> bool:
    return _active.locked()


_PKG = "marlim3_ui._marlim3_tools"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ConversionUnavailable(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _converter() -> ModuleType:
    """Load the TPL/PPL converter under a private package name.

    Importing the real ``marlim3`` package would run its ``__init__``, which
    downloads the engine on first import; the converter itself only needs
    ``__version__`` and ``_output_headers``.
    """
    global _module
    with _module_lock:
        if _module is None:
            root = marlim3_tools_dir()
            if root is None:
                raise ConversionUnavailable("marlim3 tools not found")
            pkg = types.ModuleType(_PKG)
            pkg.__path__ = [str(root)]
            pkg.__version__ = marlim3_version()  # type: ignore[attr-defined]
            sys.modules[_PKG] = pkg
            sub = types.ModuleType(_PKG + "._conversores")
            sub.__path__ = [str(root / "_conversores")]
            sys.modules[sub.__name__] = sub
            _load(_PKG + "._output_headers", root / "_output_headers.py")
            _module = _load(_PKG + "._conversores._conversor_marlim3_tplppl",
                            root / "_conversores" / "_conversor_marlim3_tplppl.py")
        return _module


@dataclass
class Conversion:
    source: Path
    staging: Path
    files: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    destination: Path | None = None  # where ``publish`` writes (the source folder when None)

    @property
    def target(self) -> Path:
        return self.destination or self.source

    def discard(self) -> None:
        shutil.rmtree(self.staging, ignore_errors=True)


def _of_each_branch(source: Path, tmp: Path) -> list[Path]:
    """The folder to convert; of a network's, one per branch, with its files under the names the converter knows
    (it gives each output the name of the branch's model, from the files' header)."""
    branches: dict[tuple[int, int], list[Path]] = {}
    for f in sorted(source.iterdir()):
        ident = dat.classify(f.name) if f.is_file() else None
        if ident is not None and ident.branch is not None:
            branches.setdefault(ident.branch, []).append(f)
    out = []
    for (net, i), files in branches.items():
        folder = tmp / f"{net}-{i}"
        folder.mkdir()
        for f in files:
            shutil.copy2(f, folder / f.name.removeprefix(f"Tramo{i}-R-{net}-"))
        out.append(folder)
    return out or [source]


def convert(source: Path, cancel: threading.Event | None = None, use_olga_names: bool = True,
            destination: Path | None = None) -> Conversion:
    """Convert ``source`` into a staging folder, for ``publish`` into ``destination`` (``source`` when None).
    Raises on converter errors."""
    module = _converter()
    source = Path(source).resolve()
    target = Path(destination).resolve() if destination is not None else source
    staging = Path(tempfile.mkdtemp(prefix=".conversion-", dir=target))  # owned area in the destination
    conv = Conversion(source, staging, destination=target)
    try:
        with tempfile.TemporaryDirectory(prefix="marlim3-ui-") as tmp:
            for folder in _of_each_branch(source, Path(tmp)):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                module.convert_to_ppl_tpl(str(folder), str(staging), use_olga_names=use_olga_names)
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        conv.files = sorted(p.name for p in staging.iterdir()
                            if p.is_file() and p.suffix.lower() in (".tpl", ".ppl"))
        conv.conflicts = [n for n in conv.files if (target / n).exists()]
        return conv
    except BaseException:
        conv.discard()
        raise


def publish(conv: Conversion, cancel: threading.Event | None = None) -> list[str]:
    """Move converted files into the destination folder; returns the published names."""
    published: list[str] = []
    try:
        for name in conv.files:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            target = conv.target / name
            if target.exists() and not target.is_file():
                raise OSError(f"Not a regular file: {target}")
            shutil.copy2(conv.staging / name, target.with_name(target.name + ".tmp-publish"))
            os.replace(target.with_name(target.name + ".tmp-publish"), target)
            published.append(name)
        return published
    finally:
        conv.discard()
