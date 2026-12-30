"""Biblioteca: profiles kept as files in a library folder and applied to models.

A **profile** is a table of Y (elevation, m, upwards) against a value: the ambient temperature
(°C) or the ambient current speed (m/s). It is saved as JSON in ``<library>/<kind folder>/``.

A **hydrate curve** (kind ``hydrate``) is kept the same way, with the temperature (°C) as its ``y`` and the
pressure (kgf/cm²) as its values: the hydrate envelope, drawn over the pressure-temperature profiles of a
run (Resultados › Perfis pT). It is not applied to models.

**Applying** a profile to a model writes, for every active duct of the production and service lines,
the value at each relative position of ``condicoesIniciais.compInter``:

* the Y of each duct comes from the geometry (``geometry.build_line``): the model's own coordinates
  when it uses XY (``modoXY``), else from the angles, with the surface (the end of the production line,
  the start of the service line) at Y = 0, as the XY chart draws it; ``reference`` chooses;
* positions sampled: both ends of the duct and every profile point whose Y falls inside it, so the
  piecewise-linear profile is written exactly; outside the table the first or last value holds;
* the new positions are merged with the duct's ``compInter``, and the other series of
  ``condicoesIniciais`` (pressure, holdup, conductivity…) are re-interpolated onto them, so they keep
  their values.

Temperature goes to ``tempExterna`` (ambient) or to ``temp`` (initial condition); speed to
``velExterna``. The ducts can be only those in the well or only those out of it (``portion``: parted where Resumo parts
the lines, by the middle of each duct), or some of them (``only``). ``apply_to_file`` does the same on a model file on
disk (its own keys, one write).
"""

from __future__ import annotations

import bisect
import json
import math
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import geometry
from . import jsonpointer as jp
from . import schema as schema_mod
from . import summary, translation
from .editing import Editor
from .i18n import tr
from .jsondoc import Document, write_atomic
from .model import config, finite, is_obj

FORMAT = "marlim3-profile"
CI = "condicoesIniciais"
POSITIONS = "compInter"
MODEL, SURFACE = "model", "surface"  # Y references
WHOLE, WELL, SUBSEA = PORTIONS = ("whole", "well", "subsea")  # of the lines: the well (and the annulus), or out of it


@dataclass(frozen=True)
class Kind:
    name: str
    folder: str  # under the library folder
    unit: str
    fields: tuple[str, ...]  # condicoesIniciais keys it can be written to (the first: the ambient one)


KINDS = {
    "temperature": Kind("temperature", "temperatura", "degC", ("tempExterna", "temp")),
    "velocity": Kind("velocity", "velocidade", "m/s", ("velExterna",)),
    "hydrate": Kind("hydrate", "hidrato", "kgf/cm2", ()),  # y: temperature (°C); values: pressure
}
APPLIED = tuple(k for k, spec in KINDS.items() if spec.fields)  # the kinds written into models


@dataclass
class Profile:
    kind: str
    name: str = ""
    y: list[float] = field(default_factory=list)
    values: list[float] = field(default_factory=list)

    def points(self) -> list[tuple[float, float]]:
        """The finite points, sorted by Y (a repeated Y keeps its last value)."""
        pts: dict[float, float] = {}
        for y, v in zip(self.y, self.values):
            if finite(y) and finite(v):
                pts[float(y)] = float(v)
        return sorted(pts.items())

    def valid(self) -> bool:
        return len(self.points()) >= 1

    def at(self, y: float) -> float:
        """Linear interpolation; the end values hold outside the table."""
        pts = self.points()
        if not pts:
            raise ValueError("empty profile")
        ys = [p[0] for p in pts]
        i = bisect.bisect_left(ys, y)
        if i <= 0:
            return pts[0][1]
        if i >= len(pts):
            return pts[-1][1]
        (y0, v0), (y1, v1) = pts[i - 1], pts[i]
        return v0 + (v1 - v0) * (y - y0) / (y1 - y0)

    def span(self) -> tuple[float, float] | None:
        pts = self.points()
        return (pts[0][0], pts[-1][0]) if pts else None


# ---- files


def safe_name(name: str) -> str:
    """A file name for ``name`` (letters, digits, spaces, - _ . kept)."""
    cleaned = re.sub(r"[^\w\-. ]+", "_", name.strip(), flags=re.UNICODE).strip(" .")
    return cleaned or "perfil"


def kind_folder(library: Path, kind: str) -> Path:
    return Path(library) / KINDS[kind].folder


def profile_files(library: Path, kind: str) -> list[Path]:
    folder = kind_folder(library, kind)
    if not folder.is_dir():
        return []
    return sorted(folder.glob("*.json"), key=lambda p: p.stem.casefold())


def save_profile(library: Path, profile: Profile) -> Path:
    folder = kind_folder(library, profile.kind)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_name(profile.name)}.json"
    pts = [(float(y), float(v)) for y, v in zip(profile.y, profile.values) if finite(y) and finite(v)]  # as typed
    data = {"format": FORMAT, "kind": profile.kind, "name": profile.name.strip() or path.stem,
            "unit": KINDS[profile.kind].unit, "y": [p[0] for p in pts], "values": [p[1] for p in pts]}
    write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return path


def load_profile(path: Path) -> Profile:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not is_obj(data) or data.get("kind") not in KINDS:
        raise ValueError(f"not a profile: {path}")
    ys, vs = data.get("y"), data.get("values")
    if not isinstance(ys, list) or not isinstance(vs, list):
        raise ValueError(f"not a profile: {path}")
    raw_name = data.get("name")
    name = raw_name if isinstance(raw_name, str) else Path(path).stem
    pairs = [(float(y), float(v)) for y, v in zip(ys, vs) if finite(y) and finite(v)]  # a hole takes its pair along
    return Profile(data["kind"], name, [y for y, _v in pairs], [v for _y, v in pairs])


# ---- geometry


def default_reference(doc: Any) -> str:
    """The model's own coordinates when it uses XY, else the surface at Y = 0."""
    return MODEL if config(doc).get("modoXY") is True else SURFACE


def lines(doc: Any, reference: str) -> list[geometry.Line]:
    """The production and service lines (when present) in ``reference`` coordinates."""
    prod = geometry.build_line(doc, geometry.PRODUCTION)
    serv = geometry.build_line(doc, geometry.SERVICE)
    if reference == SURFACE:
        p2, s2 = geometry.screen_geometry(prod if prod.usable else None, serv if serv.usable else None)
        return [ln for ln in (p2, s2) if ln is not None]
    return [ln for ln in (prod, serv) if ln.usable]


def portion_ducts(doc: Any, portion: str) -> tuple[set[str], list[str]]:
    """The ducts in ``portion``, by pointer, and the lines left out: those where nothing tells the well apart."""
    prod, serv = (geometry.build_line(doc, which) for which in (geometry.PRODUCTION, geometry.SERVICE))
    found: set[str] = set()
    untold = []
    for line, well in zip((prod, serv), summary.wells(doc, prod, serv)):
        if not line.usable:
            continue
        if portion != WHOLE and well is None:
            untold.append(line.line)
            continue
        for seg in line.segments:
            inside = well is not None and well[0] <= (seg.s_start + seg.s_end) / 2 <= well[1]
            if portion == WHOLE or inside == (portion == WELL):
                found.add(seg.pointer)
    return found, untold


@dataclass
class DuctPlan:
    pointer: str
    label: str
    line: str
    y_start: float
    y_end: float
    positions: list[float]
    values: list[float]


def _positions(profile: Profile, y0: float, y1: float) -> list[float]:
    out = [0.0, 1.0]
    if y1 != y0:
        lo, hi = min(y0, y1), max(y0, y1)
        for y, _v in profile.points():
            if lo < y < hi:
                out.append((y - y0) / (y1 - y0))
    return sorted(set(round(p, 12) for p in out))


def plan(doc: Any, profile: Profile, reference: str | None = None, portion: str = WHOLE,
         only: Collection[str] | None = None) -> list[DuctPlan]:
    """What ``profile`` gives each active duct of ``portion`` (``reference``: the model's default when None), of those in
    ``only`` when given."""
    if not profile.valid():
        return []
    ducts = portion_ducts(doc, portion)[0]
    ref = reference or default_reference(doc)
    out = []
    for line in lines(doc, ref):
        for seg in line.segments:
            if seg.pointer not in ducts or only is not None and seg.pointer not in only:
                continue
            y0, y1 = seg.start.y, seg.end.y
            pos = _positions(profile, y0, y1)
            vals = [_tidy(profile.at(y0 + p * (y1 - y0))) for p in pos]
            out.append(DuctPlan(seg.pointer, seg.label, line.line, y0, y1, pos, vals))
    return out


# ---- writing


def _interp(xs: list[float], ys: list[Any], x: float) -> Any:
    """Linear interpolation of a series along ``xs`` (non-numbers: the value at or before ``x``)."""
    i = bisect.bisect_left(xs, x)
    if i < len(xs) and math.isclose(xs[i], x, abs_tol=1e-12):
        return ys[i]
    if i <= 0:
        return ys[0]
    if i >= len(xs):
        return ys[-1]
    a, b = ys[i - 1], ys[i]
    if not (finite(a) and finite(b)):
        return a
    return _tidy(a + (b - a) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]))


def _tidy(v: float) -> float | int:
    r = float(f"{v:.10g}")
    return int(r) if r.is_integer() and abs(r) < 1e15 else r


def duct_changes(duct: Any, pointer: str, target: str, p: DuctPlan) -> list[tuple[str, Any]]:
    """The writes of one duct: ``target`` from the plan, the other series kept on the merged positions."""
    ci_ptr = jp.child(pointer, CI)
    ci = duct.get(CI) if is_obj(duct) else None
    if not is_obj(ci):
        return [(ci_ptr, {POSITIONS: p.positions, target: p.values})]
    raw = ci.get(POSITIONS)
    old: list[float] = [float(v) for v in raw] if isinstance(raw, list) and all(finite(v) for v in raw) else []
    old_ok = len(old) >= 2
    merged = sorted(set(p.positions) | ({round(v, 12) for v in old} if old_ok else set()))
    out: list[tuple[str, Any]] = []
    if not old_ok or merged != old:
        out.append((jp.child(ci_ptr, POSITIONS), merged))
    for key, series in ci.items():
        if key in (POSITIONS, target) or not isinstance(series, list) or not old_ok or len(series) != len(old):
            continue
        new = [_interp(old, series, x) for x in merged]
        if new != series:
            out.append((jp.child(ci_ptr, key), new))
    values = [_interp(p.positions, p.values, x) for x in merged]
    if ci.get(target) != values:
        out.append((jp.child(ci_ptr, target), values))
    return out


def changes(doc: Any, plans: list[DuctPlan], target: str) -> list[tuple[str, Any]]:
    """Every write of ``plans`` (Portuguese pointers), for one ``set_values``."""
    out: list[tuple[str, Any]] = []
    for p in plans:
        duct = _get(doc, p.pointer)
        out += duct_changes(duct, p.pointer, target, p)
    return out


def _get(doc: Any, pointer: str) -> Any:
    node = doc
    for token in jp.split(pointer):
        if isinstance(node, dict):
            node = node.get(token)
        elif isinstance(node, list):
            i = jp.array_index(token)
            node = node[i] if i is not None and i < len(node) else None
        else:
            return None
    return node


@dataclass
class FileResult:
    path: Path
    ducts: int = 0
    writes: int = 0
    error: str | None = None


def apply_to_file(path: Path, profile: Profile, target: str, reference: str | None = None,
                  portion: str = WHOLE) -> FileResult:
    """Apply ``profile`` to the model saved at ``path`` (written in place, keeping its layout)."""
    result = FileResult(Path(path))
    try:
        doc = Document.load(path)
        value = doc.value if doc.parsed.ok else None
        if not is_obj(value):
            raise ValueError("invalid JSON")
        language = schema_mod.detect_language(value)
        model = translation.to_pt(value) if language == "en" else value
        plans = plan(model, profile, reference, portion)
        found = changes(model, plans, target)
        result.ducts = len(plans)
        result.writes = len(found)
        if not plans:
            raise ValueError(tr("lib.err.noDucts"))
        if found:
            if language == "en":
                found = [(translation.doc_pointer(value, p), translation.to_en(v)) for p, v in found]
            Editor(doc, schema_mod.for_language(language)).set_values(found, doc.revision)
            doc.save(path)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        result.error = str(e) or type(e).__name__
    return result
