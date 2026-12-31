"""Model summary for Edição › Resumo."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from . import equipment
from .geometry import PRODUCTION, SERVICE, Line, Segment, build_line
from .model import config, finite, is_injector, is_obj

INJECTOR_FLUIDS = {0: "summary.fluid.user", 1: "summary.fluid.water", 2: "summary.fluid.pvt",
                   3: "summary.fluid.compositional"}

FAR_FROM_WELL = 100.0  # m between a wellhead valve and the end of the well's ducts, past which Resumo warns


@dataclass(frozen=True)
class Stretch:
    """Part of a line: the well and the production line, or the service line and the annulus."""

    key: str  # i18n key of its name
    length: float | None  # m; None: where it starts or ends is not known
    volume: float | None  # m³ the fluid fills; None also when a cross-section has no usable diameter


@dataclass(frozen=True)
class Wellhead:
    """Where a line meets the well: the position its ducts' environment gives, and that of its valve."""

    valve: str  # master1 or master2
    pointer: str | None  # of the valve; None: not on the line
    at: float | None  # measured length of the valve, m
    environment: float | None  # where the ducts in the well end (or start); None: no duct tells
    well_first: bool  # the flow leaves the well

    @property
    def position(self) -> float | None:
        """The environment's; the valve's when no duct tells."""
        return self.at if self.environment is None else self.environment

    @property
    def distance(self) -> float:
        """How far apart the valve and the environment's position are, m."""
        return 0.0 if self.at is None or self.environment is None else abs(self.at - self.environment)

    @property
    def far(self) -> bool:
        return self.distance > FAR_FROM_WELL

    def well(self, length: float) -> tuple[float, float] | None:
        """From where to where the well takes of its line, ``length`` m long; None: nothing tells."""
        s = self.position
        return None if s is None else (0.0, s) if self.well_first else (s, length)


@dataclass
class LineSummary:
    line: str
    enabled: bool
    total_length: float
    cell_count: int
    min_cell: float | None
    max_cell: float | None
    min_pointer: str | None
    max_pointer: str | None
    equipment: list[EquipmentItem] = field(default_factory=list)  # along the line, by position
    total_volume: float | None = None  # m³
    stretches: list[Stretch] = field(default_factory=list)  # in flow order
    wellhead: Wellhead | None = None


@dataclass(frozen=True)
class EquipmentItem:
    name: str  # the input key, with the pig's role (``pig (launcher)``)
    pointer: str
    s: float  # measured length from the start of the line, m


@dataclass
class ModelSummary:
    system: str
    transient: bool
    fluid_key: str  # i18n key
    service_enabled: bool
    lines: list[LineSummary] = field(default_factory=list)


def fluid_key(doc: dict[str, Any]) -> str:
    cfg = config(doc)
    if is_injector(doc):
        cc = doc.get("CondicaoContPocInjec")
        t = cc.get("tipoFluido", 0) if is_obj(cc) else 0
        return INJECTOR_FLUIDS.get(t, "summary.fluid.unknown")
    if cfg.get("modeloFluidoTabelaFlash") is True:
        return "summary.fluid.pvt"
    if cfg.get("modeloFluidoComposicional") is True:
        return "summary.fluid.compositional"
    return "summary.fluid.blackoil"


def _stretch(key: str, parts: list[tuple[Segment, float]]) -> Stretch:
    """The length and volume of ``parts``: ducts and how much of each, m."""
    parts = [(seg, length) for seg, length in parts if length > 0]
    areas = [seg.flow_area for seg, _length in parts]
    volume = None if None in areas else math.fsum(a * length for a, (_s, length) in zip(areas, parts) if a)
    return Stretch(key, math.fsum(length for _s, length in parts), volume)


def _split(line: Line, s: float, before: str, after: str) -> list[Stretch]:
    """``line`` up to the measured length ``s`` and from it on."""
    first = [(seg, min(max(s - seg.s_start, 0.0), seg.length)) for seg in line.segments]
    return [_stretch(before, first), _stretch(after, [(seg, seg.length - length) for seg, length in first])]


def in_well(seg: Segment) -> bool:
    """Whether the duct's environment is the well's: a rock formation, or the annulus around the column
    (``acoplamentoTermico``)."""
    formation = seg.config.get("idFormacao")
    return (finite(formation) and formation >= 0) or seg.config.get("acoplamentoTermico") == 1


def wellhead(line: Line, accessories: list[equipment.Accessory], injector: bool) -> Wellhead:
    """Where ``line`` meets the well: where its ducts with the environment of the well end (or start), checked against
    its valve (``master1``, which the schema defines as the position of the wet Christmas tree, or ``master2`` on the
    service line), which tells only when no duct does."""
    # production flows out of the well (an injector, into it); the service line, down its annulus
    well_first = line.line == PRODUCTION and not injector
    valve = "master1" if line.line == PRODUCTION else "master2"
    at = next((a for a in accessories if a.key == valve), None)
    well = [seg for seg in line.segments if in_well(seg)]
    edge = None if not well else well[-1].s_end if well_first else well[0].s_start
    return Wellhead(valve, at.pointer if at else None, at.s if at else None, edge, well_first)


def wells(doc: dict[str, Any], prod: Line, serv: Line) -> list[tuple[float, float] | None]:
    """From where to where the well takes of each line, in measured length (on the service line, the annulus);
    None: nothing tells (or there is no such line)."""
    accessories, injector = equipment.place(doc, prod, serv), is_injector(doc)
    return [wellhead(line, accessories, injector).well(line.total_length) for line in (prod, serv)]


def _stretches(line: Line, head: Wellhead) -> list[Stretch]:
    """The well and the production line, or the service line and the annulus, on either side of ``head``."""
    names = ["summary.well", "summary.productionLine"] if line.line == PRODUCTION else [
        "summary.annulus", "summary.serviceLine"]
    if not head.well_first:
        names.reverse()
    s = head.position
    return [Stretch(name, None, None) for name in names] if s is None else _split(line, s, names[0], names[1])


def _line_summary(line: Line, accessories: list[equipment.Accessory], injector: bool) -> LineSummary:
    head = wellhead(line, accessories, injector)
    items = sorted((EquipmentItem(a.key + (f" ({a.role})" if a.role else ""), a.pointer, a.s)
                    for a in accessories if a.line == line.line), key=lambda e: (e.s, e.name))
    return LineSummary(line.line, line.enabled, line.total_length, line.cell_count, line.min_cell, line.max_cell,
                       line.min_cell_pointer, line.max_cell_pointer, items,
                       _stretch("", [(seg, seg.length) for seg in line.segments]).volume,
                       _stretches(line, head), head)


def summarize(doc: dict[str, Any], lines: tuple[Line, Line] | None = None) -> ModelSummary:
    cfg = config(doc)
    prod, serv = lines or (build_line(doc, PRODUCTION), build_line(doc, SERVICE))
    accessories = equipment.place(doc, prod if prod.usable else None, serv if serv.usable else None)
    injector = is_injector(doc)
    return ModelSummary(
        system=str(doc.get("sistema", "MULTIFASICO")),
        transient=cfg.get("transiente") is True,
        fluid_key=fluid_key(doc),
        service_enabled=serv.enabled,
        lines=[_line_summary(prod, accessories, injector)]
        + ([_line_summary(serv, accessories, injector)] if serv.enabled else []),
    )


def format_length(value: float | None) -> str:
    """One decimal place for display; internal data is never rounded."""
    return "—" if value is None else f"{value:.1f}"


def format_size(length: float | None, volume: float | None) -> str:
    """A length and the volume in it: ``1980.0 m · 24.58 m³``."""
    if length is None:
        return "—"
    return f"{format_length(length)} m · " + ("—" if volume is None else f"{volume:.2f}") + " m³"
