"""Accessory placement on the reconstructed lines.

Only active objects on enabled lines with a finite position inside the line
are placed. Tooltips keep the *requested* configuration; the drawn point is
the discrete cell centre/boundary the engine will use.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field, replace
from typing import Any

from . import jsonpointer as jp
from .geometry import PRODUCTION, SERVICE, Line, Segment
from .model import config, finite, is_active, is_obj

PRODUCTION_CENTER = ("ipr", "valvula", "fonteLiquido", "fonteMassa", "fonteGas",
                     "fontePoroRadial", "fontePoro2D", "fontePressao")
PRODUCTION_BOUNDARY = ("bcs", "multibcs", "bombaVolumetrica", "deltaPressao", "fonteCalor", "master1")
SERVICE_BOUNDARY = ("master2",)
SERVICE_START = ("gasInj", "chokeInj")
PRODUCTION_END = ("chokeSup", "separador")
INJECTOR_START = ("CondicaoContPocInjec",)
CONFIG_START = ("condicaoPressao", "condicaoVazPres")

ICONS: dict[str, str] = {
    "bcs": "_BCS.svg", "multibcs": "_BCS.svg", "bombaVolumetrica": "_BombaVolumetrica.svg",
    "chokeInj": "_ChokeInjecao.svg", "chokeSup": "_ChokeSuperficie.svg", "fonteGas": "_FonteGas.svg",
    "fonteLiquido": "_FonteLiquido.svg", "fonteMassa": "_FonteMassa.svg", "fontePressao": "_FontePressao.svg",
    "condicaoPressao": "_FontePressao.svg", "condicaoVazPres": "_FontePressao.svg",
    "CondicaoContPocInjec": "_FontePressao.svg", "gasInj": "_FontePressaoGL.svg", "ipr": "_IPR.svg",
    "deltaPressao": "_IncrementoPressao.svg", "master1": "_Master1.svg", "master2": "_Master2.svg",
    "pig": "_Pig.svg", "fonteGasLift": "_VGL.svg", "valvula": "_Valvula.svg", "separador": "_Separador.svg",
}

MASTER1_OFFSET = 0.01  # m, on the flow-coordinate side


@dataclass(frozen=True)
class Endpoint:
    s: float
    x: float
    y: float


@dataclass
class Accessory:
    key: str
    pointer: str
    line: str
    s: float
    x: float
    y: float
    anchor: str  # center | boundary | start | end | gaslift
    requested: dict[str, Any]
    role: str | None = None  # pig: launcher | receiver
    endpoints: dict[str, Endpoint] = field(default_factory=dict)

    @property
    def icon(self) -> str | None:
        return ICONS.get(self.key)


def _snap(bounds: list[float], s: float, kind: str) -> float | None:
    """Snap to a cell centre or a cell's downstream boundary.

    Mirrors the engine lookup (Leitura.cpp buscaIndiceFrontP/G), including its
    tie-break, rather than a generic nearest-point search.
    """
    n = len(bounds) - 1
    if n < 1:
        return None
    if kind == "center":
        keys = [(bounds[i] + bounds[i + 1]) / 2 for i in range(n)]
    else:
        keys = bounds[1:]
    index = min(bisect.bisect_left(keys, s), n - 1)
    if index > 0:
        current = keys[index]
        previous = keys[index - 1] if kind == "center" else bounds[index - 1]
        if abs(current - s) >= abs(previous - s):
            index -= 1
    return keys[index]


def locate(line: Line | None, requested: Any, kind: str, input_reference: bool) -> Endpoint | None:
    """Position on ``line`` for a requested measured length.

    ``input_reference``: the request is measured in input order, so it is
    mirrored when the production geometry is reversed.
    """
    if line is None or not line.usable or not finite(requested):
        return None
    if requested < 0 or requested > line.total_length:
        return None
    s = line.total_length - requested if input_reference and line.reversed else float(requested)
    if kind != "exact":
        snapped = _snap(line.boundaries(), s, kind)
        if snapped is None:
            return None
        s = snapped
    p = line.position_at(s)
    return Endpoint(s, p[0], p[1]) if p else None


def _entries(doc: dict[str, Any], key: str) -> list[tuple[dict[str, Any], str]]:
    v = doc.get(key)
    if isinstance(v, list):
        return [(item, jp.join([key, i])) for i, item in enumerate(v) if is_obj(item)]
    return [(v, jp.join([key]))] if is_obj(v) else []


def gas_lift_endpoints(raw: dict[str, Any], production: Line | None, service: Line | None) -> dict[str, Endpoint]:
    """Production by ``comprimentoMedidoProducao``; service by
    ``comprimentoMedidoServico`` when ``colunaEanular=false``, otherwise related
    through the thermally coupled (``acoplamentoTermico=1``) stretches."""
    out: dict[str, Endpoint] = {}
    prod_at = locate(production, raw.get("comprimentoMedidoProducao"), "center", True)
    if prod_at:
        out[PRODUCTION] = prod_at
    service_pos: Any = raw.get("comprimentoMedidoServico")
    if raw.get("colunaEanular") is not False:
        service_pos = None

        def coupled(seg: Segment) -> bool:
            return bool(seg.config.get("acoplamentoTermico") == 1)

        cp = next((i for i, seg in enumerate(production.segments) if coupled(seg)), -1) if production else -1
        cg = next((i for i, seg in enumerate(service.segments) if coupled(seg)), -1) if service else -1
        cmp_ = raw.get("comprimentoMedidoProducao")
        if production and service and cp >= 0 and cg >= 0 and finite(cmp_):
            end = cp
            while end + 1 < len(production.segments) and coupled(production.segments[end + 1]):
                end += 1
            pos_p = production.total_length - cmp_ if production.reversed else cmp_
            service_pos = service.segments[cg].s_start + production.segments[end].s_end - pos_p
    serv_at = locate(service, service_pos, "center", True)
    if serv_at:
        out[SERVICE] = serv_at
    return out


def place(doc: Any, production: Line | None, service: Line | None) -> list[Accessory]:
    out: list[Accessory] = []
    if not is_obj(doc):
        return out
    prod = production if production is not None and production.usable else None
    serv = service if service is not None and service.usable else None

    def add(key: str, pointer: str, raw: dict[str, Any], line: str, at: Endpoint | None, anchor: str, **extra: Any) -> None:
        if at is not None:
            out.append(Accessory(key, pointer, line, at.s, at.x, at.y, anchor, raw, **extra))

    for key in PRODUCTION_CENTER:
        for raw, ptr in _entries(doc, key):
            if is_active(raw):
                add(key, ptr, raw, PRODUCTION, locate(prod, raw.get("comprimentoMedido"), "center", True), "center")

    for key in PRODUCTION_BOUNDARY:
        for raw, ptr in _entries(doc, key):
            cm = raw.get("comprimentoMedido")
            if not is_active(raw) or prod is None or not finite(cm) or cm < 0 or cm > prod.total_length:
                continue
            if key != "master1":
                at = locate(prod, cm, "boundary", True)
            elif prod.reversed:
                at = locate(prod, max(0.0, prod.total_length - cm - MASTER1_OFFSET), "boundary", False)
            else:
                at = locate(prod, max(0.0, cm - MASTER1_OFFSET), "boundary", True)
            add(key, ptr, raw, PRODUCTION, at, "boundary")

    for key in SERVICE_BOUNDARY:
        for raw, ptr in _entries(doc, key):
            if is_active(raw):
                add(key, ptr, raw, SERVICE, locate(serv, raw.get("comprimentoMedido"), "boundary", True), "boundary")

    for raw, ptr in _entries(doc, "fonteGasLift"):
        if not is_active(raw):
            continue
        ends = gas_lift_endpoints(raw, prod, serv)
        main = PRODUCTION if PRODUCTION in ends else SERVICE if SERVICE in ends else None
        if main:
            add("fonteGasLift", ptr, raw, main, ends[main], "gaslift", endpoints=ends)

    for raw, ptr in _entries(doc, "pig"):
        if is_active(raw):
            add("pig", ptr, raw, PRODUCTION, locate(prod, raw.get("lancador"), "center", True), "center", role="launcher")
            add("pig", ptr, raw, PRODUCTION, locate(prod, raw.get("recebedor"), "center", True), "center", role="receiver")

    for key in SERVICE_START:
        for raw, ptr in _entries(doc, key):
            if is_active(raw):
                add(key, ptr, raw, SERVICE, locate(serv, 0, "exact", False), "start")

    for key in PRODUCTION_END:
        for raw, ptr in _entries(doc, key):
            if is_active(raw) and prod is not None:
                add(key, ptr, raw, PRODUCTION, locate(prod, prod.total_length, "exact", False), "end")

    if doc.get("sistema") == "INJETOR":
        for key in INJECTOR_START:
            for raw, ptr in _entries(doc, key):
                if is_active(raw):
                    add(key, ptr, raw, PRODUCTION, locate(prod, 0, "exact", False), "start")

    cfg = config(doc)
    for key in CONFIG_START:
        cfg_raw = cfg.get(key)
        if is_obj(cfg_raw) and is_active(cfg_raw):
            add(key, jp.join(["configuracaoInicial", key]), cfg_raw, PRODUCTION, locate(prod, 0, "exact", False), "start")
    return out


def visible_symbols(accessories: list[Accessory], show_production: bool = True, show_service: bool = True) -> list[Accessory]:
    """One symbol per gas-lift object: production preferred, service when production is hidden."""
    show = {PRODUCTION: show_production, SERVICE: show_service}
    out: list[Accessory] = []
    seen_gl: set[str] = set()
    for a in accessories:
        if a.anchor == "gaslift":
            if a.pointer in seen_gl:
                continue
            line = (PRODUCTION if show_production and PRODUCTION in a.endpoints
                    else SERVICE if show_service and SERVICE in a.endpoints else None)
            if line is None:
                continue
            at = a.endpoints[line]
            seen_gl.add(a.pointer)
            out.append(replace(a, line=line, s=at.s, x=at.x, y=at.y))
        elif show[a.line]:
            out.append(a)
    return out


def screen_position(a: Accessory, line_origin: dict[str, tuple[float, float, bool]]) -> tuple[float, float]:
    """Accessory position moved to the screen reference used by ``screen_geometry``."""
    ox, oy, mirror = line_origin[a.line]
    dx = a.x - ox
    return (-dx if mirror and dx != 0 else dx, a.y - oy)
