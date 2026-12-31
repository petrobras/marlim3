"""Flow patterns: what the engine's phase pattern indicator (output variable ``arra``) means.

The engine writes a number at each cell boundary, and what the number stands for depends on what chose the
pattern there (``SisProd.cpp``):

* the **drift model** (``configuracaoInicial.tipoModeloDrift``, the only one of a transient run) and the
  correlations **Gomez** and **TUFFP** (``correlacaoMR2`` 16 and 51): −2 annular, −1 stratified, 0 single phase,
  1 bubble, 2 slug. The drift model tells stratified flow by Taitel & Dukler's test and the rest by Barnea's
  map, simplified or complete (``mapaArranjo``);
* the other **black-box correlations** (0 to 15): 1 liquid, 2 gas, and from 3 on the correlation's own patterns
  (``BLACK_BOX``). Engine 3.10.3 never gets there: it compares the pattern with characters where the correlation
  returns numbers, so every cell keeps the 1 it starts with. ``recorded`` tells such a column from a real one.

Each production duct has its own correlation, so one line can mix criteria. The number at a boundary comes from
the duct before it: ``LineCriteria.at``.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from . import dat, geometry
from .i18n import tr
from .model import config, safe_int
from .steady import SS_MODEL, SS_MODELS, TUFFP_MODEL, drift_enabled

COLUMN_NAMES = ("indicador de arranjo", "phase pattern indicator")  # as the engine writes it, without accents
GOMEZ_MODEL = 16
MAP = "mapaArranjo"  # configuracaoInicial: 0 Barnea simplified, 1 complete

# Patterns: their names are the i18n keys ``pattern.<key>``.
LIQUID, GAS, SINGLE = "liquid", "gas", "single"
BUBBLE, SLUG, STRATIFIED, ANNULAR, MIST = "bubble", "slug", "stratified", "annular", "mist"
ANNULAR_CHURN, SLUG_CHURN, TRANSITION = "annularChurn", "slugChurn", "transition"
DISTRIBUTED, INTERMITTENT, SEGREGATED = "distributed", "intermittent", "segregated"
TWO_PHASE, NOT_RECORDED, UNKNOWN = "twoPhase", "notRecorded", "unknown"

#: pattern → the drawing that stands for it (legend pictograms and the 3D view)
DRAWN: dict[str, str] = {
    LIQUID: LIQUID, GAS: GAS, SINGLE: SINGLE,
    BUBBLE: BUBBLE, DISTRIBUTED: BUBBLE,
    SLUG: SLUG, INTERMITTENT: SLUG, SLUG_CHURN: SLUG,
    STRATIFIED: STRATIFIED, SEGREGATED: STRATIFIED,
    ANNULAR: ANNULAR, ANNULAR_CHURN: ANNULAR, MIST: MIST,
    TRANSITION: TRANSITION,
    TWO_PHASE: UNKNOWN, NOT_RECORDED: UNKNOWN, UNKNOWN: UNKNOWN,
}

Codes = tuple[tuple[int, str], ...]

DRIFT_CODES: Codes = ((-2, ANNULAR_CHURN), (-1, STRATIFIED), (0, SINGLE), (1, BUBBLE), (2, SLUG))
MECHANISTIC_CODES: Codes = ((-2, ANNULAR), *DRIFT_CODES[1:])  # Gomez and TUFFP: no churn of their own

_TWO_PHASE: Codes = ((3, TWO_PHASE),)
_CLASSIC: Codes = ((3, BUBBLE), (4, SLUG), (5, TRANSITION), (6, MIST))
_SEGREGATED: Codes = ((3, DISTRIBUTED), (4, INTERMITTENT), (5, TRANSITION), (6, SEGREGATED))
#: correlation (``correlacaoMR2``) → its two-phase patterns. The engine writes 5 for the correlation's pattern 6
#: and 6 for its pattern 5 (``GradientCorrelations.cpp`` numbers them the other way round).
BLACK_BOX: dict[int, Codes] = {
    0: _TWO_PHASE, 1: _TWO_PHASE, 2: _TWO_PHASE, 9: _TWO_PHASE, 10: _TWO_PHASE, 11: _TWO_PHASE, 13: _TWO_PHASE,
    3: ((3, BUBBLE), (4, SLUG_CHURN)),
    4: _CLASSIC, 5: _CLASSIC, 8: _CLASSIC,
    6: _SEGREGATED, 12: _SEGREGATED, 14: _SEGREGATED, 15: _SEGREGATED,
    7: ((3, BUBBLE), (4, SLUG), (5, STRATIFIED), (6, MIST)),
}
SILENT = 1  # what every cell of a black-box correlation holds when the engine does not record its pattern
ALL_LIQUID, ALL_GAS = 0.999, 0.001  # holdups beyond which a cell is taken as single phase


@dataclass(frozen=True)
class Criterion:
    """What chose the pattern, and what its numbers mean."""

    key: str  # "barnea", "barneaComplete", "correlation" or "unknown": i18n ``pattern.criterion.<key>``
    codes: Codes
    model: int | None = None  # ``correlacaoMR2`` of a black-box correlation

    @property
    def title(self) -> str:
        """Its name: a correlation's own name is the same in every language."""
        name = dict(SS_MODELS).get(self.model) if self.model is not None else None
        return name or tr(f"pattern.criterion.{self.key}")

    @property
    def tip(self) -> str:
        return tr(f"pattern.criterion.{self.key}.tip")

    @property
    def may_be_silent(self) -> bool:
        """The engine may leave the initial number in every cell (correlations 0 to 15)."""
        return self.model in BLACK_BOX

    def pattern(self, number: float | None) -> str:
        if number is None or not math.isfinite(number):
            return UNKNOWN
        return dict(self.codes).get(round(number), UNKNOWN)


BARNEA = Criterion("barnea", DRIFT_CODES)
BARNEA_COMPLETE = Criterion("barneaComplete", DRIFT_CODES)
UNIDENTIFIED = Criterion("unknown", DRIFT_CODES)  # no model found: the numbering the schema documents


def correlation(model: int) -> Criterion:
    """The criterion of ducts with the black-box correlation ``model``."""
    if model in (GOMEZ_MODEL, TUFFP_MODEL):
        return Criterion("correlation", MECHANISTIC_CODES, model)
    if model not in BLACK_BOX:
        return UNIDENTIFIED
    return Criterion("correlation", ((1, LIQUID), (2, GAS), *BLACK_BOX[model]), model)


@dataclass(frozen=True)
class Stretch:
    """A part of the line (m from its start, in flow order) under one criterion."""

    start: float
    end: float
    criterion: Criterion


@dataclass(frozen=True)
class LineCriteria:
    """The criteria along a production line, in flow order (by default one, not identified)."""

    stretches: tuple[Stretch, ...] = (Stretch(0.0, math.inf, UNIDENTIFIED),)

    def at(self, s: float) -> Criterion:
        """The criterion of the number written at the cell boundary ``s``: that of the duct before it."""
        tolerance = 1e-6 * max(1.0, abs(s))  # files keep fewer digits than the geometry
        i = bisect.bisect_left([x.end for x in self.stretches], s - tolerance)
        return self.stretches[min(i, len(self.stretches) - 1)].criterion

    @property
    def criteria(self) -> tuple[Criterion, ...]:
        """Each criterion once, in the order the flow meets them."""
        return tuple(dict.fromkeys(x.criterion for x in self.stretches))

    def ranges(self, criterion: Criterion) -> list[tuple[float, float]]:
        """The lengths under ``criterion``; none when the whole line is."""
        if len(self.stretches) == 1:
            return []
        return [(x.start, x.end) for x in self.stretches if x.criterion == criterion]

    def to_record(self) -> list[list[Any]]:
        """As JSON, for the manifest of the run that used them: the model can change after it."""
        return [[x.start, None if math.isinf(x.end) else x.end, x.criterion.key, x.criterion.model]
                for x in self.stretches]


def from_record(data: Any) -> LineCriteria | None:
    """``LineCriteria.to_record`` read back; ``None`` when ``data`` is not one."""
    known = {c.key: c for c in (BARNEA, BARNEA_COMPLETE, UNIDENTIFIED)}
    out = []
    try:
        for start, end, key, model in data:
            criterion = known[key] if model is None else correlation(int(model))
            out.append(Stretch(float(start), math.inf if end is None else float(end), criterion))
    except (TypeError, ValueError, KeyError):
        return None
    return LineCriteria(tuple(out)) if out else None


def is_pattern_column(name: str) -> bool:
    """``name`` is a result column with flow pattern numbers."""
    return dat.fold(name).startswith(COLUMN_NAMES)


def line_criteria(doc: Any) -> LineCriteria:
    """What gives the pattern numbers along the production line of the model ``doc`` (Portuguese keys).

    Anything that is not a model with production ducts (none found for the results, a network) gives a line
    with no criterion identified."""
    line = geometry.build_line(doc, geometry.PRODUCTION) if isinstance(doc, dict) else None
    if line is None or not line.segments:
        return LineCriteria()
    if drift_enabled(doc):
        found = BARNEA_COMPLETE if config(doc).get(MAP) == 1 else BARNEA  # as the engine compares it
        return LineCriteria((Stretch(0.0, math.inf, found),))
    out: list[Stretch] = []
    for seg in line.segments:
        model = seg.config.get(SS_MODEL, 0)  # the engine reads a missing key as 0
        found = correlation(model) if safe_int(model) else UNIDENTIFIED
        if out and out[-1].criterion == found:
            out[-1] = Stretch(out[-1].start, seg.s_end, found)
        else:
            out.append(Stretch(seg.s_start, seg.s_end, found))
    return LineCriteria(tuple(out))


def recorded(criterion: Criterion, numbers: Sequence[float], holdups: Sequence[float] | None = None) -> bool:
    """Whether ``numbers`` (of the cells under ``criterion``) are patterns, and not the initial number a
    black-box correlation leaves in every cell. ``holdups``, when known, tell a line that only has liquid."""
    if not criterion.may_be_silent or any(math.isfinite(n) and n != SILENT for n in numbers):
        return True
    return holdups is not None and len(holdups) > 0 and all(h >= ALL_LIQUID for h in holdups)


def decode(line: LineCriteria, lengths: Sequence[float], numbers: Sequence[float],
           holdups: Sequence[float] | None = None) -> list[str]:
    """The pattern of each cell of a profile: its boundary ``lengths``, the ``numbers`` written there and the
    liquid holdups (when the profile has them, a cell with one phase only is known without its number)."""
    under = [line.at(s) for s in lengths]
    silent = set()
    for criterion in dict.fromkeys(under):
        cells = [i for i, c in enumerate(under) if c == criterion]
        if not recorded(criterion, [numbers[i] for i in cells], None if holdups is None else [holdups[i] for i in cells]):
            silent.add(criterion)
    out = []
    for i, criterion in enumerate(under):
        if criterion not in silent:
            out.append(criterion.pattern(numbers[i]))
        elif holdups is not None and holdups[i] >= ALL_LIQUID:
            out.append(LIQUID)
        elif holdups is not None and holdups[i] <= ALL_GAS:
            out.append(GAS)
        else:
            out.append(NOT_RECORDED)
    return out


def name(pattern: str) -> str:
    return tr(f"pattern.{pattern}")


# ---- the legend of the charts

@dataclass(frozen=True)
class Shown:
    """A series of pattern numbers on a chart: whose it is, what gave them, and the cells it draws."""

    case: str
    line: LineCriteria
    lengths: Sequence[float]
    numbers: Sequence[float]
    holdups: Sequence[float] | None = None
    changed: bool = False  # the model was changed after the run: the criteria may not be the run's


@dataclass(frozen=True)
class Source:
    """A criterion behind the numbers drawn, and where it holds when that is not everywhere."""

    criterion: Criterion
    cases: tuple[str, ...] = ()  # the cases under it, when others are not
    ranges: tuple[tuple[float, float], ...] = ()  # the lengths (m) under it, when its cases mix criteria
    changed: bool = False


@dataclass(frozen=True)
class Block:
    """What the numbers mean under ``sources``, the criteria that number the patterns alike."""

    sources: tuple[Source, ...]
    codes: Codes


def legend(series: Sequence[Shown]) -> tuple[Block, ...]:
    """The criteria behind ``series``, in the order they are met, with what each number means under them."""
    met: dict[tuple[Criterion, bool], list[Shown]] = {}
    for shown in series:
        under = [shown.line.at(s) for s in shown.lengths]
        for criterion in dict.fromkeys(under):
            cells = [i for i, c in enumerate(under) if c == criterion]
            holdups = None if shown.holdups is None else [shown.holdups[i] for i in cells]
            real = recorded(criterion, [shown.numbers[i] for i in cells], holdups)
            found = met.setdefault((criterion, real), [])
            if not any(x.case == shown.case for x in found):
                found.append(shown)
    everyone = {x.case for x in series}
    blocks: dict[Codes, list[Source]] = {}
    for (criterion, real), found in met.items():
        cases = tuple(x.case for x in found)
        ranges = {tuple(x.line.ranges(criterion)) for x in found}
        source = Source(criterion, cases if set(cases) != everyone else (),
                        ranges.pop() if len(ranges) == 1 else (), any(x.changed for x in found))
        blocks.setdefault(criterion.codes if real else ((SILENT, NOT_RECORDED),), []).append(source)
    return tuple(Block(tuple(sources), codes) for codes, sources in blocks.items())
