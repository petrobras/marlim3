"""Equipment added with a form (*Modelo › Adicionar equipamento*): what each kind asks for and what it writes.

A ``Kind`` is one object of the model (``ipr``, ``valvula``…) with the few values it needs: its position,
``Field`` values, a ``schedule`` of what changes over time (one row, a constant) and, for a pump, its ``curve``.
Everything is in the engine's units and with Portuguese keys; the other properties of the object keep the
engine's defaults, to be set in Editing. Labels: ``equip.<key>`` for a kind, ``equip.f.<label>`` for a value.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .geometry import Line
from .model import as_dict, as_list, config, is_active, is_obj, safe_int

Number = float | int
Values = Mapping[str, Number]
Rows = Sequence[Sequence[Number]]

NUMBER, WHOLE, CHOICE, FLAG, FLUID, POSITION = "number", "whole", "choice", "flag", "fluid", "position"


@dataclass(frozen=True)
class Field:
    key: str
    unit: str = ""
    default: float = 0.0
    minimum: float = 0.0
    maximum: float = math.inf
    kind: str = NUMBER
    choices: tuple[int, ...] = ()  # of a CHOICE or FLAG (0 and 1: false and true), named equip.f.<label>.<choice>
    when: tuple[str, tuple[int, ...]] | None = None  # only with these values of another field
    label: str = ""  # of its texts; the key when empty

    @property
    def text(self) -> str:
        return "equip.f." + (self.label or self.key)


@dataclass(frozen=True)
class Kind:
    key: str
    fields: tuple[Field, ...] = ()
    schedule: tuple[Field, ...] = ()  # columns; the instants are a column of their own, the first one
    curve: tuple[Field, ...] = ()
    curve_rows: tuple[tuple[Number, ...], ...] = ()
    several: bool = True  # a list in the model; else one object
    times: tuple[tuple[str, str], ...] = ()  # the instants of a column that has its own list of them
    service: bool = False  # needs the service line on
    transient: bool = False  # does something in transient runs only

    @property
    def text(self) -> str:
        return "equip." + self.key

    def shown(self, values: Values) -> tuple[Field, ...]:
        """The fields asked for with ``values``."""
        return tuple(f for f in self.fields if _applies(f, values))

    def columns(self, values: Values) -> tuple[Field, ...]:
        return tuple(f for f in self.schedule if _applies(f, values))


def _applies(f: Field, values: Values) -> bool:
    return f.when is None or values.get(f.when[0]) in f.when[1]


AT = Field("comprimentoMedido", "m", 0, kind=POSITION, label="position")
FLUID_ID = Field("indiFluidoPro", kind=FLUID, label="fluid")
TEMPERATURE = Field("temperatura", "degC", 60, -50, 400, label="temperature")
OPENING = Field("abertura", "", 1, 0, 1, label="opening")
DISCHARGE = Field("cd", "", 0.84, 0.001, 1, label="discharge")
FREQUENCY = Field("frequencia", "Hz", 60, 0, 1000, label="frequency")
TIME = Field("tempo", "s", 0, 0, label="time")

# the curve of a pump of 60 stages at 60 Hz, to be replaced by the maker's (demos/MultiESP)
PUMP_CURVE: tuple[tuple[Number, ...], ...] = (
    (0, 53.5, 1.2, 0), (9375, 47, 1.3, 40), (20000, 39, 1.5, 64), (25000, 34, 1.5, 68), (29750, 26, 1.5, 64),
    (34375, 17, 1.4, 50))

LINEAR, COMBINED, VOGEL = 0, 1, 2  # tipoIPR
ORIFICE, PRESSURE, VENTURI = 0, 1, 2  # tipoValvula

KINDS: tuple[Kind, ...] = (
    Kind("ipr", (AT, FLUID_ID, Field("tipoIPR", kind=CHOICE, choices=(LINEAR, COMBINED, VOGEL), label="ipr")),
         (Field("pressaoEstatica", "kgf/cm2", 250, 1, 3000, label="staticPressure"),
          Field("temperaturas", "degC", 80, 0, 400, label="reservoirTemperature"),
          Field("ip", "(sm3/d)/(kgf/cm2)", 20, 0, 1e6, when=("tipoIPR", (LINEAR, COMBINED)), label="productivity"),
          Field("qMax", "sm3/d", 3000, 0, 1e7, when=("tipoIPR", (VOGEL,)), label="maximumRate")),
         times=(("pressaoEstatica", "tempoPressaoEstatica"), ("temperaturas", "tempoTemperaturas"),
                ("ip", "tempoip"), ("qMax", "tempoqMax"))),
    Kind("fonteLiquido", (AT, FLUID_ID),
         (Field("vazaoLiquido", "sm3/d", 100, -1e7, 1e7, label="liquidRate"), TEMPERATURE,
          Field("beta", "", 0, 0, 1, label="complementary"))),
    Kind("fonteGas", (AT, Field("seco", kind=FLAG, default=1, choices=(1, 0), label="dry"),
                      Field("indiFluidoPro", kind=FLUID, when=("seco", (0,)), label="fluid")),
         (Field("vazaoGas", "sm3/d", 100000, -1e9, 1e9, label="gasRate"), TEMPERATURE)),
    Kind("fonteMassa", (AT, FLUID_ID, Field("tipoTermo", kind=CHOICE, choices=(0, 1), label="flash")),
         (Field("vazaoMassT", "kg/s", 1, -1e6, 1e6, label="massRate"),
          Field("vazaoMassC", "kg/s", 0, -1e6, 1e6, label="complementaryMassRate"),
          Field("vazaoMassG", "kg/s", 0, -1e6, 1e6, when=("tipoTermo", (1,)), label="gasMassRate"), TEMPERATURE)),
    Kind("fonteGasLift", (Field("comprimentoMedidoProducao", "m", kind=POSITION, label="position"),
                          Field("tipoValvula", kind=CHOICE, choices=(ORIFICE, PRESSURE, VENTURI), label="glv"),
                          Field("diametroOrificio", "m", 0.00794, 1e-4, 0.5, label="orifice"),
                          Field("cdvgl", "", 0.84, 0.001, 1.5, label="discharge"),
                          Field("razaoArea", "", 0.1, 0, 0.99, when=("tipoValvula", (PRESSURE,)), label="areaRatio"),
                          Field("pressaoCalibracao", "psi", 1000, 0, 20000, when=("tipoValvula", (PRESSURE,)),
                                label="domePressure"),
                          Field("temperaturaCalibracao", "degF", 60, -50, 500, when=("tipoValvula", (PRESSURE,)),
                                label="domeTemperature"),
                          Field("diametroExterno", "m", 0.0254, 1e-4, 0.5, when=("tipoValvula", (PRESSURE,)),
                                label="port")), service=True),
    Kind("bcs", (AT, Field("nestag", "", 60, 1, 2000, WHOLE, label="stages"),
                 Field("freqref", "Hz", 60, 1, 1000, label="curveFrequency"),
                 Field("nestagFab", "", 1, 1, 2000, WHOLE, label="curveStages"),
                 Field("EficienciaMotor", "", 100, 1, 100, label="motor")),
         (FREQUENCY,),
         (Field("vazao", "BPD", label="pumpRate"), Field("head", "ft", label="head"),
          Field("potencia", "hp", label="power"), Field("eficiencia", "", 0, 0, 100, label="efficiency")), PUMP_CURVE),
    Kind("bombaVolumetrica", (AT, Field("capacidade", "cm3", 1000, 1e-3, 1e9, label="capacity"),
                              Field("fatorpoli", "", 1.2, 0.5, 5, label="polytropic")), (FREQUENCY,)),
    Kind("deltaPressao", (AT,), (Field("deltaPressao", "kgf/cm2", 10, -3000, 3000, label="pressureIncrease"),)),
    Kind("valvula", (AT, DISCHARGE), (OPENING,)),
    Kind("master1", (AT,), (OPENING,), several=False),
    Kind("chokeSup", (Field("coeficienteDescarga", "", 0.84, 0.001, 1, label="discharge"),), (OPENING,), several=False),
    Kind("separador", (), (Field("pressao", "kgf/cm2", 15, 0.1, 3000, label="pressure"),), several=False),
    Kind("gasInj", (Field("tipoCC", kind=CHOICE, choices=(1, 0), default=1, label="injection"),),
         (Field("vazaoGas", "sm3/d", 150000, 0, 1e9, label="gasRate"),
          Field("pressaoInjecao", "kgf/cm2", 160, 1, 3000, label="injectionPressure"),
          Field("temperatura", "degC", 40, -50, 400, label="temperature")), several=False, service=True),
    Kind("pig", (Field("lancador", "m", kind=POSITION, label="launcher"),
                 Field("recebedor", "m", math.inf, kind=POSITION, label="receiver"),
                 Field("tempo", "s", 0, label="launch"),
                 Field("folgaArea", "", 0, 0, 1, label="clearance"),
                 Field("deltaPressao", "kgf/cm2", 0.1, 0, 1000, label="pigPressure"),
                 Field("cdPig", "", 0.84, 0.001, 1, label="discharge")), transient=True),
)
INFLOWS = ("ipr", "fonteLiquido", "fonteGas", "fonteMassa")
BY_KEY = {k.key: k for k in KINDS}
FIXED: dict[str, dict[str, Any]] = {  # values the form does not ask for
    "bcs": {"correcHI": True}, "valvula": {"curvaCV": 0}, "chokeSup": {"curvaCV": 0, "modelo": 0}}


def why_not(model: Any, kind: Kind, line: Line) -> str:
    """Why the model takes no such equipment now (a text's key); empty when it does."""
    model = as_dict(model)
    if not kind.several and model.get(kind.key) is not None:
        return "equip.not.there"
    if kind.service and config(model).get("linhaGas") is not True:
        return "equip.not.service"
    if any(f.kind == POSITION for f in kind.fields) and not line.usable:
        return "equip.not.line"
    return ""


def fluids(model: Any) -> list[int]:
    """The ids of the production fluids an inflow or a source can have."""
    found = [f.get("id") for f in as_list(as_dict(model).get("fluidosProducao")) if is_obj(f)]
    return [int(i) for i in found if safe_int(i)] or [0]


def _fed(model: Any) -> bool:
    """Something flows into the line already."""
    return any(is_active(e) for key in INFLOWS for e in as_list(as_dict(model).get(key)))


def defaults(kind: Kind, model: Any, line: Line, at: float | None = None) -> dict[str, Number]:
    """The first values of the form; ``at``: the position chosen on the line, in the order of the ducts. The first
    inflow of a model goes at the line's inlet, where a steady-state run asks for one."""
    if kind.key in INFLOWS and not _fed(model):
        at = line.total_length if line.reversed else 0.0
    out: dict[str, Number] = {}
    for f in kind.fields:
        if f.kind == POSITION:
            end = line.total_length
            out[f.key] = _round(end if f.default == math.inf else at if at is not None else 0.0, end)
        elif f.kind == FLUID:
            out[f.key] = fluids(model)[0]
        else:
            out[f.key] = f.default
    return out


def _round(s: float, end: float) -> Number:
    return _plain(min(max(round(s, 1), 0.0), end))


@dataclass(frozen=True)
class Wrong:
    """A value that cannot be: ``text`` says why (a text's key), of ``field`` and, in a table, at ``row``."""

    text: str
    field: Field | None = None
    row: int = -1


def wrong(kind: Kind, values: Values, schedule: Rows, curve: Rows, line: Line) -> Wrong | None:
    """The first thing to put right; ``schedule`` rows: the instant, then the columns shown."""
    for f in kind.shown(values):
        v = values.get(f.key)
        if f.kind == POSITION:
            if v is None or not 0 <= v <= line.total_length:
                return Wrong("equip.wrong.position", f)
        elif v is None or not math.isfinite(v) or not f.minimum <= v <= f.maximum and f.kind in (NUMBER, WHOLE):
            return Wrong("equip.wrong.value", f)
        elif f.kind == WHOLE and v != int(v):
            return Wrong("equip.wrong.whole", f)
    if kind.key == "pig" and values["recebedor"] <= values["lancador"]:
        return Wrong("equip.wrong.receiver", BY_KEY["pig"].fields[1])
    columns = kind.columns(values)
    if columns and not schedule:
        return Wrong("equip.wrong.noRow")
    before = -math.inf
    for i, row in enumerate(schedule if columns else ()):
        if (i == 0 and row[0] != 0) or row[0] <= before:
            return Wrong("equip.wrong.firstTime" if i == 0 else "equip.wrong.times", TIME, i)
        before = row[0]
        for f, v in zip(columns, row[1:], strict=True):
            if not f.minimum <= v <= f.maximum:
                return Wrong("equip.wrong.value", f, i)
    return _wrong_curve(kind, curve)


def _wrong_curve(kind: Kind, curve: Rows) -> Wrong | None:
    if not kind.curve:
        return None
    if len(curve) < 2:
        return Wrong("equip.wrong.curve")
    for i, row in enumerate(curve):
        for f, v in zip(kind.curve, row, strict=True):
            if not f.minimum <= v <= f.maximum:
                return Wrong("equip.wrong.value", f, i)
        if i and row[0] <= curve[i - 1][0]:
            return Wrong("equip.wrong.curveOrder", kind.curve[0], i)
    return None


def _plain(v: Number) -> Number:
    """Whole numbers as integers, as the interface writes them everywhere."""
    return int(v) if isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else v


def _next_id(model: Any, key: str) -> int:
    ids = [int(e["id"]) for e in as_list(as_dict(model).get(key)) if is_obj(e) and safe_int(e.get("id"))]
    return max(ids, default=-1) + 1


def build(kind: Kind, model: Any, values: Values, schedule: Rows, curve: Rows) -> dict[str, Any]:
    """The object to write."""
    out: dict[str, Any] = {"id": _next_id(model, kind.key)} if kind.several else {}
    out["ativo"] = True
    for f in kind.shown(values):
        v = values[f.key]
        out[f.key] = bool(v) if f.kind == FLAG else int(v) if f.kind != NUMBER and f.kind != POSITION else _plain(v)
    out.update(FIXED.get(kind.key, {}))
    columns, own = kind.columns(values), dict(kind.times)
    instants = [_plain(row[0]) for row in schedule]
    if columns and len(own) == 0:
        out["tempo"] = instants
    for n, f in enumerate(columns, 1):
        if f.key in own:
            out[own[f.key]] = list(instants)
        out[f.key] = [_plain(row[n]) for row in schedule]
    for n, f in enumerate(kind.curve):
        out[f.key] = [_plain(row[n]) for row in curve]
    if kind.key == "ipr":  # what goes back into the reservoir, as easily as what comes out (Vogel: its slope at rest)
        out["tempoii"] = list(instants)
        out["ii"] = out["ip"] if "ip" in out else [round(1.8 * q / p, 6) for q, p in zip(out["qMax"],
                                                                                         out["pressaoEstatica"])]
    if kind.key == "gasInj" and out["tipoCC"] == 0:
        out["chuteVazaoInjecao"] = True  # the first gas rate is where the search for the steady state starts
    if kind.key == "fonteGas":
        out["vazaoFluidoComplementar"] = [0] * len(schedule)
    return out


def insertion(kind: Kind, model: Any, value: dict[str, Any]) -> tuple[str, str | None, Any, str]:
    """Where ``value`` goes: the parent, the key in it (None: the end of a list), what to insert there and the
    pointer it will have."""
    if not kind.several:
        return "", kind.key, value, "/" + kind.key
    there = as_dict(model).get(kind.key)
    if isinstance(there, list):
        return "/" + kind.key, None, value, f"/{kind.key}/{len(there)}"
    return "", kind.key, [value], f"/{kind.key}/0"
