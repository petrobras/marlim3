"""Reconstruction of the production and service lines.

Coordinates keep the input reference while ``s`` (measured length) and the
cell order always follow the flow. ``screen_geometry`` then moves both lines
to a common reference with the surface at (0, 0).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field, replace
from typing import Any

from . import jsonpointer as jp
from .i18n import tr
from .jsondoc import Issue
from .model import as_list, config, finite, is_active, is_obj, safe_int
from .thermal import active_materials, section_thermal

MAX_CELLS = 1_000_000
PRODUCTION = "production"
SERVICE = "service"


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass
class Segment:
    pointer: str
    index: int
    id: Any
    label: str
    start: Point
    end: Point
    length: float
    s_start: float = 0.0
    s_end: float = 0.0
    cell_bounds: list[float] = field(default_factory=list)
    section_id: Any = None
    section_pointer: str | None = None
    inner_diameter: float | None = None
    outer_diameter: float | None = None  # of an annular section: the casing's bore, m
    flow_area: float | None = None  # m²
    roughness: float | None = None
    tec: float | None = None
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class Line:
    line: str
    enabled: bool
    reversed: bool = False
    segments: list[Segment] = field(default_factory=list)
    total_length: float = 0.0
    cell_count: int = 0
    min_cell: float | None = None
    max_cell: float | None = None
    min_cell_pointer: str | None = None
    max_cell_pointer: str | None = None
    diagnostics: list[Issue] = field(default_factory=list)
    _starts: list[float] | None = field(default=None, repr=False)
    _bounds: list[float] | None = field(default=None, repr=False)

    @property
    def usable(self) -> bool:
        return self.enabled and bool(self.segments)

    def boundaries(self) -> list[float]:
        """Global cell boundaries in flow order (deduplicated at duct joints)."""
        if self._bounds is None:
            out: list[float] = []
            for seg in self.segments:
                for s in seg.cell_bounds:
                    if not out or s > out[-1]:
                        out.append(s)
            self._bounds = out
        return self._bounds

    def position_at(self, s: float) -> tuple[float, float, Segment] | None:
        if not finite(s) or not self.segments:
            return None
        if self._starts is None:
            self._starts = [seg.s_start for seg in self.segments]
        i = bisect.bisect_right(self._starts, s) - 1
        if i < 0:
            return None
        seg = self.segments[i]
        if s > seg.s_end:
            return None
        f = (s - seg.s_start) / seg.length if seg.length > 0 else 0.0
        return (
            seg.start.x + f * (seg.end.x - seg.start.x),
            seg.start.y + f * (seg.end.y - seg.start.y),
            seg,
        )


def _issue(pointer: str, key: str, severity: str = "error", **params: Any) -> Issue:
    return Issue(pointer, tr(key, **params), severity=severity, source="geometry")


def _active_sections(doc: dict[str, Any]) -> dict[Any, tuple[int, dict[str, Any]]]:
    out: dict[Any, tuple[int, dict[str, Any]]] = {}
    sections = doc.get("secaoTransversal")
    for i, sec in enumerate(sections if isinstance(sections, list) else []):
        if is_obj(sec) and is_active(sec) and finite(sec.get("id")) and sec["id"] not in out:
            out[sec["id"]] = (i, sec)
    return out


def _cells_of(raw: dict[str, Any], list_key: str, index: int, total: int, diag: list[Issue]) -> list[float]:
    """Cell lengths of a discretized duct, or ``[]`` with a diagnostic."""
    if raw.get("agrupamento") is not False:
        groups = as_list(raw.get("discretizacao"))
        cells: list[float] = []
        for g, group in enumerate(groups):
            group = group if is_obj(group) else {}
            count, dx = group.get("nCelulas"), group.get("comprimento")
            ptr = jp.join([list_key, index, "discretizacao", g])
            if not safe_int(count) or count <= 0 or not finite(dx) or dx <= 0:
                diag.append(_issue(ptr, "geo.discretization"))
                return []
            if total + len(cells) + count > MAX_CELLS:
                diag.append(_issue(ptr, "geo.cellLimit", limit=MAX_CELLS))
                return []
            cells.extend([float(dx)] * count)
        return cells
    dxs = as_list(raw.get("dxCelula"))
    if not dxs:
        return []
    if total + len(dxs) > MAX_CELLS or not all(finite(v) and v > 0 for v in dxs):
        diag.append(_issue(jp.join([list_key, index, "dxCelula"]), "geo.dxInvalid"))
        return []
    return [float(v) for v in dxs]


def flow_area(section: dict[str, Any]) -> float | None:
    """The area the fluid flows through, m², as the engine computes it (``Geometria.h``): the bore, or in an
    annular section the ring between ``diametroInterno`` and ``diametroExterno``."""
    inner, outer = section.get("diametroInterno"), section.get("diametroExterno")
    if not finite(inner) or inner <= 0:
        return None
    if section.get("anular") not in (True, 1):
        return math.pi * float(inner) ** 2 / 4
    if not finite(outer) or outer <= inner:
        return None
    return math.pi * (float(outer) ** 2 - float(inner) ** 2) / 4


def build_line(doc: Any, which: str) -> Line:
    if which not in (PRODUCTION, SERVICE):
        raise ValueError(f"Unknown line {which!r}")
    doc = doc if is_obj(doc) else {}
    cfg = config(doc)
    production = which == PRODUCTION
    result = Line(which, production or cfg.get("linhaGas") is True)
    if not result.enabled:
        return result
    diag = result.diagnostics
    list_key = "dutosProducao" if production else "dutosServico"
    x_key, y_key = ("xProdInicio", "yProdInicio") if production else ("xServInicio", "yServInicio")
    for key in (x_key, y_key):
        if key in cfg and not finite(cfg[key]):
            diag.append(_issue(jp.join(["configuracaoInicial", key]), "geo.originInvalid"))
            return result
    x = float(cfg.get(x_key, 0))
    y = float(cfg.get(y_key, 0))
    xy_mode = cfg.get("modoXY") is True
    reverse = production and cfg.get("sentidoGeometriaSegueEscoamento") is False
    result.reversed = reverse
    sections = _active_sections(doc)
    materials = active_materials(doc)
    tec_cache: dict[int, float | None] = {}
    ids: dict[Any, str] = {}
    ducts = doc.get(list_key) if isinstance(doc.get(list_key), list) else []
    built: list[tuple[Segment, list[float]]] = []
    total_cells = 0

    for index, raw in enumerate(ducts):
        pointer = jp.join([list_key, index])
        if not is_obj(raw):
            diag.append(_issue(pointer, "geo.ductNotObject"))
            break
        if not is_active(raw):
            continue
        cells: list[float] = []
        if xy_mode:
            if not finite(raw.get("xCoor")) or not finite(raw.get("yCoor")):
                bad = "yCoor" if finite(raw.get("xCoor")) else "xCoor"
                diag.append(_issue(jp.join([list_key, index, bad]), "geo.xyMissing"))
                break
            end_x, end_y = float(raw["xCoor"]), float(raw["yCoor"])
            length = math.hypot(end_x - x, end_y - y)
            count = raw.get("nCelulas_XY")
            count_ptr = jp.join([list_key, index, "nCelulas_XY"])
            if not safe_int(count) or count <= 0:
                diag.append(_issue(count_ptr, "geo.cellCount"))
            elif total_cells + count > MAX_CELLS:
                diag.append(_issue(count_ptr, "geo.cellLimit", "warning", limit=MAX_CELLS))
            else:
                cells = [length / count] * count
        else:
            cells = _cells_of(raw, list_key, index, total_cells, diag)
            if not cells:
                diag.append(_issue(pointer, "geo.noDiscretization"))
                break
            angle = raw.get("angulo")
            if not finite(angle):
                diag.append(_issue(jp.join([list_key, index, "angulo"]), "geo.angle"))
                break
            length = math.fsum(cells)
            # Angles stay relative to the flow even when the input order is reversed.
            direction = -1.0 if reverse else 1.0
            end_x = x + direction * length * math.cos(angle)
            end_y = y + direction * length * math.sin(angle)
        if not (length > 0 and math.isfinite(length) and math.isfinite(end_x) and math.isfinite(end_y)):
            diag.append(_issue(pointer, "geo.length"))
            break

        duct_id = raw.get("id")
        id_ptr = jp.join([list_key, index, "id"])
        if not safe_int(duct_id):
            diag.append(_issue(id_ptr, "geo.idInteger"))
        elif duct_id in ids:
            diag.append(_issue(id_ptr, "geo.idDuplicate", id=duct_id, other=ids[duct_id]))
        else:
            ids[duct_id] = pointer

        section_id = raw.get("idCorte")
        section = sections.get(section_id) if finite(section_id) else None
        inner = outer = rough = tec = area = None
        section_ptr = None
        cut_ptr = jp.join([list_key, index, "idCorte"])
        if section is None:
            diag.append(_issue(cut_ptr, "geo.sectionMissing", id=section_id))
        else:
            s_index, sv = section
            section_ptr = jp.join(["secaoTransversal", s_index])
            d_in = sv.get("diametroInterno")
            inner = float(d_in) if finite(d_in) and d_in > 0 else None
            area = flow_area(sv)
            d_out = sv.get("diametroExterno")
            outer = float(d_out) if sv.get("anular") in (True, 1) and finite(d_out) and d_out > 0 else None
            r = sv.get("rugosidade")
            rough = float(r) if finite(r) and r >= 0 else None
            if inner is None:
                diag.append(_issue(cut_ptr, "geo.sectionNoDiameter", id=section_id))
            if s_index not in tec_cache:
                tec_cache[s_index] = section_thermal(doc, s_index, materials).TEC
            tec = tec_cache[s_index]

        total_cells += len(cells)
        rotulo = raw.get("rotulo")
        label = rotulo if isinstance(rotulo, str) and rotulo.strip() else f"#{duct_id}"
        seg = Segment(
            pointer=pointer, index=index, id=duct_id, label=label,
            start=Point(x, y), end=Point(end_x, end_y), length=length,
            section_id=section_id, section_pointer=section_ptr,
            inner_diameter=inner, outer_diameter=outer, flow_area=area, roughness=rough, tec=tec, config=raw,
        )
        built.append((seg, cells))
        x, y = end_x, end_y

    if not built:
        diag.append(_issue(jp.join([list_key]), "geo.noGeometry"))
    if reverse:
        built.reverse()
        for seg, cells in built:
            seg.start, seg.end = seg.end, seg.start
            cells.reverse()

    s = 0.0
    for seg, cells in built:
        seg.s_start = s
        seg.s_end = s + seg.length
        if cells:
            bounds = [s]
            acc = s
            last = len(cells) - 1
            for i, dx in enumerate(cells):
                acc = seg.s_end if i == last else acc + dx
                bounds.append(acc)
            seg.cell_bounds = bounds
            lo, hi = min(cells), max(cells)
            if result.min_cell is None or lo < result.min_cell:
                result.min_cell, result.min_cell_pointer = lo, seg.pointer
            if result.max_cell is None or hi > result.max_cell:
                result.max_cell, result.max_cell_pointer = hi, seg.pointer
        else:
            seg.cell_bounds = [seg.s_start, seg.s_end]
        result.cell_count += len(cells)
        s = seg.s_end
        result.segments.append(seg)
    result.total_length = s
    return result


def _shift(line: Line, origin: Point, mirror: bool) -> Line:
    def tr_point(p: Point) -> Point:
        dx = p.x - origin.x
        return Point(-dx if mirror and dx != 0 else dx, p.y - origin.y)

    segs = [replace(seg, start=tr_point(seg.start), end=tr_point(seg.end)) for seg in line.segments]
    return replace(line, segments=segs, _starts=None, _bounds=line._bounds)


def screen_geometry(production: Line | None, service: Line | None,
                    mirror_service: bool = False) -> tuple[Line | None, Line | None]:
    """Common screen reference: surface at (0, 0) for both lines."""
    prod = serv = None
    if production is not None:
        origin = production.segments[-1].end if production.segments else Point(0, 0)
        prod = _shift(production, origin, False)
    if service is not None:
        origin = service.segments[0].start if service.segments else Point(0, 0)
        serv = _shift(service, origin, mirror_service)
    return prod, serv


def polyline(line: Line) -> tuple[list[float], list[float]]:
    """Vertices of the whole line (one point per duct joint)."""
    xs: list[float] = []
    ys: list[float] = []
    for seg in line.segments:
        if not xs or (xs[-1], ys[-1]) != (seg.start.x, seg.start.y):
            if xs:
                xs.append(math.nan)
                ys.append(math.nan)
            xs.append(seg.start.x)
            ys.append(seg.start.y)
        xs.append(seg.end.x)
        ys.append(seg.end.y)
    return xs, ys
