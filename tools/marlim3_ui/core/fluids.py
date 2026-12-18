"""Fluidos: the fluid objects of a model, the fluid options of ``configuracaoInicial`` and where each
fluid is used (Modelos › Fluidos).

Fluid objects: every item of ``fluidosProducao`` (referred to by ``id``), ``fluidoComplementar`` (the
inert third liquid: glycol, inhibitor, completion fluid) and ``fluidoGas`` (dry gas of the service
line and of dry gas sources).

Uses, as ``Leitura.cpp`` reads them:

* a production fluid by its id: ``ipr`` (``indiFluidoPro``, legacy ``indFluidoPro``),
  ``fonteLiquido``, ``fonteMassa``, ``fonteGas`` when not ``seco``, ``fontePressao`` when
  ``tipoFluido`` is 0, the initial fill ``configuracaoInicial.iniFluidoP`` (without a flash
  table) and the inlet pressure condition ``configuracaoInicial.condicaoPressao.indFluido``;
* the complementary fluid: sources with a complementary share (``fonteLiquido.beta``,
  ``fonteMassa.vazaoMassC``, ``fonteGas.vazaoFluidoComplementar``, ``fontePressao.beta``),
  ``valvula.massLiqC``, and an injector whose ``CondicaoContPocInjec.tipoFluido`` is 0;
* the gas fluid: the service line (``configuracaoInicial.linhaGas``) and ``fonteGas`` with ``seco``.

Keys ending in ``_reserva`` are ignored by the engine, so they are left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import jsonpointer as jp
from .model import as_dict, as_list, config, finite, is_active, is_injector, is_obj

PRODUCTION = "fluidosProducao"
COMPLEMENTARY = "fluidoComplementar"
GAS = "fluidoGas"
KINDS = (PRODUCTION, COMPLEMENTARY, GAS)
CONFIG = "configuracaoInicial"

# The fluid options of configuracaoInicial, in the form's order: the PVT file first.
OPTIONS = ("pvtsimArq", "modeloFluidoTabelaFlash", "modeloFluidoComposicional", "compArq", "modeloTabelaDinamica",
           "iniFluidoP", "tipoFluido", "tabP", "tabG", "modeloCp", "modeloJTL", "latente", "condlatente", "trackRgo",
           "trackDensidadeGas", "correcaoDenGasLivreBlackOil", "tabelaRSPB", "propFluido", "transferenciaMassa",
           "SalinidadeFluido")
FILE_OPTIONS = frozenset({"pvtsimArq", "compArq"})
REFERENCE_KEYS = ("indiFluidoPro", "indFluidoPro")
# list key -> the key holding its complementary share (it counts when not zero somewhere)
_COMPLEMENTARY_SHARES = (("fonteLiquido", "beta"), ("fonteMassa", "vazaoMassC"),
                         ("fonteGas", "vazaoFluidoComplementar"), ("fontePressao", "beta"), ("valvula", "massLiqC"))


@dataclass(frozen=True)
class Fluid:
    kind: str  # PRODUCTION, COMPLEMENTARY or GAS
    pointer: str
    id: Any  # the production fluid's id (None for the single objects)
    label: str  # its rotulo, if any
    active: bool
    value: dict[str, Any]


@dataclass(frozen=True)
class Use:
    kind: str  # the kind of fluid used
    fluid: str | None  # pointer of the fluid used; None when no fluid has the id (dangling)
    ref: Any  # the id written (production fluids), else None
    owner: str  # pointer of the object that uses it
    key: str  # pointer of the key that says so
    active: bool  # the object is active (an inactive one is listed, greyed)
    note: str = ""  # i18n key of a remark ("fluids.note.position", …)


def fluids(doc: Any) -> list[Fluid]:
    """The fluid objects of the model, production fluids first."""
    if not is_obj(doc):
        return []
    out = []
    for i, item in enumerate(as_list(doc.get(PRODUCTION))):
        if is_obj(item):
            out.append(Fluid(PRODUCTION, jp.join([PRODUCTION, i]), item.get("id"), _label(item), is_active(item), item))
    for kind in (COMPLEMENTARY, GAS):
        item = doc.get(kind)
        if is_obj(item):
            out.append(Fluid(kind, jp.join([kind]), item.get("id"), _label(item), is_active(item), item))
    return out


def _label(item: dict[str, Any]) -> str:
    r = item.get("rotulo")
    return r.strip() if isinstance(r, str) else ""


def _same_id(a: Any, b: Any) -> bool:
    return finite(a) and finite(b) and float(a) == float(b)


def _positive(v: Any) -> bool:
    """A share that is not zero somewhere (a number, or a schedule's list of numbers)."""
    values = v if isinstance(v, list) else [v]
    return any(finite(x) and x > 0 for x in values)


def _items(doc: dict[str, Any], key: str) -> list[tuple[str, dict[str, Any]]]:
    value = doc.get(key)
    if isinstance(value, list):
        return [(jp.join([key, i]), item) for i, item in enumerate(value) if is_obj(item)]
    return [(jp.join([key]), value)] if is_obj(value) else []


def uses(doc: Any) -> list[Use]:
    """Where the model uses its fluids, in the order of the model's keys."""
    if not is_obj(doc):
        return []
    production = [f for f in fluids(doc) if f.kind == PRODUCTION]

    def by_id(ref: Any) -> str | None:
        return next((f.pointer for f in production if _same_id(f.id, ref)), None)

    out: list[Use] = []
    cfg = config(doc)
    cfg_ptr = jp.join([CONFIG])
    flash = cfg.get("modeloFluidoTabelaFlash") is True
    if "iniFluidoP" in cfg and not flash:
        ref = cfg["iniFluidoP"]
        target = by_id(ref)
        note = ""
        if target is None and finite(ref) and 0 <= int(ref) < len(production):  # the engine's fallback
            target, note = production[int(ref)].pointer, "fluids.note.position"
        out.append(Use(PRODUCTION, target, ref, cfg_ptr, jp.join([CONFIG, "iniFluidoP"]), True,
                       note or ("" if cfg.get("condicaoInicial") == 0 else "fluids.note.initialFill")))
    pressure = as_dict(cfg.get("condicaoPressao"))
    if finite(pressure.get("indFluido")) and pressure["indFluido"] >= 0:
        ref = pressure["indFluido"]
        out.append(Use(PRODUCTION, by_id(ref), ref, jp.join([CONFIG, "condicaoPressao"]),
                       jp.join([CONFIG, "condicaoPressao", "indFluido"]), is_active(pressure)))
    if cfg.get("linhaGas") is True and not is_injector(doc):
        out.append(Use(GAS, _single(doc, GAS), None, cfg_ptr, jp.join([CONFIG, "linhaGas"]), True))
    shares = dict(_COMPLEMENTARY_SHARES)
    for key in doc:
        if key.endswith("_reserva") or key in KINDS or key == CONFIG:
            continue
        for owner, item in _items(doc, key):
            active = is_active(item)
            dry = key == "fonteGas" and item.get("seco") is True
            if key == "fonteGas" and dry:
                out.append(Use(GAS, _single(doc, GAS), None, owner, jp.child(owner, "seco"), active))
            ref_key = next((k for k in REFERENCE_KEYS if k in item), None)
            wanted = not dry and not (key == "fontePressao" and item.get("tipoFluido") == 1)
            if ref_key is not None and wanted:
                ref = item[ref_key]
                out.append(Use(PRODUCTION, by_id(ref), ref, owner, jp.child(owner, ref_key), active))
            share = shares.get(key)
            if share is not None and _positive(item.get(share)) and not dry:
                out.append(Use(COMPLEMENTARY, _single(doc, COMPLEMENTARY), None, owner, jp.child(owner, share), active))
            if key == "CondicaoContPocInjec" and is_injector(doc) and item.get("tipoFluido", 0) == 0:
                out.append(Use(COMPLEMENTARY, _single(doc, COMPLEMENTARY), None, owner,
                               jp.child(owner, "tipoFluido"), active))
    return out


def _single(doc: dict[str, Any], kind: str) -> str | None:
    return jp.join([kind]) if is_obj(doc.get(kind)) else None


def use_count(all_uses: list[Use], fluid: Fluid) -> int:
    """Active uses of ``fluid``."""
    return sum(1 for u in all_uses if u.fluid == fluid.pointer and u.active)


def next_id(doc: Any) -> int:
    """An id no production fluid has yet."""
    ids = [int(f.id) for f in fluids(doc) if f.kind == PRODUCTION and finite(f.id)]
    return max(ids, default=-1) + 1
