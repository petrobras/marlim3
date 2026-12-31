"""The rocks of the 3D view (no Qt): which one stands for a formation of the model, and in what order they lie.

A model gives a formation (``configuracaoInicial.Formacao.Propriedades``) by its thermal properties, not by its
rock. ``classify`` takes the rock whose typical conductivity and density are the nearest to the formation's, among
those of the sedimentary basins off the Brazilian coast. The rock only chooses how the ground is drawn.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .model import as_dict, as_list, config, finite, is_active, is_obj

SANDSTONE, CARBONATE, SALT, SHALE = "sandstone", "carbonate", "salt", "shale"
ROCKS = (SANDSTONE, CARBONATE, SALT, SHALE)
DEFAULT = SANDSTONE  # of a model that says nothing of its formation
#: typical thermal conductivity, W/(m·K), and density, kg/m³, of each rock as it is in the ground, with its fluids
TYPICAL = {SANDSTONE: (2.6, 2200.0), CARBONATE: (2.8, 2620.0), SALT: (4.8, 2160.0), SHALE: (1.6, 2250.0)}
#: how much a rock usually differs from its typical one: a ratio of conductivities (natural logarithm) and kg/m³.
#: Each difference counts by how many of these it is
SPREAD = (0.25, 200.0)


@dataclass(frozen=True)
class Formation:
    conductivity: float | None  # W/(m·K)
    density: float | None  # kg/m³
    rock: str  # one of ``ROCKS``


@dataclass(frozen=True)
class Bed:
    """A formation the well crosses, down from the elevation ``top`` (m)."""

    top: float
    formation: Formation

    @property
    def rock(self) -> str:
        return self.formation.rock


def classify(conductivity: float | None, density: float | None) -> str:
    """The rock most like a formation with these properties; the one not known (or not positive) does not count."""
    k = conductivity if conductivity is not None and conductivity > 0 else None
    rho = density if density is not None and density > 0 else None
    if k is None and rho is None:
        return DEFAULT

    def away(rock: str) -> float:
        typical = TYPICAL[rock]
        return ((math.log(k / typical[0]) / SPREAD[0]) ** 2 if k is not None else 0.0) + (
            ((rho - typical[1]) / SPREAD[1]) ** 2 if rho is not None else 0.0)

    return min(ROCKS, key=away)


def formations(doc: dict[str, Any]) -> dict[Any, Formation]:
    """The formations of the model ``doc`` (Portuguese keys) by their ``id``."""
    out: dict[Any, Formation] = {}
    for raw in as_list(as_dict(config(doc).get("Formacao")).get("Propriedades")):
        if not is_obj(raw) or not is_active(raw) or not finite(raw.get("id")) or raw["id"] in out:
            continue
        k, rho = (float(v) if finite(v) and v > 0 else None
                  for v in (raw.get("condutividade"), raw.get("massaEspecifica")))
        out[raw["id"]] = Formation(k, rho, classify(k, rho))
    return out


def beds(stretches: Iterable[tuple[float, float, Formation]]) -> tuple[Bed, ...]:
    """The layers, from the top, of a well whose stretches from one elevation down to another are each in a
    formation. A gap between two of them is shared; neighbours of the same formation are one layer."""
    out: list[tuple[float, float, Formation]] = []  # top, bottom
    for high, low, formation in sorted(stretches, key=lambda s: (-(s[0] + s[1]), -s[0])):
        if out and out[-1][2] == formation:
            top, bottom, _same = out[-1]
            out[-1] = top, min(bottom, low), formation
        else:
            out.append(((out[-1][1] + high) / 2 if out else high, low, formation))
    return tuple(Bed(top, formation) for top, _bottom, formation in out)
