"""Networks: branch models joined by their ends (the engine's ``-s REDE``).

A network file names the branch files (``Arquivos``) and, in the same order, what each branch flows into
(``Conexao``: ``coletores``, downstream) and what flows into it (``afluentes``, upstream), by index. This module
reads one, whatever is wrong with it, finds what is wrong, lays its branches out for the diagram and works out
the edits: each gives the values to write, both sides of every connection kept in step.

The engine reads a network with Portuguese keys only (it translates a branch model, not a network), so an English
one is shown and edited like any other, and converted before it runs.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import jsonpointer as jp
from .geometry import PRODUCTION, build_line
from .i18n import tr
from .jsondoc import Issue
from .model import as_dict, as_list, config, finite, is_active, safe_int

SOURCE = "network"
FILES, LINKS, LAYOUT = "Arquivos", "Conexao", "layout"
TO, FROM = "coletores", "afluentes"
MISMATCH = 1.0  # m: further than this, the end of a branch and the start of its collector are not the same point
REPORT = "relatorioSucessoRede.dat"  # what the engine tells of a network's solution
SPECIAL = ("AnelGL", "Injecao", "fonteRedeParalela")  # gas-lift ring, injection, parallel lines: other rules apply

Changes = list[tuple[str, Any]]  # (pointer, value), as ``DocumentController.set_values`` takes them
Position = tuple[float, float]


def is_network(value: Any) -> bool:
    """Whether a document is a network: a list of branch files, or connections, and no line of its own."""
    if not isinstance(value, dict) or "dutosProducao" in value or "productionPipe" in value:
        return False
    return any(isinstance(value.get(k), list) for k in (LINKS, "connection")) or \
        any(isinstance(value.get(k), list) for k in (FILES, "files"))


def is_special(model: Any) -> bool:
    return any(config(model).get(k) is True for k in SPECIAL)


@dataclass(frozen=True)
class Branch:
    index: int
    file: str  # as written; "" when the entry is not a name
    to: tuple[int, ...] = ()  # the branches it flows into, those that exist
    feeders: tuple[int, ...] = ()
    active: bool = True  # in the network, and used by the steady-state solution
    imposed: bool = False  # its outlet keeps the pressure of its own model
    reversed: bool = False
    blocked: int | None = None  # of two collectors, the closed one

    @property
    def name(self) -> str:
        return Path(self.file.replace("\\", "/")).stem if self.file else f"#{self.index}"


@dataclass(frozen=True)
class Network:
    branches: tuple[Branch, ...] = ()

    @property
    def links(self) -> list[tuple[int, int]]:
        return [(b.index, j) for b in self.branches for j in b.to]

    @property
    def outlets(self) -> list[int]:
        return [b.index for b in self.branches if not b.to]


def _indexes(value: Any, count: int) -> tuple[int, ...]:
    return tuple(dict.fromkeys(i for i in as_list(value) if safe_int(i) and 0 <= i < count))


def read(model: Any) -> Network:
    """The network of ``model`` (Portuguese keys), as far as it can be read. A connection written on one side
    only is one all the same (``check`` tells)."""
    model = as_dict(model)
    files, links = as_list(model.get(FILES)), as_list(model.get(LINKS))
    n = len(files)
    entries = [as_dict(links[i]) if i < len(links) else {} for i in range(n)]
    to = [list(_indexes(e.get(TO), n)) for e in entries]
    for i, e in enumerate(entries):
        for j in _indexes(e.get(FROM), n):
            if i not in to[j]:
                to[j].append(i)
    out = []
    for i, e in enumerate(entries):
        blocked = e.get("bloqueio")
        out.append(Branch(
            i, files[i] if isinstance(files[i], str) else "", tuple(to[i]),
            tuple(j for j in range(n) if i in to[j]), is_active(e) and e.get("permanente", 1) != 0,
            e.get("PressaoImposta") is True, e.get("reverso") in (1, True),
            blocked if safe_int(blocked) and blocked in to[i] else None))
    return Network(tuple(out))


# ---------------------------------------------------------------- the branch models


@dataclass(frozen=True)
class BranchInfo:
    """What the diagram and the checks take from a branch's model."""

    kind: str = "unknown"  # well | line | missing | invalid | unknown
    start: Position | None = None  # where the flow enters and leaves, m
    end: Position | None = None
    absolute: bool = False  # its ducts are given by coordinates (``modoXY``): where it starts changes its geometry
    fed: bool = False  # something produces in it (IPR, a source)
    length: float | None = None  # m
    diameter: float | None = None  # of its last duct, m
    error: str = ""


SOURCES = ("ipr", "fonteGas", "fonteLiquido", "fonteMassa", "fontePressao", "fontePoroRadial", "fontePoro2D")


def describe(model: Any) -> BranchInfo:
    """``model``: a branch's, with Portuguese keys."""
    if not isinstance(model, dict) or is_network(model):
        return BranchInfo("invalid", error=tr("network.err.notBranch"))
    active = {k for k in SOURCES if any(isinstance(e, dict) and is_active(e) for e in as_list(model.get(k)))}
    line = build_line(model, PRODUCTION)
    start = end = None
    if line.segments:
        a, b = line.segments[0].start, line.segments[-1].end
        start, end = (a.x, a.y), (b.x, b.y)
    return BranchInfo("well" if "ipr" in active else "line", start, end, config(model).get("modoXY") is True,
                      bool(active) or any(k in config(model) for k in ("condicaoPressao", "condicaoVazPres")),
                      line.total_length or None, line.segments[-1].inner_diameter if line.segments else None)


def load_branch(path: Path) -> BranchInfo:
    """``describe`` of the model at ``path``, or why there is none."""
    from .case_model import parse_model

    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return BranchInfo("missing", error=tr("network.err.missing", path=path))
    except OSError as e:
        return BranchInfo("invalid", error=str(e))
    model = parse_model(data)
    return describe(model) if model is not None else BranchInfo("invalid", error=tr("network.err.notJson", path=path))


def stamp(path: Path) -> tuple[int, int] | None:
    """What tells one version of a file from the next; None when it is not there."""
    from .results_service import file_stamp

    return file_stamp(path)


def branch_info(path: Path) -> BranchInfo:
    """``load_branch``, read again only when the file changes."""
    from .i18n import language

    return _known(path, stamp(path), language())


@lru_cache(maxsize=1024)
def _known(path: Path, _stamp: object, _language: str) -> BranchInfo:
    return load_branch(path)


def infos(model: Any, folder: Path) -> dict[int, BranchInfo]:
    """What is known of each branch of the network ``model``, saved in ``folder``."""
    return {b.index: branch_info(folder / b.file) for b in read(model).branches if b.file}


# ---------------------------------------------------------------- what is wrong


def _entry(i: int, *more: str) -> str:
    return jp.join([LINKS, i, *more])


def loop(net: Network) -> list[int]:
    """The branches of a loop, in flow order; empty when there is none."""
    state = [0] * len(net.branches)  # 0 not seen, 1 on the way here, 2 done
    for root in range(len(net.branches)):
        stack: list[tuple[int, int]] = [(root, 0)] if state[root] == 0 else []
        way: list[int] = []
        while stack:
            node, k = stack.pop()
            if k == 0:
                state[node] = 1
                way.append(node)
            to = net.branches[node].to
            if k < len(to):
                stack.append((node, k + 1))
                if state[to[k]] == 1:
                    return way[way.index(to[k]):]
                if state[to[k]] == 0:
                    stack.append((to[k], 0))
            else:
                state[node] = 2
                way.pop()
    return []


def structure(model: Any) -> list[Issue]:
    """What keeps the engine from solving the network at all: it stops, or never ends."""
    model = as_dict(model)
    out: list[Issue] = []

    def wrong(pointer: str, key: str, /, **params: Any) -> None:
        out.append(Issue(pointer, tr(key, **params), "error", SOURCE))

    files, links = as_list(model.get(FILES)), as_list(model.get(LINKS))
    if not files:
        wrong(jp.join([FILES]) if FILES in model else "", "network.err.empty")
        return out
    for i, name in enumerate(files):
        if not isinstance(name, str) or not name.strip():
            wrong(jp.join([FILES, i]), "network.err.noName", n=i)
    if len(files) != len(links):
        wrong(jp.join([LINKS]) if LINKS in model else "", "network.err.count", files=len(files), links=len(links))
    cfg = config(model)
    for key in ("ParametroInicial", "Relaxacao"):
        if not finite(cfg.get(key)):
            wrong("/configuracaoInicial" if "configuracaoInicial" in model else "", "network.err.required", key=key)
    n, special = len(files), is_special(model)
    for i, entry in enumerate(as_dict(e) for e in links[:n]):
        for key, other in ((TO, FROM), (FROM, TO)):
            where = _entry(i, key) if key in entry else _entry(i)
            ids = entry.get(key)
            if not isinstance(ids, list):
                wrong(where, "network.err.required", key=key)
                continue
            for k, j in enumerate(ids):
                at = jp.child(where, k)
                if not safe_int(j) or not 0 <= j < n:
                    wrong(at, "network.err.index", id=j, last=n - 1)
                elif j == i:
                    wrong(at, "network.err.self")
                elif j in ids[:k]:
                    wrong(at, "network.err.twice", id=j)
                elif j < len(links) and i not in as_list(as_dict(links[j]).get(other)) and not special:
                    wrong(at, "network.err.oneSided", a=i, b=j, key=f"{LINKS}/{j}/{other}")
        blocked = entry.get("bloqueio")
        if safe_int(blocked) and blocked >= 0 and \
                (len(as_list(entry.get(TO))) != 2 or blocked not in as_list(entry.get(TO))):
            wrong(_entry(i, "bloqueio"), "network.err.block")
        if cfg.get("ChuteNos") is True and i < n and as_list(entry.get(TO)):
            for key in ("PressaoMontante", "PressaoJusante"):
                if not finite(entry.get(key)):
                    wrong(_entry(i), "network.err.guess", key=key)
    net = read(model)
    around = [] if special else loop(net)
    if around:
        names = " → ".join(net.branches[i].name for i in [*around, around[0]])
        wrong(_entry(around[0], TO), "network.err.loop", way=names)
    return out


def check(model: Any, infos: Mapping[int, BranchInfo] | None = None) -> list[Issue]:
    """``structure`` and, with what is known of the branch models, ``misfits``."""
    return structure(model) + (misfits(model, infos) if infos is not None else [])


def misfits(model: Any, infos: Mapping[int, BranchInfo]) -> list[Issue]:
    """What the branch models have that does not fit the network. A file that is not there is for ``file_issues``
    to tell."""
    out: list[Issue] = []
    net = read(model)
    special = is_special(model)
    for b in net.branches:
        info = infos.get(b.index)
        if info is None or not b.active:
            continue
        at = jp.join([FILES, b.index])
        if info.kind == "invalid":
            out.append(Issue(at, info.error, "error", SOURCE))
            continue
        if not b.feeders and not info.fed and info.kind == "line" and not special:
            out.append(Issue(at, tr("network.warn.notFed", name=b.name), "warning", SOURCE))
        for j in b.to:
            out += _joint(net, b, net.branches[j], info, infos.get(j))
    return out


def _joint(net: Network, a: Branch, b: Branch, first: BranchInfo, second: BranchInfo | None) -> list[Issue]:
    """The end of a branch and the start of the one it flows into, when their ducts are given by coordinates."""
    if second is None or not (first.absolute and second.absolute):
        return []
    end = first.start if a.reversed else first.end
    start = second.end if b.reversed else second.start
    if end is None or start is None or math.dist(end, start) <= MISMATCH:
        return []
    return [Issue(jp.join([FILES, a.index]),
                  tr("network.warn.apart", a=a.name, b=b.name, ax=f"{end[0]:g}", ay=f"{end[1]:g}",
                     bx=f"{start[0]:g}", by=f"{start[1]:g}"), "warning", SOURCE)]


# ---------------------------------------------------------------- the diagram


def depths(net: Network) -> list[int]:
    """How many branches from the farthest source each one is: its column. Loops do not hang it."""
    out = [0] * len(net.branches)
    for _ in net.branches:  # the longest way has as many steps as branches
        changed = False
        for i, j in net.links:
            if out[j] < out[i] + 1 <= len(net.branches):
                out[j], changed = out[i] + 1, True
        if not changed:
            break
    last = max(out, default=0)
    for i in net.outlets:  # the ends of the network, side by side
        if net.branches[i].feeders:
            out[i] = last
    for i in sorted(range(len(out)), key=lambda i: -out[i]):  # a well beside the branch it flows into
        b = net.branches[i]
        if b.to and not b.feeders:
            out[i] = max(0, min(out[j] for j in b.to) - 1)
    return out


def arrange(net: Network) -> list[Position]:
    """A column and a row for each branch: downstream to the right, each centred on what flows into it, so that
    connections do not cross while the network is a tree."""
    column = depths(net)
    rows: dict[int, float] = {}
    taken: set[tuple[int, float]] = set()
    free = 0.0  # the next row with nothing in it

    def place(i: int, row: float) -> None:
        while (column[i], row) in taken:
            row += 1.0
        rows[i] = row
        taken.add((column[i], row))

    roots = [*net.outlets, *range(len(net.branches))]  # all of them: a loop has no outlet
    for root in roots:
        stack = [(root, False)]
        seen = set(rows)
        while stack:
            i, fed = stack.pop()
            if fed:
                above = [rows[j] for j in net.branches[i].feeders if j in rows]
                if above:
                    place(i, sum(above) / len(above))
                    free = max(free, rows[i] + 1)
                else:
                    place(i, free)
                    free += 1
            elif i not in seen:
                seen.add(i)
                stack.append((i, True))
                stack += [(j, False) for j in reversed(net.branches[i].feeders)]
    return [(float(column[i]), rows[i]) for i in range(len(column))]


def positions(model: Any, net: Network) -> list[Position]:
    """Where the diagram shows each branch: where it was put (``layout``), else ``arrange``."""
    saved = as_dict(as_dict(as_dict(model).get(LAYOUT)).get("branches"))
    out = arrange(net)
    for b in net.branches:
        at = as_list(saved.get(b.file))
        if len(at) == 2 and all(finite(v) for v in at):
            out[b.index] = (float(at[0]), float(at[1]))
    return out


def move(model: Any, net: Network, moved: Mapping[int, Position]) -> Changes:
    """The branches put somewhere else by hand: only they keep a place of their own."""
    layout = dict(as_dict(as_dict(model).get(LAYOUT)))
    branches = dict(as_dict(layout.get("branches")))
    known = {b.file for b in net.branches}
    branches = {k: v for k, v in branches.items() if k in known}
    for i, (x, y) in moved.items():
        branches[net.branches[i].file] = [round(x, 2), round(y, 2)]
    return [("/" + LAYOUT, {**layout, "branches": branches})]


def rearrange(model: Any) -> Changes:
    """Every branch back where ``arrange`` puts it."""
    layout = {k: v for k, v in as_dict(as_dict(model).get(LAYOUT)).items() if k != "branches"}
    return [("/" + LAYOUT, layout)] if LAYOUT in as_dict(model) else []


# ---------------------------------------------------------------- edits


def _entries(model: Any, count: int) -> list[dict[str, Any]]:
    """A copy of the connections, one for each branch, each with its two lists."""
    links = as_list(as_dict(model).get(LINKS))
    out = []
    for i in range(count):
        entry = dict(as_dict(links[i])) if i < len(links) else {}
        entry[TO], entry[FROM] = list(as_list(entry.get(TO))), list(as_list(entry.get(FROM)))
        out.append(entry)
    return out


def _tidy(entries: list[dict[str, Any]]) -> None:
    """A blockage only while it is one of two collectors."""
    for e in entries:
        if "bloqueio" in e and (len(e[TO]) != 2 or e["bloqueio"] not in e[TO]):
            del e["bloqueio"]


def refusal(model: Any, a: int, b: int) -> str:
    """Why branch ``a`` cannot flow into ``b``; "" when it can."""
    net = read(model)
    if a == b:
        return tr("network.err.self")
    if b in net.branches[a].to:
        return tr("network.err.already", a=net.branches[a].name, b=net.branches[b].name)
    if is_special(model):
        return ""
    seen, todo = set(), [b]
    while todo:
        i = todo.pop()
        if i == a:
            return tr("network.err.wouldLoop", a=net.branches[a].name, b=net.branches[b].name)
        if i not in seen:
            seen.add(i)
            todo += net.branches[i].to
    return ""


def connect(model: Any, a: int, b: int) -> Changes:
    """``a`` flows into ``b``."""
    entries = _entries(model, len(as_list(as_dict(model).get(FILES))))
    if b not in entries[a][TO]:
        entries[a][TO].append(b)
    if a not in entries[b][FROM]:
        entries[b][FROM].append(a)
    _tidy(entries)
    return [("/" + LINKS, entries)]


def disconnect(model: Any, a: int, b: int) -> Changes:
    entries = _entries(model, len(as_list(as_dict(model).get(FILES))))
    entries[a][TO] = [j for j in entries[a][TO] if j != b]
    entries[b][FROM] = [i for i in entries[b][FROM] if i != a]
    _tidy(entries)
    return [("/" + LINKS, entries)]


def add(model: Any, files: Iterable[str], into: int | None = None, at: Position | None = None,
        fed_by: int | None = None) -> Changes:
    """New branches at the end of the list, flowing into ``into`` when there is one; ``at``: where the first goes;
    ``fed_by``: a branch that flows into the first."""
    old = list(as_list(as_dict(model).get(FILES)))
    new = list(files)
    entries = _entries(model, len(old))
    for k, _name in enumerate(new):
        i = len(old) + k
        entries.append({TO: [] if into is None else [into], FROM: []})
        if into is not None:
            entries[into][FROM].append(i)
    if fed_by is not None:
        entries[fed_by][TO].append(len(old))
        entries[len(old)][FROM].append(fed_by)
    out: Changes = [("/" + FILES, old + new), ("/" + LINKS, entries)]
    if at is not None:
        net = Network(tuple(Branch(i, f if isinstance(f, str) else "") for i, f in enumerate(old + new)))
        out += move(model, net, {len(old) + k: (at[0], at[1] + k) for k in range(len(new))})
    return out


def remove(model: Any, gone: Iterable[int]) -> Changes:
    """The branches ``gone`` out of the network (their files stay): the others keep their connections, with the
    numbers they have now."""
    files = list(as_list(as_dict(model).get(FILES)))
    out_ = set(gone)
    keep = [i for i in range(len(files)) if i not in out_]
    number = {old: new for new, old in enumerate(keep)}
    entries = _entries(model, len(files))
    kept = []
    for i in keep:
        e = entries[i]
        for key in (TO, FROM):
            e[key] = [number[j] for j in e[key] if safe_int(j) and j in number]
        for key in ("bloqueio", "derivaPrincipal"):
            if safe_int(e.get(key)):
                if e[key] in number:
                    e[key] = number[e[key]]
                else:
                    del e[key]
        kept.append(e)
    _tidy(kept)
    return [("/" + FILES, [files[i] for i in keep]), ("/" + LINKS, kept)]


def entry(model: Any, index: int) -> Any:
    """The connection of branch ``index``, as written; None when there is none."""
    links = as_list(as_dict(model).get(LINKS))
    return links[index] if 0 <= index < len(links) else None


def set_option(model: Any, index: int, key: str, value: Any) -> Changes:
    """An option of the connection of branch ``index``; None takes it out."""
    entries = _entries(model, len(as_list(as_dict(model).get(FILES))))
    if value is None:
        entries[index].pop(key, None)
    else:
        entries[index][key] = value
    return [("/" + LINKS, entries)]


def duplicate(model: Any, index: int, name: str) -> Changes:
    """A new branch, in file ``name``, that flows into what branch ``index`` does."""
    changes = dict(add(model, [name]))
    entries, new = changes["/" + LINKS], len(as_list(as_dict(model).get(FILES)))
    for j in read(model).branches[index].to:
        entries[new][TO].append(j)
        entries[j][FROM].append(new)
    return list(changes.items())


def copy_beside(path: Path) -> Path:
    """A copy of a branch file under the next free name (``poco-1`` gives ``poco-2``)."""
    import re
    import shutil

    found = re.fullmatch(r"(.*?)(\d+)", path.stem)
    base, n = (found[1], int(found[2])) if found else (path.stem + "-", 1)
    while True:
        n += 1
        target = path.with_name(f"{base}{n}{path.suffix}")
        if not target.exists():
            shutil.copyfile(path, target)
            return target


def text_of(model: Any) -> str:
    """``model`` as the text of a file."""
    import json

    return json.dumps(model, ensure_ascii=False, indent=2) + "\n"


def replace_file(model: Any, index: int, name: str) -> Changes:
    """Another file for a branch, in the same place of the diagram."""
    old = as_list(as_dict(model).get(FILES))[index]
    out: Changes = [(jp.join([FILES, index]), name)]
    saved = as_dict(as_dict(as_dict(model).get(LAYOUT)).get("branches"))
    if old in saved and old != name:
        layout = dict(as_dict(as_dict(model).get(LAYOUT)))
        layout["branches"] = {(name if k == old else k): v for k, v in saved.items()}
        out.append(("/" + LAYOUT, layout))
    return out


# ---------------------------------------------------------------- what a run wrote


@dataclass
class BranchRun:
    """The steady state of a branch, from its profile and its summary, in the engine's units."""

    inlet_pressure: float | None = None
    wellhead_pressure: float | None = None  # at master 1
    outlet_pressure: float | None = None
    outlet_temperature: float | None = None
    oil: float | None = None  # Sm3/d
    water: float | None = None
    gas: float | None = None


@dataclass
class NetworkRun:
    branches: dict[str, BranchRun] = field(default_factory=dict)  # by the branch's file name
    dropped: dict[str, str] = field(default_factory=dict)  # branches the engine left out, and why
    unsolved: bool = False  # the network as a whole did not converge
    stale: bool = False  # the network, or a branch, is not the one that ran


def branch_run(profile: Any) -> BranchRun:
    """``profile``: the instant of a ``PERFISP`` file (``dat.Dataset``) shown. The flow rates are those before the
    last cell: at its outlet, the engine writes them with the fluid of the branch that receives it."""
    from .dat import fold

    rows = [r for r in profile.rows if len(r) == len(profile.columns)]

    def column(*starts: str) -> int:
        return int(profile.column_index(lambda n: fold(n).startswith(starts)))

    def value(row: int, i: int) -> float | None:
        return rows[row][i] if i >= 0 and rows and finite(rows[row][i]) else None

    pressure, temperature = column("pressao", "pressure"), column("temperatura (", "temperature (", "temperatura")
    names = [fold(c.name) for c in profile.columns]
    oil = next((i for i, n in enumerate(names) if "oleo morto (" in n or "dead oil (" in n), -1)
    liquid = next((i for i, n in enumerate(names) if "oleo morto + agua (" in n or "dead oil + water (" in n), -1)
    gas = next((i for i, n in enumerate(names) if "gas livre + dissolvido" in n or "free + dissolved" in n), -1)
    inner = -2 if len(rows) > 2 else -1
    out = BranchRun(inlet_pressure=value(0, pressure), outlet_pressure=value(-1, pressure),
                    outlet_temperature=value(-1, temperature), oil=value(inner, oil), gas=value(inner, gas))
    total = value(inner, liquid)
    if total is not None and out.oil is not None:
        out.water = max(0.0, total - out.oil)
    return out


BRANCH_DROPPED = "1008"  # the engine's code: a branch that failed was left out, and it went on without it


def read_run(folder: Path, path: Path) -> NetworkRun | None:
    """What the run in ``folder`` wrote for the branches of the network at ``path``; None when it wrote nothing."""
    from . import dat, run_log
    from .case_model import load
    from .results import RUN_LOG
    from .results_service import cases_in

    try:
        files = [f for f in folder.iterdir() if f.is_file()]
    except OSError:
        return None
    names = {i: f for f, i in _by_name(path).items()}
    order = file_order(path)
    out = NetworkRun()
    for more, case in cases_in(folder, [f for f in files if dat.classify(f.name)]).items():
        index = order.get(_real(case.model)) if more and case.model is not None else None
        profile = next((f for f in case.files if (k := dat.classify(f.name)) is not None and k.kind == "profile"
                        and k.line == PRODUCTION), None)
        if index is None or profile is None:
            continue
        values = dat.read_profile_values(profile)
        if values.index.instants:
            run = out.branches[names[index]] = branch_run(
                dat.instant_dataset(profile, values, values.index.instants[-1].time))
            for f in (f for f in case.files if (k := dat.classify(f.name)) is not None and k.kind == "summary"):
                _ends(run, dat.read(f))
    out.stale = load(folder, path).changed or any(
        load(folder, path.parent / f, branch=True).changed for f in out.branches)
    log = run_log.read(folder / RUN_LOG)
    for e in log.entries if log is not None else ():
        if e.code == BRANCH_DROPPED:
            text, _, name = e.text.rpartition(": ")
            index = _by_name(path).get(name, order.get(_real(path.parent / name)))
            if index is not None:
                out.dropped[names[index]] = text
    try:
        report = dat.decode((folder / REPORT).read_bytes())[0]
        out.unsolved = "falha na converg" in dat.fold(report)
    except OSError:
        pass
    return out if out.branches or out.dropped or out.unsolved else None


def _ends(run: BranchRun, summary: Any) -> None:
    """The pressures at the ends of the branch, which its summary has at the boundaries and the profile in the
    cells beside them."""
    if not summary.rows:
        return
    for name, key in (("P_INI_TUB", "inlet_pressure"), ("P_ANM", "wellhead_pressure"), ("P_JUS_CKP", "outlet_pressure")):
        i = summary.column_index(lambda n, name=name: n.startswith(name))
        if 0 <= i < len(summary.rows[0]) and finite(summary.rows[0][i]):
            setattr(run, key, summary.rows[0][i])


def branch_files(path: Path) -> list[Path]:
    """The branch files of the network at ``path``; none when it is not one."""
    from .case_model import read_model

    model = read_model(path)
    return [path.parent / b.file for b in read(model).branches if b.file] if is_network(model) else []


def _real(path: Path) -> str:
    import os

    return os.path.normcase(os.path.realpath(path))


def _by_name(path: Path) -> dict[str, int]:
    """The place of each branch file, as the network at ``path`` writes it."""
    from .case_model import read_model

    out: dict[str, int] = {}
    for i, f in enumerate(as_list(as_dict(read_model(path)).get(FILES))):
        if isinstance(f, str):
            out.setdefault(f, i)
    return out


def folder_files(folder: Path) -> dict[int, list[tuple[str, bool]]]:
    """The branch files of each internal network a run solved (``RedeInterna-<n>.json``), in the engine's order, and
    whether each flows into another branch."""
    import json

    out: dict[int, list[tuple[str, bool]]] = {}
    for n in range(1000):
        path = folder / f"RedeInterna-{n}.json"
        if not path.is_file():
            break
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        out[n] = [(b.file, bool(b.to)) for b in read(data).branches]
    return out


def file_order(path: Path) -> dict[str, int]:
    """The place of each branch file (its real path) in the network at ``path``."""
    return {_real(path.parent / f): i for f, i in _by_name(path).items()}
