"""New models: a complete, runnable model from a few numbers (*Arquivo › Novo modelo*).

Three kinds, each a function of its ``Field`` values, in the engine's units and with Portuguese keys:

* ``well``: a vertical producer, from the reservoir to the wellhead, and a short jumper on the seabed;
* ``line``: a flowline on the seabed and a riser to the platform, alone (fed by a liquid source) or, in a
  network, fed by the branches that arrive at its start;
* ``network``: wells that meet at a gathering point and the line that takes their production to the platform.

All are drawn on one vertical plane (``modoXY``) with the sea surface at y = 0 and the seabed at minus the water
depth, so a well's end and the start of the line that receives it are the same point. The other values (casing,
materials, discretization, profiles written) are ordinary ones, there to be edited.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .i18n import tr

WELL, LINE, NETWORK = "well", "line", "network"
KINDS = (WELL, LINE, NETWORK)

Model = dict[str, Any]
Values = Mapping[str, float]


@dataclass(frozen=True)
class Field:
    """A number the form asks for: ``key`` names it (``new.field.<key>``)."""

    key: str
    unit: str  # the engine's (the form shows the one chosen for it)
    default: float
    minimum: float
    maximum: float
    group: str  # new.group.<group>


FLUID = (
    Field("api", "", 28, 5, 60, "fluid"),
    Field("gor", "Sm3/Sm3", 100, 0, 5000, "fluid"),
    Field("gasDensity", "", 0.75, 0.55, 1.5, "fluid"),
    Field("bsw", "", 0.1, 0, 1, "fluid"),
)
RESERVOIR = (
    Field("staticPressure", "kgf/cm2", 290, 1, 2000, "reservoir"),
    Field("reservoirTemperature", "degC", 90, 0, 250, "reservoir"),
    Field("productivity", "(sm3/d)/(kgf/cm2)", 25, 0.001, 10000, "reservoir"),
)
WELL_PIPES = (
    Field("reservoirDepth", "m", 3000, 10, 12000, "well"),
    Field("tubingDiameter", "m", 0.1243, 0.01, 1, "well"),
    Field("jumperLength", "m", 60, 1, 20000, "well"),
    Field("jumperDiameter", "m", 0.1524, 0.01, 2, "well"),
)
SEA = (
    Field("waterDepth", "m", 1000, 1, 4000, "sea"),
    Field("seabedTemperature", "degC", 4, -2, 40, "sea"),
)
LINE_PIPES = (
    Field("flowlineLength", "m", 6000, 1, 300000, "line"),
    Field("riserReach", "m", 600, 0, 20000, "line"),
    Field("lineDiameter", "m", 0.2032, 0.01, 2, "line"),
    Field("surfaceTemperature", "degC", 20, -20, 60, "line"),
)
OUTLET = Field("outletPressure", "kgf/cm2", 15, 1, 1000, "line")
SOURCE = (
    Field("liquidRate", "sm3/d", 2000, 1, 100000, "source"),
    Field("sourceTemperature", "degC", 60, 0, 200, "source"),
)
WELL_OUTLET = Field("wellOutletPressure", "kgf/cm2", 80, 1, 1000, "well")
WELLS = Field("wells", "", 2, 1, 12, "network")

FIELDS: dict[str, tuple[Field, ...]] = {
    WELL: (*RESERVOIR, *WELL_PIPES, WELL_OUTLET, *SEA, *FLUID),
    LINE: (*LINE_PIPES, OUTLET, *SOURCE, *SEA, *FLUID),
    NETWORK: (WELLS, *RESERVOIR, *WELL_PIPES, *LINE_PIPES, OUTLET, *SEA, *FLUID),
}

PLATFORM_HEIGHT = 20.0  # m: the riser's top above the sea
CELL = 100.0  # m: about the length of a cell of the long ducts
STEEL, COMPLETION_FLUID, CEMENT, INSULATION = 0, 1, 2, 3  # the ids of the materials
PROFILES = ("pressao", "temperatura", "holdup", "ugs", "uls", "arra", "rhog", "rhol", "vazaoMassicaGas",
            "vazaoMassicaLiquido", "QLstd", "QLWstd", "QGstd", "hidro", "fric", "temperaturaAmbiente")


def defaults(kind: str) -> dict[str, float]:
    return {f.key: f.default for f in FIELDS[kind]}


def wrong(kind: str, values: Values) -> str | None:
    """The key of the first value outside its range, or that contradicts another one; None: all are good."""
    for f in FIELDS[kind]:
        v = values.get(f.key, f.default)
        if not math.isfinite(v) or not f.minimum <= v <= f.maximum:
            return f.key
    if kind != LINE and values.get("reservoirDepth", 0) <= values.get("waterDepth", 0):
        return "reservoirDepth"
    return None


def cells(length: float, size: float = CELL) -> int:
    """How many cells a duct takes: about ``size`` long, never fewer than four."""
    return max(4, round(length / size))


def _materials() -> list[Model]:
    return [
        {"id": STEEL, "rotulo": tr("new.label.steel"), "tipo": 0, "condutividade": 45, "calorEspecifico": 480,
         "rho": 7850},
        {"id": COMPLETION_FLUID, "rotulo": tr("new.label.completionFluid"), "tipo": 2},
        {"id": CEMENT, "rotulo": tr("new.label.cement"), "tipo": 0, "condutividade": 1.0, "calorEspecifico": 1000,
         "rho": 1900},
        {"id": INSULATION, "rotulo": tr("new.label.insulation"), "tipo": 0, "condutividade": 0.17,
         "calorEspecifico": 1500, "rho": 750},
    ]


def _layer(label: str, material: int, thickness: float) -> Model:
    return {"rotulo": tr(label), "idMaterial": material, "tipoMedicaoCamada": "ESPESSURA", "espessura": thickness}


def _pipe(ident: int, label: str, diameter: float, insulation: float) -> Model:
    return {"id": ident, "rotulo": tr(label), "diametroInterno": diameter, "rugosidade": 4.5e-5,
            "camadas": [_layer("new.label.steelLayer", STEEL, 0.0127),
                        _layer("new.label.insulationLayer", INSULATION, insulation)]}


def _tubing(ident: int, diameter: float) -> Model:
    return {"id": ident, "rotulo": tr("new.label.wellSection"), "diametroInterno": diameter, "rugosidade": 4.5e-5,
            "camadas": [_layer("new.label.steelLayer", STEEL, 0.0077),
                        _layer("new.label.annulusLayer", COMPLETION_FLUID, 0.0405),
                        _layer("new.label.casingLayer", STEEL, 0.0137),
                        _layer("new.label.cementLayer", CEMENT, 0.05)]}


def _duct(ident: int, label: str, section: int, start: tuple[float, float], end: tuple[float, float],
          outside: tuple[float, float], water: bool) -> Model:
    """A duct from ``start`` to ``end``; ``outside``: the temperature around it at both."""
    length = math.dist(start, end)
    n = cells(length)
    out: Model = {"id": ident, "rotulo": tr(label), "idCorte": section}
    out.update({"ambienteExterno": 1} if water else {"idFormacao": 0})
    out.update({"angulo": math.atan2(end[1] - start[1], end[0] - start[0]), "xCoor": end[0], "yCoor": end[1],
                "discretizacao": [{"nCelulas": n, "comprimento": length / n}], "nCelulas_XY": n})
    around: Model = {"compInter": [0, 1], "tempExterna": list(outside)}
    if water:
        around["velExterna"] = [0.1, 0.3]
    out["condicoesIniciais"] = around
    return out


def _base(v: Values, start: tuple[float, float]) -> Model:
    """What every model has: the options, the fluid and the materials."""
    return {
        "sistema": "MULTIFASICO",
        "configuracaoInicial": {
            "linhaGas": False, "transiente": False, "modoXY": True, "xProdInicio": start[0], "yProdInicio": start[1],
            "Formacao": {"Propriedades": [{"id": 0, "rotulo": tr("new.label.rock"), "condutividade": 2.5,
                                           "calorEspecifico": 1000, "massaEspecifica": 2500}],
                         "TempoProducao": 365}},
        "fluidosProducao": [{"id": 0, "api": v["api"], "rgo": v["gor"], "densidadeGas": v["gasDensity"],
                             "bsw": v["bsw"]}],
        "fluidoGas": {"densidadeGas": v["gasDensity"]},
        "material": _materials(),
    }


def _outputs() -> Model:
    return {"perfilProducao": {"tempo": [0], **dict.fromkeys(PROFILES, True)}}


def well(values: Values, end_x: float = 0.0, side: int = -1) -> Model:
    """A vertical producer whose jumper ends at ``end_x``; ``side``: it stands to the left (-1) or right (1) of it."""
    v = {**defaults(WELL), **values}
    x, seabed = end_x + side * v["jumperLength"], -v["waterDepth"]
    bottom, head, end = (x, -v["reservoirDepth"]), (x, seabed), (end_x, seabed)
    tubing = v["reservoirDepth"] - v["waterDepth"]
    model = _base(v, bottom)
    model["secaoTransversal"] = [_tubing(0, v["tubingDiameter"]),
                                 _pipe(1, "new.label.jumperSection", v["jumperDiameter"], 0.05)]
    model["dutosProducao"] = [
        _duct(0, "new.label.tubing", 0, bottom, head, (v["reservoirTemperature"], v["seabedTemperature"]), False),
        _duct(1, "new.label.jumper", 1, head, end, (v["seabedTemperature"],) * 2, True)]
    model["separador"] = {"tempo": [0], "pressao": [v["wellOutletPressure"]]}
    model["ipr"] = [{"id": 0, "ativo": True, "tipoIPR": 0, "indiFluidoPro": 0, "comprimentoMedido": 0.1,
                     "tempoPressaoEstatica": [0], "pressaoEstatica": [v["staticPressure"]],
                     "tempoTemperaturas": [0], "temperaturas": [v["reservoirTemperature"]],
                     "tempoip": [0], "ip": [v["productivity"]], "tempoii": [0], "ii": [v["productivity"]]}]
    model["master1"] = {"comprimentoMedido": tubing}
    model.update(_outputs())
    return model


def line(values: Values, start_x: float = 0.0, fed: bool = False) -> Model:
    """A flowline from ``start_x`` and a riser; ``fed`` by the branches of a network, else by a liquid source."""
    v = {**defaults(LINE), **values}
    seabed, cold, warm = -v["waterDepth"], v["seabedTemperature"], v["surfaceTemperature"]
    start, base = (start_x, seabed), (start_x + v["flowlineLength"], seabed)
    # the riser goes along a third of its reach near the seabed and then rises: two straight ducts
    middle = (base[0] + 0.55 * v["riserReach"], seabed + 0.3 * v["waterDepth"])
    top = (base[0] + v["riserReach"], PLATFORM_HEIGHT)
    half = cold + 0.3 * (warm - cold)
    model = _base(v, start)
    model["secaoTransversal"] = [_pipe(0, "new.label.lineSection", v["lineDiameter"], 0.05)]
    model["dutosProducao"] = [
        _duct(0, "new.label.flowline", 0, start, base, (cold, cold), True),
        _duct(1, "new.label.riserBottom", 0, base, middle, (cold, half), True),
        _duct(2, "new.label.riserTop", 0, middle, top, (half, warm), True)]
    model["separador"] = {"tempo": [0], "pressao": [v["outletPressure"]]}
    if not fed:
        model["fonteLiquido"] = [{"id": 0, "ativo": True, "indiFluidoPro": 0, "comprimentoMedido": 0.1,
                                  "tempo": [0], "temperatura": [v["sourceTemperature"]], "beta": [0],
                                  "vazaoLiquido": [v["liquidRate"]]}]
    model.update(_outputs())
    return model


def network(files: list[str], collectors: list[list[int]]) -> Model:
    """The network of the branches in ``files``; ``collectors``: the branches each one flows into."""
    feeders: list[list[int]] = [[] for _ in files]
    for i, to in enumerate(collectors):
        for j in to:
            feeders[j].append(i)
    return {
        "configuracaoInicial": {"ParametroInicial": 0.5, "Relaxacao": 0.5, "limiteConvergencia": 0.001,
                                "Transiente": False, "fluidoRede": 1},
        "Arquivos": list(files),
        "Conexao": [{"ativo": True, "coletores": list(to), "afluentes": feeders[i]}
                    for i, to in enumerate(collectors)],
    }


def gathering(values: Values, wells: list[Values] | None = None) -> tuple[list[tuple[str, Model]], list[list[int]]]:
    """The branches of a gathering network (the name of each file, without suffix, and its model) and what each
    flows into: the wells, on alternate sides of the gathering point and each pair farther from it, then the
    line. ``wells``: what differs in each well."""
    v = {**defaults(NETWORK), **values}
    each = wells if wells is not None else [{} for _ in range(int(v["wells"]))]
    out = [(tr("new.file.well", n=n + 1),
            well({**v, "jumperLength": v["jumperLength"] * (1 + n // 2), **own}, side=-1 if n % 2 == 0 else 1))
           for n, own in enumerate(each)]
    out.append((tr("new.file.line"), line(v, fed=True)))
    return out, [[len(each)] for _ in each] + [[]]


# ---------------------------------------------------------------- the files

SUFFIX = ".mr3"
FORBIDDEN = '<>:"/\\|?*'  # in a file's name, in some system


class NameTaken(Exception):
    """A file or folder of that name is there already: nothing is written over it."""


def good_name(name: str) -> bool:
    return bool(name.strip(" .")) and not any(c in FORBIDDEN or ord(c) < 32 for c in name)


def free_name(folder: Path, name: str, is_folder: bool = False) -> str:
    """``name``, or the first of ``name-2``, ``name-3``… that is free in ``folder``."""
    out, n = name, 1
    while (folder / (out if is_folder else out + SUFFIX)).exists():
        n += 1
        out = f"{name}-{n}"
    return out


def _text(model: Model) -> str:
    return json.dumps(model, indent=2, ensure_ascii=False) + "\n"


def create(kind: str, values: Values, folder: Path, name: str) -> Path:
    """Write a new model in ``folder`` and return the file to open: ``name.mr3``, or a folder ``name`` with the
    network and its branches. Raises ``NameTaken``, or ``OSError``."""
    if kind == NETWORK:
        home = folder / name
        try:
            home.mkdir(parents=True)
        except FileExistsError:
            raise NameTaken(str(home)) from None
        branches, collectors = gathering(values)
        files = [f"{stem}{SUFFIX}" for stem, _model in branches]
        if name + SUFFIX in files:  # the network is named as one of its branches
            files[files.index(name + SUFFIX)] = f"{name}-2{SUFFIX}"
        for file, (_stem, model) in zip(files, branches):
            write_new(home / file, model)
        return write_new(home / (name + SUFFIX), network(files, collectors))
    return write_new(folder / (name + SUFFIX), well(values) if kind == WELL else line(values))


def write_new(path: Path, model: Model) -> Path:
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(_text(model))
    except FileExistsError:
        raise NameTaken(str(path)) from None
    return path
