"""Continue a simulation from a state saved by an earlier one (the engine's ``.snp`` files).

A transient run saves the whole state of the line at its end, and at the instants of ``tempo.gravaMomento``:
``Saida<seconds>-<model>.snp`` among its results. A model with ``condicaoInicial`` 2 starts from the one that
``SnapShotArq`` names, in the model's folder.

The engine does not take the clock from the file: the new run starts at 0 and would play every schedule of the model
again from its beginning. So ``continuation`` moves them: each gets the value it had at the instant of the state as
its first row, and the rows still to come, earlier by that much. Between rows the engine goes in straight lines, the
time steps included, so what follows is the same as in a run that never stopped.

Neither does the file say *which* pig is on its way, and the engine then reads the data of none: such a state is
refused (``State.pig``). It must also have as many cells as the model (``cells_of``).

``origin`` is the time of the whole simulation at which the state was saved, over any number of continued runs: a line
that ``save_state`` adds at the end of the copy it makes, where the engine does not read.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import unit_system
from .jsondoc import write_atomic
from .model import as_dict, as_list, finite, is_obj, service_enabled

SUFFIX = ".snp"
FROM_STATE = 2  # condicaoInicial
PIG_PLACE = 91  # of ``estadoPig`` among the values of a cell

#: (time key, the columns it times) of the objects of each root key, or of a nested one. A curve that happens to be as
#: long as a schedule (x1/cv1 of a valve, the curve of a pump) is not one: hence a list and not a rule.
SCHEDULES: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "tempo": (("tempos", ("dtmax",)), ("tempoSegrega", ("segrega",))),
    "valvula": (("tempo", ("abertura",)), ("tempoAberturaMon", ("aberturaMon",)),
                ("tempoAberturaJus", ("aberturaJus",)), ("tempoFonte", ("massLiqP", "massLiqC", "massGas"))),
    "fonteLiquido": (("tempo", ("temperatura", "beta", "vazaoLiquido")),),
    "fonteMassa": (("tempo", ("temperatura", "vazaoMassT", "vazaoMassC", "vazaoMassG")),),
    "fonteGas": (("tempo", ("temperatura", "vazaoGas", "vazaoFluidoComplementar")),),
    "fonteCalor": (("tempo", ("calor",)),),
    "ipr": (("tempoPressaoEstatica", ("pressaoEstatica",)), ("tempoqMax", ("qMax",)),
            ("tempoTemperaturas", ("temperaturas",)), ("tempoip", ("ip",)), ("tempoii", ("ii",)),
            ("tempoICV", ("abertura",)), ("tempoForchheimer", ("aForchheimer", "bForchheimer"))),
    "bcs": (("tempo", ("frequencia",)),),
    "multibcs": (("tempo", ("frequencia",)),),
    "bombaVolumetrica": (("tempo", ("frequencia",)),),
    "deltaPressao": (("tempo", ("deltaPressao",)),),
    "master1": (("tempo", ("abertura",)),),
    "master2": (("tempo", ("abertura",)),),
    "fontePressao": (("tempo", ("abertura",)), ("tempoChk", ("check",))),
    "gasInj": (("tempo", ("temperatura", "vazaoGas", "pressaoInjecao")),),
    "chokeSup": (("tempo", ("abertura",)),),
    "chokeInj": (("tempo", ("abertura",)),),
    "separador": (("tempo", ("pressao",)),),
}
NESTED: dict[tuple[str, str], tuple[tuple[str, tuple[str, ...]], ...]] = {
    ("configuracaoInicial", "condicaoPressao"): (("tempo", ("pressao", "temperatura", "titulo", "razaoBeta")),),
    ("configuracaoInicial", "condicaoVazPres"): (("tempo", ("pressao", "temperatura", "VazMass", "razaoBeta")),),
    ("configuracaoInicial", "Avancado"): (("TcorrecaoModComp", ("correcaoModComp",)), ("Tsonico", ("sonico",))),
}
#: instants to write something at, with no values
INSTANTS = (("perfilProducao", "tempo"), ("perfilServico", "tempo"), ("perfisTransP", "tempo"),
            ("perfisTransS", "tempo"), ("detalheCelulaUnitaria", "tempoImpres"))


@dataclass(frozen=True)
class State:
    path: Path
    time: float  # s, on the clock of the run that saved it
    cells: int  # of the production line
    gas_cells: int  # of the service line
    pig: bool = False  # one was on its way
    origin: float | None = None  # s, on the clock of the whole simulation; None: the engine's own file

    @property
    def absolute(self) -> float:
        return self.time if self.origin is None else self.origin


class BadState(ValueError):
    """A file that is not a state, or one of a run that broke down (``str`` of it: the file)."""


_TIME = re.compile(r"Tempo\s*=\s*(\S+)")
_ORIGIN = re.compile(r"Origem\s*=\s*(\S+)")
_NAME = re.compile(r"Saida(\d+)-.*\.snp$", re.IGNORECASE)


def _number(pattern: re.Pattern[str], text: str) -> float | None:
    found = pattern.search(text)
    try:
        value = float(found.group(1)) if found else math.nan
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def read_state(path: Path) -> State:
    """What a ``.snp`` file has. Raises ``BadState``, or ``OSError``."""
    text = Path(path).read_text(encoding="latin-1")
    time = _number(_TIME, text[-400:])
    rows = [line for line in text.splitlines() if line.startswith("Celula de producao=")]
    if time is None or time < 0 or not rows or re.search(r"[;>]\s*-?(?:nan|inf)", text, re.IGNORECASE):
        raise BadState(str(path))
    pig = False
    for line in rows:
        values = line.partition("->")[2].split(";")
        pig = pig or (len(values) > PIG_PLACE and values[PIG_PLACE].strip() == "1")
    gas = sum(1 for line in text.splitlines() if line.startswith("Celula de servico="))
    return State(Path(path), time, len(rows), gas, pig, _number(_ORIGIN, text[-400:]))


def _tail(path: Path) -> str:
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400))
        return f.read().decode("latin-1")


def time_of(path: Path) -> float:
    """The instant of a state, on the clock of its run. Raises ``BadState``, or ``OSError``."""
    time = _number(_TIME, _tail(path))
    if time is None:
        raise BadState(str(path))
    return time


def states_in(folder: Path) -> list[Path]:
    """The states a run left in its folder, the latest first."""
    try:
        found = [(int(m.group(1)), p) for p in folder.iterdir() if (m := _NAME.match(p.name))]
    except OSError:
        return []
    return [p for _t, p in sorted(found, key=lambda x: (-x[0], x[1].name))]


def save_state(state: State, target: Path, origin: float) -> None:
    """A copy of ``state`` at ``target``, with the time of the whole simulation it is of."""
    data = state.path.read_bytes()
    if state.origin is not None:  # a copy of a copy
        data = re.sub(rb"\s*Origem\s*=\s*\S+\s*$", b"", data)
    write_atomic(target, data.rstrip() + f"\n\n Origem =  {origin:.12g}\n".encode("ascii"))


# ---------------------------------------------------------------- the model


def is_continued(model: Any) -> bool:
    cfg = as_dict(as_dict(model).get("configuracaoInicial"))
    return cfg.get("condicaoInicial") == FROM_STATE and isinstance(cfg.get("SnapShotArq"), str)


def origin_of(model: Any, folder: Path) -> float:
    """When, on the clock of the whole simulation, a run of ``model`` starts: 0 for one that continues nothing, or
    whose state cannot be read."""
    if not is_continued(model):
        return 0.0
    try:
        tail = _tail(folder / model["configuracaoInicial"]["SnapShotArq"])
    except OSError:
        return 0.0
    origin = _number(_ORIGIN, tail)
    return origin if origin is not None else _number(_TIME, tail) or 0.0


def cells_of(model: Any, ducts: str = "dutosProducao") -> int:
    """How many cells the model divides its line into."""
    return sum(int(part["nCelulas"]) for duct in as_list(as_dict(model).get(ducts)) if is_obj(duct)
               for part in as_list(duct.get("discretizacao")) if is_obj(part) and finite(part.get("nCelulas")))


def service_cells(model: Any) -> int:
    return cells_of(model, "dutosServico") if service_enabled(model) else 0


def duration_of(model: Any) -> float:
    """For how long a run of ``model`` goes on; an hour for one that says nothing."""
    final = as_dict(as_dict(model).get("tempo")).get("tempoFinal")
    return float(final) if finite(final) and final > 0 else 3600.0


def stem_of(name: str) -> str:
    """The name of the first model of a chain: ``well`` for ``well-600s``."""
    return re.sub(r"-\d+s(?:-\d+)?$", "", name) or name


def value_at(times: list[float], values: list[Any], t: float) -> Any:
    """What a schedule is at ``t``, as the engine takes it: straight between two rows, its ends held."""
    after = next((i for i, at in enumerate(times) if at > t), None)
    if after is None:
        return values[-1]
    if after == 0:
        return values[0]
    a, b = values[after - 1], values[after]
    if isinstance(a, bool) or isinstance(b, bool) or not (finite(a) and finite(b)):
        return a
    part = (t - times[after - 1]) / (times[after] - times[after - 1])
    return unit_system.tidy(a + part * (b - a))


def _moved(raw: dict[str, Any], time_key: str, columns: tuple[str, ...], t: float) -> bool:
    """Move the schedule of ``time_key`` in ``raw``; whether it still changes after ``t``."""
    times = raw.get(time_key)
    if not isinstance(times, list) or not times or not all(finite(x) for x in times):
        return False
    there = [c for c in columns if isinstance(raw.get(c), list) and len(raw[c]) == len(times)]
    if not there:
        return False
    first = next((i for i, at in enumerate(times) if at > t), len(times))
    changes = any(raw[c][i] != raw[c][i - 1] for c in there for i in range(max(first, 1), len(times)))
    for c in there:
        raw[c] = [value_at(times, raw[c], t), *raw[c][first:]]
    raw[time_key] = [0, *(unit_system.tidy(at - t) for at in times[first:])]
    return changes


def _objects(value: Any) -> list[dict[str, Any]]:
    return [v for v in (value if isinstance(value, list) else [value]) if is_obj(v)]


@dataclass(frozen=True)
class Continuation:
    model: dict[str, Any]
    changing: tuple[str, ...] = ()  # the root keys whose schedules still change
    pigs_gone: int = 0  # launched before the state: taken out


def continuation(model: dict[str, Any], t: float, duration: float, file: str) -> Continuation:
    """``model`` (Portuguese keys) going on from the state ``file``, saved ``t`` seconds into its run, for ``duration``
    more."""
    out = copy.deepcopy(model)
    changing: list[str] = []
    for key, pairs in SCHEDULES.items():
        for raw in _objects(out.get(key)):
            for time_key, columns in pairs:
                if _moved(raw, time_key, columns, t) and key not in changing:
                    changing.append(key)
    for (parent, child), pairs in NESTED.items():
        for raw in _objects(as_dict(out.get(parent)).get(child)):
            for time_key, columns in pairs:
                if _moved(raw, time_key, columns, t) and child not in changing:
                    changing.append(child)
    for key, time_key in INSTANTS:
        for raw in _objects(out.get(key)):
            if isinstance(raw.get(time_key), list):
                left = [unit_system.tidy(at - t) for at in raw[time_key] if finite(at) and t < at <= t + duration]
                raw[time_key] = [0, *left]
    pigs = as_list(out.get("pig"))
    left_pigs = [p for p in pigs if not (is_obj(p) and finite(p.get("tempo")) and p["tempo"] <= t)]
    for pig in left_pigs:
        if is_obj(pig) and finite(pig.get("tempo")):
            pig["tempo"] = unit_system.tidy(pig["tempo"] - t)
    if pigs:
        out["pig"] = left_pigs
    if not left_pigs:
        out.pop("pig", None)
    time = out.setdefault("tempo", {})
    time["tempoFinal"] = unit_system.tidy(duration)
    if isinstance(time.get("gravaMomento"), list):
        time["gravaMomento"] = [unit_system.tidy(at - t) for at in time["gravaMomento"] if finite(at) and at > t]
        if not time["gravaMomento"]:
            del time["gravaMomento"]
    cfg = out.setdefault("configuracaoInicial", {})
    cfg.update({"transiente": True, "condicaoInicial": FROM_STATE, "SnapShotArq": file})
    return Continuation(out, tuple(changing), len(pigs) - len(left_pigs))


def saved_instants(model: Any) -> list[float]:
    """The instants at which a run of ``model`` saves its state, besides its end."""
    times = as_dict(as_dict(model).get("tempo")).get("gravaMomento")
    return [t for t in as_list(times) if finite(t)]
