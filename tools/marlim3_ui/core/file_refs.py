"""The files a model names, for whoever has to find them (a run's plan) or to keep them found when the model is
written in another folder (the case generator, the converters).

The engine reads each from the model's folder: the keys of ``FILE_KEYS`` anywhere, those of ``MESH_KEYS`` in a
``malha`` object, the branches of a network (``Arquivos``), and ``leituraAP.json`` when a parametric analysis
names no file.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import jsonpointer as jp
from . import translation
from .schema import detect_language

FILE_KEYS = frozenset({"pvtsimArq", "SnapShotArq", "arquivoAP", "arquivoPvtsim", "arquivoWax", "arquivo"})
MESH_KEYS = frozenset({"elemento", "no", "poly"})  # files of a "malha" object (solver.cpp reads them from -p)
AP_DEFAULT = "leituraAP.json"


@dataclass(frozen=True)
class Moved:
    """A file name of a model written in another folder."""

    pointer: str  # in the document, with its own keys
    source: Path  # the file
    reference: str | None  # its name now; None: on another volume, where no relative name leads (left absolute)

    @property
    def key(self) -> str:
        return jp.split(self.pointer)[-1]


def is_file(pointer: str, value: Any) -> bool:
    """Whether the ``value`` at ``pointer`` (Portuguese keys) is the name of a file."""
    tokens = jp.split(pointer)
    if not tokens or not isinstance(value, str):
        return False
    return tokens[-1] in FILE_KEYS or tokens[-2:-1] == ["malha"] and tokens[-1] in MESH_KEYS or \
        len(tokens) == 2 and tokens[0] == "Arquivos" and tokens[1].isdigit()


def references(model: Any, pointer: str = "") -> Iterator[tuple[str, str]]:
    """(pointer, name) of every file named in ``model`` (Portuguese keys); a blank name is none."""
    items: Iterator[tuple[Any, Any]] = iter(())
    if isinstance(model, dict):
        items = iter(model.items())
    elif isinstance(model, list):
        items = iter(enumerate(model))
    for key, value in items:
        at = jp.child(pointer, key)
        if isinstance(value, (dict, list)):
            yield from references(value, at)
        elif is_file(at, value) and value.strip():
            yield at, value


def with_ap_file(model: dict[str, Any]) -> dict[str, Any]:
    """``model`` (Portuguese keys) as the engine reads it: an AP with no file named reads ``leituraAP.json``."""
    cfg = model.get("configuracaoInicial")
    if isinstance(cfg, dict) and cfg.get("AP") is True and "arquivoAP" not in cfg:
        return dict(model, configuracaoInicial=dict(cfg, arquivoAP=AP_DEFAULT))
    return model


def rebase(document: Any, folder: Path, destination: Path) -> list[Moved]:
    """Rename the files that ``document`` (in either language), read in ``folder``, names, so that they are found
    from ``destination``. The default AP file gets its name written: it would be looked for beside the new model."""
    if not isinstance(document, dict):
        return []
    english = detect_language(document) == "en"
    model = with_ap_file(translation.to_pt(document) if english else document)
    moved = []
    for pointer, name in list(references(model)):
        source = Path(os.path.normpath(folder / name))  # an absolute name stays itself
        try:
            reference = os.path.relpath(source, destination).replace("\\", "/")
        except ValueError:
            reference = None
        at = translation.doc_pointer(document, pointer) if english else pointer
        *parents, last = jp.split(at)
        node: Any = document
        for token in parents:
            node = node[int(token)] if isinstance(node, list) else node[token]
        node[last if isinstance(node, dict) else int(last)] = str(source) if reference is None else reference
        moved.append(Moved(at, source, reference))
    return moved
