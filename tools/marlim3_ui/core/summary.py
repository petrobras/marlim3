"""Model summary for Edição › Resumo and the combined problem list."""

from __future__ import annotations

from typing import Any

from dataclasses import dataclass, field

from . import equipment
from .geometry import PRODUCTION, SERVICE, Line, build_line
from .jsondoc import Issue, ParseResult
from .model import config, is_injector, is_obj

INJECTOR_FLUIDS = {0: "summary.fluid.user", 1: "summary.fluid.water", 2: "summary.fluid.pvt",
                   3: "summary.fluid.compositional"}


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


def _line_summary(line: Line, accessories: list[equipment.Accessory]) -> LineSummary:
    items = sorted((EquipmentItem(a.key + (f" ({a.role})" if a.role else ""), a.pointer, a.s)
                    for a in accessories if a.line == line.line), key=lambda e: (e.s, e.name))
    return LineSummary(line.line, line.enabled, line.total_length, line.cell_count, line.min_cell, line.max_cell,
                       line.min_cell_pointer, line.max_cell_pointer, items)


def summarize(doc: dict[str, Any], lines: tuple[Line, Line] | None = None) -> ModelSummary:
    cfg = config(doc)
    prod, serv = lines or (build_line(doc, PRODUCTION), build_line(doc, SERVICE))
    accessories = equipment.place(doc, prod if prod.usable else None, serv if serv.usable else None)
    return ModelSummary(
        system=str(doc.get("sistema", "MULTIFASICO")),
        transient=cfg.get("transiente") is True,
        fluid_key=fluid_key(doc),
        service_enabled=serv.enabled,
        lines=[_line_summary(prod, accessories)] + ([_line_summary(serv, accessories)] if serv.enabled else []),
    )


def format_length(value: float | None) -> str:
    """One decimal place for display; internal data is never rounded."""
    return "—" if value is None else f"{value:.1f}"


def problems(parsed: ParseResult, schema_issues: list[Issue], geometry_issues: list[Issue]) -> list[Issue]:
    """Syntax, schema and geometry problems in one list (syntax first)."""
    out = list(parsed.issues)
    if parsed.visual_ok:
        out += schema_issues + geometry_issues
    return out
