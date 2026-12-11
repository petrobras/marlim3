"""Timeline of a model: what changes over simulated time, and how far a run has got.

Every active object with a ``tempo`` schedule (a list of instants with value lists of the same
length: ``master1.abertura``, ``bcs[0].frequencia``, ``separador.pressao`` …) becomes a *track*.
A *change* is a row of the schedule whose values differ from the row before: the engine goes
from the old values at the previous instant to the new ones at this instant, so a change has a
start (the previous row's time) and an end (its own). A pig has a single launch instant.

The time-step table (``tempo.tempos`` / ``dtmax``) is a track too. Schedules that never change,
output requests (profiles and trends) and the ``*_reserva`` keys, which the engine ignores, are
left out.

``last_time`` reads the simulated time from the engine's standard output (in memory while the
run goes, then in the run's ``stdout.log``): the transient loop prints ``<step>  <time> <dt> …``
after each step (with screen output, ``tela``) or ``<pct> % da simulacao alcancado`` every 5 %;
the 2D and porous solvers print ``Tempo= <time>``.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import jsonpointer as jp
from .equipment import ICONS
from .model import as_dict, finite, is_active, is_obj

TIME_KEY = "tempo"
ROOT_TIMES = "tempos"
FINAL_TIME = "tempoFinal"
PIG = "pig"
# Requests for output at given instants: nothing in the model changes there.
OUTPUT_KEYS = frozenset({"perfilProducao", "perfilServico", "tendP", "tendS", "perfisTransP", "perfisTransS",
                         "tendTransP", "tendTransS"})
NESTED = (("configuracaoInicial", "condicaoPressao"), ("configuracaoInicial", "condicaoVazPres"))


@dataclass(frozen=True)
class Change:
    index: int  # row of the schedule that holds the new values
    start: float  # the engine leaves the old values here (the previous row's time)
    end: float  # and reaches the new ones here
    fields: tuple[tuple[str, Any, Any], ...] = ()  # (column, before, after)

    @property
    def ramp(self) -> bool:
        return self.end > self.start


@dataclass(frozen=True)
class Track:
    key: str  # the model key ("master1", "bcs", "tempo", …)
    pointer: str  # the object in the model
    label: str  # "master1", "bcs[0]"
    times: tuple[float, ...]
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    changes: tuple[Change, ...] = ()
    event: bool = False  # a single instant (pig launch), no schedule
    details: tuple[tuple[str, Any], ...] = ()  # fixed properties shown with an event

    @property
    def icon(self) -> str | None:
        """File name of the equipment symbol, as drawn on the XY."""
        return ICONS.get(self.key)


@dataclass(frozen=True)
class Timeline:
    final_time: float | None
    tracks: tuple[Track, ...] = ()
    issues: tuple[str, ...] = field(default=())

    @property
    def change_count(self) -> int:
        return sum(len(t.changes) for t in self.tracks)

    @property
    def span(self) -> float:
        """Time the axis must cover: the final time, or the last instant of any schedule."""
        last = max((t for track in self.tracks for t in track.times), default=0.0)
        end = self.final_time if self.final_time is not None else 0.0
        return max(end, last, 0.0)


def _same(a: Any, b: Any) -> bool:
    if finite(a) and finite(b):
        return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=0.0)
    return bool(a == b)


def _schedule(key: str, pointer: str, label: str, raw: dict[str, Any], time_key: str = TIME_KEY,
              issues: list[str] | None = None) -> Track | None:
    times = raw.get(time_key)
    if key == PIG and finite(times):
        details = tuple((k, raw[k]) for k in ("lancador", "recebedor") if k in raw)
        t = float(times)
        return Track(key, pointer, label, (t,), changes=(Change(0, t, t),), event=True, details=details)
    if not isinstance(times, list) or not times:
        return None
    if not all(finite(t) for t in times):
        if issues is not None:
            issues.append(f"{label}: {time_key}")
        return None
    n = len(times)
    columns = tuple(k for k, v in raw.items() if k != time_key and isinstance(v, list) and len(v) == n)
    if not columns:
        return None
    rows = tuple(tuple(raw[c][i] for c in columns) for i in range(n))
    changes = []
    for i in range(1, n):
        diff = tuple((c, rows[i - 1][j], rows[i][j]) for j, c in enumerate(columns)
                     if not _same(rows[i - 1][j], rows[i][j]))
        if diff:
            changes.append(Change(i, float(times[i - 1]), float(times[i]), diff))
    return Track(key, pointer, label, tuple(float(t) for t in times), columns, rows, tuple(changes))


def build(doc: Any) -> Timeline:
    """The tracks of a model with Portuguese keys (an empty timeline for anything else)."""
    if not is_obj(doc):
        return Timeline(None)
    issues: list[str] = []
    tracks: list[Track] = []
    root = as_dict(doc.get(TIME_KEY))
    final = root.get(FINAL_TIME)
    root_track = _schedule(TIME_KEY, jp.join([TIME_KEY]), TIME_KEY, root, ROOT_TIMES, issues) if root else None
    if root_track is not None and root_track.changes:
        tracks.append(root_track)
    for parent, child in NESTED:
        raw = as_dict(doc.get(parent)).get(child)
        if is_obj(raw) and is_active(raw):
            track = _schedule(child, jp.join([parent, child]), child, raw, issues=issues)
            if track is not None and track.changes:
                tracks.append(track)
    for key, value in doc.items():
        if key == TIME_KEY or key in OUTPUT_KEYS or key.endswith("_reserva"):
            continue
        if isinstance(value, list):
            items = [(raw, jp.join([key, i]), f"{key}[{i}]") for i, raw in enumerate(value) if is_obj(raw)]
        elif is_obj(value):
            items = [(value, jp.join([key]), key)]
        else:
            continue
        for raw, pointer, label in items:
            if is_active(raw):
                track = _schedule(key, pointer, label, raw, issues=issues)
                if track is not None and track.changes:
                    tracks.append(track)
    return Timeline(float(final) if finite(final) else None, tuple(tracks), tuple(issues))


def changes_near(track: Track, start: float, end: float) -> list[Change]:
    """The changes of ``track`` that overlap the time window [start, end]."""
    return [c for c in track.changes if c.end >= start and c.start <= end]


# ---------------------------------------------------------------- run progress

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
# What the engine prints as it advances (one alternative per form; the last line that matches wins):
#   step    the transient loop with screen output (``tela``): "<step>  <time> <dt> [variables]"
#   percent the transient loop without it, every 5 %: "<pct> % da simulacao alcancado"
#   tempo   the 2D and porous solvers: "Tempo= <time>"
_PROGRESS_LINE = re.compile(
    rf"^(?:(?P<step>\d+)  (?P<stime>{_NUMBER}) {_NUMBER}"
    rf"|[ \t]*(?P<pct>{_NUMBER}) % da simula[cç][aã]o alcan[cç]ado"
    rf"|[ \t]*tempo[ \t]*=[ \t]*(?P<ttime>{_NUMBER}))",
    re.IGNORECASE | re.MULTILINE)
SCAN_BYTES = 64 * 1024


def last_time(text: str, final: float | None = None) -> float | None:
    """The last simulated time the engine printed, or ``None``.

    A percentage needs ``final`` (``tempoFinal``) to become a time. Only complete lines count:
    a number cut by the end of a chunk would read short."""
    end = text.rfind("\n")
    if end < 0:
        return None
    found: float | None = None
    for m in _PROGRESS_LINE.finditer(text, max(0, end - SCAN_BYTES), end):
        try:
            if m.group("pct") is not None:
                if final is None:
                    continue
                value = float(m.group("pct")) / 100.0 * final
            else:
                value = float(m.group("stime") if m.group("step") is not None else m.group("ttime"))
        except ValueError:
            continue
        if math.isfinite(value):
            found = value
    return found


def last_time_in_file(path: Path, final: float | None = None) -> float | None:
    """``last_time`` over the end of a log file (the engine's ``stdout.log``); ``None`` when unreadable."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - SCAN_BYTES))
            data = f.read()
    except OSError:
        return None
    return last_time(data.decode("utf-8", "replace"), final)


def fraction(time: float | None, final: float | None) -> float | None:
    """How far ``time`` is through a run that ends at ``final``, in [0, 1]."""
    if time is None or final is None or final <= 0:
        return None
    return min(1.0, max(0.0, time / final))


def format_clock(seconds: float) -> str:
    """``7065`` → ``1:57:45``; under an hour ``mm:ss``; negative or not finite → ``""``."""
    if not math.isfinite(seconds) or seconds < 0:
        return ""
    whole = int(round(seconds))
    h, rest = divmod(whole, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
