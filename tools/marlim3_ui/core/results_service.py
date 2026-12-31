"""Results area services: case folders, trend positions, profile instants, cache.

A *case* is a real folder that directly contains recognized DAT files, or, of a network's folder, the files of
one of its branches.
Adding folders keeps previous sets; refreshing a folder replaces its
indexing without duplicating files.
"""

from __future__ import annotations

from typing import Any

import bisect
import os
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import dat
from .calculated import Calculator, written
from .results import find_dat_files, input_model

PROFILE_MEMORY = 256 * 2**20  # bytes of profile values kept (1,000 instants of 100 cells x 16 columns: 13 MB)
PROFILE_READ_THREADS = 4  # where opening files is slow, the next ones are read ahead by these threads...
PROFILE_READ_AHEAD = 8  # ...this many files ahead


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
    branch: str = ""  # of a network: the branch whose files these are
    model: Path | None = None  # that branch's model; None: found from the folder (``results.input_model``)
    joined: bool = False  # it flows into another branch: what its model has at the end is not there

    def __post_init__(self) -> None:
        self.key = self.key or _key(self.path)

    def of(self, kind: str, line: str | None = None) -> list[Path]:
        out = []
        for f in self.files:
            ident = dat.classify(f.name)
            if ident and ident.kind == kind and (line is None or ident.line == line) and not _parametric(ident):
                out.append(f)
        return out


@dataclass
class _Found:
    """The files of a case in its folder."""

    branch: str
    model: Path | None
    files: list[Path]
    joined: bool = False


def cases_in(folder: Path, files: list[Path]) -> dict[str, _Found]:
    """The cases that ``files``, a folder's, make: all of them, or those of each branch of a network, by what
    their key adds to the folder's. The branches have the names of their models, in the network's order; what
    the engine writes besides, without a branch, repeats one of them."""
    by_branch: dict[tuple[int, int], list[Path]] = {}
    for f in sorted(files, key=lambda p: dat.natural_key(p.name)):
        ident = dat.classify(f.name)
        if ident is not None and ident.branch is not None:
            by_branch.setdefault(ident.branch, []).append(f)
    if not by_branch:
        return {"": _Found("", None, sorted(files, key=lambda p: dat.natural_key(p.name)))}
    from . import network

    names = network.folder_files(folder)
    source = input_model(folder)
    out = {}
    for (net, i), found in by_branch.items():
        file, joined = names[net][i] if net in names and i < len(names[net]) else ("", False)
        model = (source.parent / file) if source is not None and file else None
        if model is None or not model.is_file():
            named = dat.read_header(found[0]).metadata.input_path
            model = Path(named) if named else model
        name = Path(file.replace("\\", "/")).stem or (model.stem if model is not None else f"{net}-{i}")
        out[f"|{net}-{i}"] = _Found(name, model, found, joined)
    if source is not None:  # the engine numbers them its own way
        order = network.file_order(source)
        out = dict(sorted(out.items(), key=lambda kv: order.get(_key(kv[1].model) if kv[1].model else "", len(order))))
    return out


class ResultSet:
    """Ordered, de-duplicated set of case folders."""

    def __init__(self) -> None:
        self.cases: list[CaseFolder] = []
        self.errors: list[str] = []
        self.removed: set[str] = set()  # cases the user removed: Atualizar never brings them back
        self.unticked: set[str] = set()  # cases the user unticked that left the list: unticked if they come back

    def clear(self) -> None:
        """The list empty, to be filled again (not a removal: nothing to keep out)."""
        self._left(self.cases)
        self.cases = []

    def _left(self, cases: Iterable[CaseFolder]) -> None:
        for c in cases:
            (self.unticked.discard if c.checked else self.unticked.add)(c.key)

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
            for more, found in cases_in(dirs[k], by_dir[k]).items():
                key = k + more
                if key in self.removed:
                    if refreshing:
                        continue
                    self.removed.discard(key)
                case = known.get(key)
                if case:
                    case.files = found.files
                    case.picked = False  # the whole folder was imported now
                else:
                    case = CaseFolder(dirs[k], found.files, key not in self.unticked, root, key=key,
                                      branch=found.branch, model=found.model, joined=found.joined)
                    self.cases.append(case)
                    known[key] = case
                touched.append(case)
        return touched

    def add_files(self, files: list[Path]) -> list[CaseFolder]:
        touched = []
        for f in files:
            f = Path(f)
            if not f.is_file() or not dat.classify(f.name):
                self.errors.append(str(f))
                continue
            more, found = next(iter(cases_in(f.parent, [f]).items()))
            key = _key(f.parent) + more
            case = next((c for c in self.cases if c.key == key), None)
            self.removed.discard(key)
            if case is None:
                case = CaseFolder(f.parent, [], True, f.parent, picked=True, key=key, branch=found.branch,
                                  model=found.model, joined=found.joined)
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
                self._left([case])
                self.cases.remove(case)
                continue
            if case.picked:
                case.files = [f for f in case.files if f.is_file()]
                continue
            now = cases_in(case.path, [f for f in case.path.iterdir() if f.is_file() and dat.classify(f.name)])
            kept = now.get(case.key.removeprefix(_key(case.path)))
            if kept is None:  # a network's folder that now holds other branches, or a single case
                self._left([case])
                self.cases.remove(case)
                continue
            case.files = kept.files
        for r in roots:
            if r.is_dir():
                self.add_folder(r, refreshing=True)

    def remove(self, case: CaseFolder) -> None:
        self.cases = [c for c in self.cases if c is not case]
        self.removed.add(case.key)

    def selected(self) -> list[CaseFolder]:
        return [c for c in self.cases if c.checked]


def case_names(cases: list[CaseFolder]) -> dict[str, str]:
    """Short distinguishing name per case (its branch or its folder; the folder above added on clashes)."""
    names = {c.key: c.branch or c.path.name for c in cases}
    counts: dict[str, int] = {}
    for n in names.values():
        counts[n] = counts.get(n, 0) + 1
    for c in cases:
        if counts[names[c.key]] > 1:
            names[c.key] = f"{c.path.name if c.branch else c.path.parent.name}/{names[c.key]}"
    return names


def case_key(case: CaseFolder) -> str:
    return case.key


# ---------------------------------------------------------------- trends


@dataclass(frozen=True)
class Unread:
    """What a result file has that isn't shown: rows left out (cut, or of another width than the header), or why
    it can't be read."""

    file: Path
    rows: int = 0
    error: str = ""

    @classmethod
    def of(cls, read: dat.Dataset | dat.ProfileIndex) -> Unread | None:
        if not read.incomplete_rows and not read.error:
            return None
        return cls(Path(read.file), read.incomplete_rows, read.error or "")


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


def nearest_instant(times: list[float], wanted: float) -> float | None:
    """Closest real instant (no interpolation); ties go to the earlier time."""
    if not times:
        return None
    return min(times, key=lambda t: (abs(t - wanted), t))


def profile_ranges(path: Path) -> dict[str, tuple[float, float]]:
    """Minimum and maximum of each column of a PERFIS file over all its instants (the whole run)."""
    return dat.read_profile_values(path).ranges


@dataclass
class _Read:
    """A profile file as last read: its stamp then (``file_stamp``), index and spans, and its numbers while they
    are kept in memory (``ProfileStore``), with the variables that ``calculator`` adds."""

    path: Path
    stamp: tuple[int, int]
    index: dat.ProfileIndex
    ranges: dict[str, tuple[float, float]]
    values: dat.ProfileValues | None
    calculator: Calculator


@dataclass
class ProfileSet:
    """The profile files of one case and line, as ``ProfileStore.profiles`` last read them."""

    indexes: dict[Path, dat.ProfileIndex] = field(default_factory=dict)
    times: list[float] = field(default_factory=list)  # every instant, sorted
    where: dict[float, Path] = field(default_factory=dict)  # each instant's first file
    ranges: dict[str, tuple[float, float]] = field(default_factory=dict)  # each column's span over the whole run
    columns: list[str] = field(default_factory=list)  # every column name, in the files' order
    unread: list[Unread] = field(default_factory=list)  # the files not shown whole

    @classmethod
    def of(cls, reads: list[_Read]) -> ProfileSet:
        out = cls()
        seen: set[str] = set()
        for r in reads:
            out.indexes[r.path] = r.index
            if (unread := Unread.of(r.index)) is not None:
                out.unread.append(unread)
            for inst in r.index.instants:
                out.where.setdefault(inst.time, r.path)
            for col, (lo, hi) in r.ranges.items():
                old = out.ranges.get(col)
                out.ranges[col] = (lo, hi) if old is None else (min(old[0], lo), max(old[1], hi))
            for c in r.index.columns:
                if c.name not in seen:
                    seen.add(c.name)
                    out.columns.append(c.name)
        out.times = sorted(out.where)
        return out

    def nearest(self, wanted: float) -> float | None:
        """As ``nearest_instant`` over ``times``, found by halving."""
        i = bisect.bisect_left(self.times, wanted)
        return nearest_instant(self.times[max(0, i - 1): i + 1], wanted)


def _file_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None  # read again where it is parsed, which tells why


def _stamps(folder: Path) -> dict[str, tuple[int, int]]:
    """``file_stamp`` of every file of ``folder``, from one listing."""
    out: dict[str, tuple[int, int]] = {}
    try:
        with os.scandir(folder) as it:
            for e in it:
                try:
                    st = e.stat()
                except OSError:
                    continue
                out[e.name] = (st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    return out


class ProfileStore:
    """The profile files of the cases shown, each read once (``dat.read_profile_values``) and kept until it
    changes (its size or time): going back to a view, Atualizar and a run that writes more instants read only
    the files that are new or changed. Files are known by their case and name: no path lookup per instant.

    Every instant's numbers stay in memory up to ``memory`` bytes; past it, the files used least recently give
    theirs back and are read again when shown. Thread-safe: the views read in workers."""

    def __init__(self, memory: int = PROFILE_MEMORY):
        self.memory = memory
        self.calculator = Calculator()  # the calculated variables added to every file; set it to change them
        self.reads = 0  # files read so far
        self._files: dict[tuple[str, str], _Read] = {}
        self._kept: OrderedDict[tuple[str, str], int] = OrderedDict()  # files with their numbers, oldest use first
        self._used = 0
        self._sets: dict[tuple[str, str], tuple[tuple[Any, ...], ProfileSet]] = {}
        self._gates: dict[tuple[str, str], threading.Lock] = {}  # one reading of a case and line at a time
        self._lock = threading.Lock()

    @staticmethod
    def _key(case: CaseFolder, path: Path) -> tuple[str, str]:
        return case.key, os.path.normcase(path.name)

    def profiles(self, case: CaseFolder, line: str) -> ProfileSet:
        """The case's profile files of ``line``, reading only those not read yet or changed since. A view asking
        while another one reads them waits for that reading (instead of reading them too)."""
        with self._lock:
            gate = self._gates.setdefault((case.key, line), threading.Lock())
        with gate:
            return self._profiles(case, line)

    def _profiles(self, case: CaseFolder, line: str) -> ProfileSet:
        stamps = _stamps(case.path)
        wanted = [(f, self._key(case, f), stamps.get(f.name) or file_stamp(f)) for f in case.of("profile", line)]
        calculator = self.calculator
        signature = (calculator, *((key[1], stamp) for _f, key, stamp in wanted))
        with self._lock:
            known = self._sets.get((case.key, line))
            if known is not None and known[0] == signature:
                return known[1]
            stale = [(f, key, stamp) for f, key, stamp in wanted
                     if key not in self._files or self._files[key].stamp != stamp
                     or (self._files[key].calculator != calculator and self._files[key].values is None)]
            self.reads += len(stale)
            again = [(key, self._files[key]) for _f, key, _s in wanted if key in self._files
                     and self._files[key].calculator != calculator and key not in {k for _g, k, _t in stale}]
        for key, read in again:  # other calculations over the numbers in memory: nothing is read
            old = read.values
            if old is None:  # given back meanwhile, for the room of another file
                old = dat.read_profile_values(read.path)
            pv = calculator.profiles(written(old))
            with self._lock:
                self._drop(key)
                self._files[key] = made = _Read(read.path, read.stamp, pv.index, pv.ranges, pv, calculator)
                self._keep(key, made)
        if stale:
            for (f, key, stamp), plain in zip(stale, self._read([f for f, _k, _s in stale])):
                pv = calculator.profiles(plain)
                with self._lock:
                    self._drop(key)
                    self._files[key] = read = _Read(f, stamp, pv.index, pv.ranges, pv, calculator)
                    self._keep(key, read)
        with self._lock:
            ps = ProfileSet.of([self._files[key] for _f, key, _s in wanted if key in self._files])
            self._sets[(case.key, line)] = (signature, ps)
        return ps

    def _read(self, files: list[Path]) -> Iterator[dat.ProfileValues]:
        """``read_profile_values`` of each file, in order, one after another while opening them is fast. Where it
        is slow (a network folder, an antivirus: even the quickest of the first files took a third of the time of
        reading its numbers), other threads read the next files ahead; the numbers are still read here, one file
        at a time (in threads they would only wait for one another: twice as slow)."""
        from concurrent.futures import Future, ThreadPoolExecutor

        pool: ThreadPoolExecutor | None = None
        ahead: deque[Future[bytes | None]] = deque()
        opening: list[float] = []
        parsing: list[float] = []
        try:
            for i, f in enumerate(files):
                t0 = time.perf_counter()
                data = ahead.popleft().result() if pool is not None else _file_bytes(f)
                t1 = time.perf_counter()
                pv = dat.read_profile_values(f) if data is None else dat.profile_values(f, data)
                if pool is not None:
                    if i + PROFILE_READ_AHEAD < len(files):
                        ahead.append(pool.submit(_file_bytes, files[i + PROFILE_READ_AHEAD]))
                elif len(opening) < PROFILE_READ_AHEAD:  # the quickest of a few: another thread's turn is no delay
                    opening.append(t1 - t0)
                    parsing.append(time.perf_counter() - t1)
                    if len(opening) == PROFILE_READ_AHEAD and min(opening) > min(parsing) / 3 and i + 1 < len(files):
                        pool = ThreadPoolExecutor(max_workers=PROFILE_READ_THREADS)
                        ahead.extend(pool.submit(_file_bytes, g) for g in files[i + 1: i + 1 + PROFILE_READ_AHEAD])
                yield pv
        finally:
            if pool is not None:
                pool.shutdown(cancel_futures=True)

    def peek(self, case: CaseFolder, path: Path, time: float) -> dat.Dataset | None:
        """The instant ``time`` of a file read by ``profiles``, when its numbers are in memory (else None)."""
        pv = self._values(self._key(case, path))
        return None if pv is None else dat.instant_dataset(path, pv, time)

    def get(self, case: CaseFolder, path: Path, time: float) -> dat.Dataset:
        """The instant ``time`` of a file, read again when its numbers are not in memory."""
        key = self._key(case, path)
        pv = self._values(key)
        if pv is None:
            with self._lock:
                read = self._files.get(key)
            calculator = read.calculator if read is not None else self.calculator
            pv = calculator.profiles(dat.read_profile_values(path))
            with self._lock:
                self.reads += 1
                read = self._files.get(key)
                if read is not None and read.values is None and read.calculator == calculator:
                    read.values = pv
                    self._keep(key, read)
        return dat.instant_dataset(path, pv, time)

    def _values(self, key: tuple[str, str]) -> dat.ProfileValues | None:
        with self._lock:
            read = self._files.get(key)
            if read is None or read.values is None:
                return None
            self._kept.move_to_end(key)
            return read.values

    def _keep(self, key: tuple[str, str], read: _Read) -> None:
        """Count ``read``'s numbers in memory; past the budget, the files used least recently give theirs back."""
        size = read.values.nbytes if read.values is not None else 0
        if size > self.memory:
            read.values = None
            return
        self._kept[key] = size
        self._used += size
        while self._used > self.memory:
            old, n = self._kept.popitem(last=False)
            self._used -= n
            self._files[old].values = None

    def _drop(self, key: tuple[str, str]) -> None:
        self._files.pop(key, None)
        self._used -= self._kept.pop(key, 0)

    def retain(self, cases: Iterable[str]) -> None:
        """Forget the files of every case but ``cases`` (case keys): they are no longer shown."""
        keep = set(cases)
        with self._lock:
            for key in [k for k in self._files if k[0] not in keep]:
                self._drop(key)
            self._sets = {k: v for k, v in self._sets.items() if k[0] in keep}
            self._gates = {k: v for k, v in self._gates.items() if k[0] in keep}

    @property
    def memory_used(self) -> int:
        return self._used

    def __len__(self) -> int:
        """The files known (read at least once and not forgotten)."""
        return len(self._files)
