"""Steady radial wall conduction of a cross-section.

    S   = Σ ln(ro/ri) / k
    U   = 1 / (r_inner · S)
    TEC = 2π / S

Never returns an arbitrary coefficient: any problem yields ``None`` plus
diagnostics. Convection and formation are not part of this calculation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from . import jsonpointer as jp
from .jsondoc import Issue
from .model import as_list, finite, is_active, is_obj


@dataclass
class SectionThermal:
    pointer: str
    index: int
    id: Any
    label: str
    inner_diameter: float | None = None
    outer_diameter: float | None = None
    roughness: float | None = None
    layer_count: int = 0
    S: float | None = None
    U: float | None = None
    TEC: float | None = None
    diagnostics: list[Issue] = field(default_factory=list)
    radii: list[float] = field(default_factory=list)  # flow radius, then each layer's outer radius


def _issue(pointer: str, message: str, severity: str = "error") -> Issue:
    return Issue(pointer, message, severity=severity, source="geometry")


def active_materials(doc: dict[str, Any]) -> dict[Any, tuple[dict[str, Any], str]]:
    out: dict[Any, tuple[dict[str, Any], str]] = {}
    for i, m in enumerate(as_list(doc.get("material"))):
        if is_obj(m) and is_active(m) and finite(m.get("id")) and m["id"] not in out:
            out[m["id"]] = (m, jp.join(["material", i]))
    return out


def section_thermal(doc: dict[str, Any], index: int,
                    materials: dict[Any, tuple[dict[str, Any], str]] | None = None) -> SectionThermal:
    sections = as_list(doc.get("secaoTransversal"))
    pointer = jp.join(["secaoTransversal", index])
    sec = sections[index] if 0 <= index < len(sections) else None
    if not is_obj(sec):
        r = SectionThermal(pointer, index, None, f"#{index}")
        r.diagnostics.append(_issue(pointer, "Cross-section must be an object"))
        return r
    sid = sec.get("id") if finite(sec.get("id")) else None
    named = isinstance(sec.get("rotulo"), str) and sec["rotulo"].strip()
    label = sec["rotulo"] if named else f"#{index if sid is None else sid}"
    r = SectionThermal(pointer, index, sid, label)
    d = r.diagnostics
    rough = sec.get("rugosidade")
    r.roughness = rough if finite(rough) and rough >= 0 else None
    layers = as_list(sec.get("camadas"))
    r.layer_count = len(layers)
    if not is_active(sec):
        d.append(_issue(jp.child(pointer, "ativo"), "Cross-section is disabled", "warning"))
    din = sec.get("diametroInterno")
    inner_r = din / 2 if finite(din) else math.nan
    if inner_r > 0:
        r.inner_diameter = 2 * inner_r
    else:
        d.append(_issue(jp.child(pointer, "diametroInterno"), "Inner radius must be positive and finite"))
    annular = sec.get("anular") in (True, 1)
    dout = sec.get("diametroExterno")
    if annular:
        d.append(_issue(jp.child(pointer, "anular"), "Annular heat path has no single series wall equivalent", "warning"))
        if not finite(dout) or dout <= 2 * inner_r:
            d.append(_issue(jp.child(pointer, "diametroExterno"),
                            "Annular outer flow diameter must exceed the inner flow diameter"))
    mats = materials if materials is not None else active_materials(doc)
    radius = (dout / 2 if finite(dout) else math.nan) if annular else inner_r
    S = 0.0
    radii_ok = True
    last_ro = None
    if radius > 0 and math.isfinite(radius):
        r.radii.append(radius)
    for j, raw in enumerate(layers):
        layer = raw if is_obj(raw) else {}
        by_thickness = isinstance(layer.get("tipoMedicaoCamada"), str) and layer["tipoMedicaoCamada"].upper() == "ESPESSURA"
        if by_thickness:
            t = layer.get("espessura")
            ro = radius + t if finite(t) else math.nan
        else:
            dd = layer.get("diametro")
            ro = dd / 2 if finite(dd) else math.nan
        mat_id = layer.get("idMaterial")
        mat = mats.get(mat_id) if finite(mat_id) else None
        k_raw = mat[0].get("condutividade") if mat else None
        k = k_raw if finite(k_raw) and k_raw > 0 else None
        layer_ptr = jp.join(["secaoTransversal", index, "camadas", j])
        if not (radius > 0 and math.isfinite(ro) and ro > radius):
            radii_ok = False
            d.append(_issue(jp.child(layer_ptr, "espessura" if by_thickness else "diametro"),
                            f"Layer {j}: radii must be positive, finite and increasing"))
        if not mat:
            d.append(_issue(jp.child(layer_ptr, "idMaterial"), f"Layer {j}: material {mat_id!r} is missing or disabled"))
        elif k is None:
            d.append(_issue(mat[1] + "/condutividade", f"Layer {j}: material {mat_id!r} needs a positive conductivity"))
        if k is not None and radius > 0 and math.isfinite(ro) and ro > radius:
            S += math.log(ro / radius) / k
        if math.isfinite(ro):
            radius = ro
            last_ro = ro
            r.radii.append(ro)
    if not layers:
        d.append(_issue(jp.child(pointer, "camadas"), "At least one wall layer is required"))
    if radii_ok and layers and last_ro is not None:
        r.outer_diameter = 2 * last_ro
    if not d and S > 0:
        U = 1 / (inner_r * S)
        TEC = 2 * math.pi / S
        if math.isfinite(U) and math.isfinite(TEC):
            r.S, r.U, r.TEC = S, U, TEC
    elif not d:
        d.append(_issue(pointer, "Wall resistance must be positive and finite"))
    return r


def format_sig3(v: float | None) -> str:
    if v is None or not math.isfinite(v):
        return ""
    return f"{v:.3g}" if abs(v) < 1e3 else f"{float(f'{v:.3g}'):.0f}"
