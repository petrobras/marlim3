"""Results area services: case folders, trend positions, profile instants, cache.

A *case* is a real folder that directly contains recognized DAT files.
Adding folders keeps previous sets; refreshing a folder replaces its
indexing without duplicating files.
"""

from __future__ import annotations

from typing import Any

import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from . import dat
from .results import find_dat_files

PROFILE_CACHE_SIZE = 8
PROFILE_INDEX_WORKERS = 4


def _parametric(ident: dat.Identity) -> bool:
    """``PERFISP-seqAP-N-T.dat`` and ``TENDP-AP-…``: one file per case of a parametric run (its own tabs)."""
    return ident.kind in ("trend", "profile") and ident.suffix.lower().startswith(("seqap", "ap-"))


def _key(p: Path) -> str:
    s = os.path.normcase(os.path.realpath(p))
    return s


@dataclass
class CaseFolder:
    path: Path
    files: list[Path] = field(default_factory=list)
    checked: bool = True
    source: Path | None = None  # imported root that led to this case
    picked: bool = False  # made of files chosen one by one: refresh keeps to those files
    key: str = field(default="", compare=False)  # ``_key(path)``, worked out once (a realpath is slow on Windows)

    def __post_init__(self) -> None:
        self.key = self.key or _key(self.path)

    def of(self, kind: str, line: str | None = None) -> list[Path]:
        out = []
        for f in self.files:
            ident = dat.classify(f.name)
            if ident and ident.kind == kind and (line is None or ident.line == line) and not _parametric(ident):
                out.append(f)
        return out


class ResultSet:
    """Ordered, de-duplicated set of case folders."""

    def __init__(self) -> None:
        self.cases: list[CaseFolder] = []
        self.errors: list[str] = []
        self.removed: set[str] = set()  # cases the user removed: Atualizar never brings them back

    def _find(self, path: Path) -> CaseFolder | None:
        k = _key(path)
        return next((c for c in self.cases if c.key == k), None)

    def add_folder(self, root: Path, refreshing: bool = False) -> list[CaseFolder]:
        """Discover cases under ``root`` (recursively); already known cases are re-indexed in place.

        ``refreshing`` (Atualizar): cases the user removed stay out; importing the folder again takes them.
        """
        root = Path(root)
        if not root.is_dir():
            self.errors.append(str(root))
            return []
        files, errors = find_dat_files(root)
        self.errors.extend(errors)
        by_dir: dict[str, list[Path]] = {}
        dirs: dict[str, Path] = {}
        dir_keys: dict[Path, str] = {}  # one realpath per folder, never one per file pair (slow on Windows)
        seen: set[tuple[str, str]] = set()
        for f in files:
            k = dir_keys.get(f.parent)
            if k is None:
                k = dir_keys[f.parent] = _key(f.parent)
            name = (k, os.path.normcase(f.name))
            if name in seen:
                continue
            seen.add(name)
            dirs.setdefault(k, f.parent)
            by_dir.setdefault(k, []).append(f)
        touched = []
        known = {c.key: c for c in self.cases}
        for k in sorted(by_dir, key=lambda k: dat.natural_key(str(dirs[k]))):
            if k in self.removed:
                if refreshing:
                    continue
                self.removed.discard(k)
            found = sorted(by_dir[k], key=lambda p: dat.natural_key(p.name))
            case = known.get(k)
            if case:
                case.files = found
                case.picked = False  # the whole folder was imported now
            else:
                case = CaseFolder(dirs[k], found, True, root, key=k)
                self.cases.append(case)
                known[k] = case
            touched.append(case)
        return touched

    def add_files(self, files: list[Path]) -> list[CaseFolder]:
        touched = []
        for f in files:
            f = Path(f)
            if not f.is_file() or not dat.classify(f.name):
                self.errors.append(str(f))
                continue
            case = self._find(f.parent)
            self.removed.discard(_key(f.parent))
            if case is None:
                case = CaseFolder(f.parent, [], True, f.parent, picked=True)
                self.cases.append(case)
            if all(os.path.normcase(x.name) != os.path.normcase(f.name) for x in case.files):  # same folder
                case.files.append(f)
                case.files.sort(key=lambda p: dat.natural_key(p.name))
            if case not in touched:
                touched.append(case)
        return touched

    def refresh(self) -> None:
        roots: list[Path] = []
        for c in self.cases:
            if c.picked:
                continue  # individual files never pull in the rest of their folder
            r = c.source or c.path
            if all(_key(r) != _key(x) for x in roots):
                roots.append(r)
        self.errors.clear()
        for case in list(self.cases):
            if not case.path.is_dir():
                self.cases.remove(case)
                continue
            if case.picked:
                case.files = [f for f in case.files if f.is_file()]
                continue
            case.files = [f for f in sorted(case.path.iterdir(), key=lambda p: dat.natural_key(p.name))
                          if f.is_file() and dat.classify(f.name)]
        for r in roots:
            if r.is_dir():
                self.add_folder(r, refreshing=True)

    def remove(self, case: CaseFolder) -> None:
        self.cases = [c for c in self.cases if c is not case]
        self.removed.add(case.key)

    def selected(self) -> list[CaseFolder]:
        return [c for c in self.cases if c.checked]


def case_names(cases: list[CaseFolder]) -> dict[str, str]:
    """Short distinguishing name per case folder (folder name, parent added on clashes)."""
    names = {}
    for c in cases:
        names[c.key] = c.path.name
    counts: dict[str, int] = {}
    for n in names.values():
        counts[n] = counts.get(n, 0) + 1
    for c in cases:
        if counts[c.path.name] > 1:
            names[c.key] = f"{c.path.parent.name}/{c.path.name}"
    return names


def case_key(case: CaseFolder) -> str:
    return case.key


# ---------------------------------------------------------------- trends


@dataclass
class TrendPosition:
    file: Path
    label: str
    length: float | None
    case: CaseFolder

    @property
    def name_key(self) -> str:
        return dat.fold(self.file.name)


LENGTH_TOLERANCE = 0.5  # m: the same point after a mesh change may move by a fraction of a cell


def trend_positions(case: CaseFolder, line: str) -> list[TrendPosition]:
    out = []
    for f in case.of("trend", line):
        if dat.is_split_data(f):
            continue  # read together with its header file (``dat.read_trend``)
        head = dat.read_header(f)
        out.append(TrendPosition(f, head.metadata.label or f.stem, head.metadata.length, case))
    return out


def _same_position(positions: list[TrendPosition], chosen: TrendPosition) -> TrendPosition | None:
    hit = next((p for p in positions if p.name_key == chosen.name_key), None)
    if hit is not None:  # TENDP-<n>: the engine names the file after the point, whatever the mesh
        return hit
    label = dat.fold(chosen.label)
    hit = next((p for p in positions if dat.fold(p.label) == label), None)
    if hit is not None or chosen.length is None:
        return hit
    near = [p for p in positions if p.length is not None and abs(p.length - chosen.length) <= LENGTH_TOLERANCE]
    return min(near, key=lambda p: abs(p.length - chosen.length)) if near else None  # type: ignore[operator]


def match_positions(per_case: list[list[TrendPosition]], chosen: TrendPosition) -> list[TrendPosition]:
    """The same position in each case: by file name, then label, then length (within half a metre).

    Never arbitrary pairing: a case with no match is left out (``unmatched`` names it)."""
    out = []
    for positions in per_case:
        hit = _same_position(positions, chosen)
        if hit is not None:
            out.append(hit)
    return out


def unmatched(per_case: list[list[TrendPosition]], chosen: TrendPosition) -> list[CaseFolder]:
    """The cases with trend files where no position matches ``chosen``."""
    return [ps[0].case for ps in per_case if ps and _same_position(ps, chosen) is None]


def file_stamp(path: Path) -> tuple[int, int]:
    """Modification time and size: a key that changes when the file does (-1, -1 when unreadable)."""
    try:
        st = os.stat(path)
    except OSError:
        return (-1, -1)
    return (st.st_mtime_ns, st.st_size)


# ---------------------------------------------------------------- profiles


@dataclass
class ProfileEntry:
    index: dat.ProfileIndex
    case: CaseFolder
    mtime_ns: int


def nearest_instant(times: list[float], wanted: float) -> float | None:
    """Closest real instant (no interpolation); ties go to the earlier time."""
    if not times:
        return None
    return min(times, key=lambda t: (abs(t - wanted), t))


class ProfileCache:
    """LRU of loaded profile instants (at most eight); ``clear`` on refresh."""

    def __init__(self, size: int = PROFILE_CACHE_SIZE):
        self.size = size
        self._data: OrderedDict[tuple[Any, ...], dat.Dataset] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, path: Path, time: float) -> dat.Dataset:
        key = (_key(path), file_stamp(path), time)
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        ds = dat.load_instant(path, time)
        with self._lock:
            self._data[key] = ds
            self._data.move_to_end(key)
            while len(self._data) > self.size:
                self._data.popitem(last=False)
        return ds

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


def profile_ranges(path: Path) -> dict[str, tuple[float, float]]:
    """Minimum and maximum of each column of a PERFIS file over all its instants (the whole run)."""
    ds = dat.read(path)
    out: dict[str, tuple[float, float]] = {}
    for j, col in enumerate(ds.columns):
        values = [r[j] for r in ds.rows if j < len(r) and math.isfinite(r[j])]
        if values:
            out[col.name] = (min(values), max(values))
    return out


class ProfileRanges:
    """``profile_ranges`` per file, read once (again when the file changes)."""

    def __init__(self) -> None:
        self._data: dict[tuple[Any, ...], dict[str, tuple[float, float]]] = {}
        self._lock = threading.Lock()

    def get(self, path: Path) -> dict[str, tuple[float, float]]:
        stamp = file_stamp(path)
        if stamp[0] < 0:
            return {}
        key = (_key(path), stamp)
        with self._lock:
            if key in self._data:
                return self._data[key]
        ranges = profile_ranges(path)
        with self._lock:
            self._data = {k: v for k, v in self._data.items() if k[0] != key[0]}  # older versions of the file
            self._data[key] = ranges
        return ranges


def index_profiles(files: list[Path]) -> dict[str, dat.ProfileIndex]:
    """Index headers and instants with at most four parallel reads."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=PROFILE_INDEX_WORKERS) as pool:
        results = list(pool.map(dat.index_profile_file, files))
    return {_key(f): r for f, r in zip(files, results)}
