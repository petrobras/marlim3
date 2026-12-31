"""The two choices shown in the command bar for the open model: the simulation regime and the fluid model.

* **Regime**: ``configuracaoInicial.transiente`` (true: Transiente, false or missing: Permanente).
  The engine reads ``/tempo`` only in a transient run (``Leitura.cpp``: ``tempoFinal`` is required,
  ``tempos`` / ``dtmax`` give the time-step table), so choosing Transiente adds a minimal ``tempo``
  when the model has none. Going back to Permanente leaves ``tempo`` where it is (ignored then).
* **Fluid**: ``configuracaoInicial.modeloFluidoTabelaFlash`` and ``modeloFluidoComposicional``. The
  engine looks at the table flag first, then the compositional one; neither means black oil. A
  choice writes both flags, so the model says plainly what it is.

``*_changes`` give the (JSON pointer, value) pairs to write; an empty list when nothing changes.
Injector models (``sistema: INJETOR``) choose their fluid in ``CondicaoContPocInjec`` instead.
"""

from __future__ import annotations

import copy
from typing import Any

from . import jsonpointer as jp
from .model import is_injector, is_obj
from .network import is_network

CONFIG = "configuracaoInicial"
TRANSIENT = "transiente"
TIME = "tempo"
TABLE_FLAG = "modeloFluidoTabelaFlash"
COMPOSITIONAL_FLAG = "modeloFluidoComposicional"

REGIMES = ("transient", "steady")
FLUIDS = ("blackoil", "table", "compositional")
FLAGS = {"blackoil": (False, False), "table": (True, False), "compositional": (False, True)}  # table, comp.
# What a transient model needs at least: one hour, a one-second step from the start.
DEFAULT_TIME: dict[str, Any] = {"tempoFinal": 3600, "tempos": [0], "dtmax": [1]}


def _config(doc: Any) -> dict[str, Any] | None:
    cfg = doc.get(CONFIG) if is_obj(doc) else None
    return cfg if is_obj(cfg) else None


def regime(doc: Any) -> str | None:
    """``"transient"`` or ``"steady"``; ``None`` for anything that is not a model object, or a network."""
    if not is_obj(doc) or is_network(doc):
        return None
    cfg = _config(doc) or {}
    return "transient" if cfg.get(TRANSIENT) is True else "steady"


def fluid(doc: Any) -> str | None:
    """``"table"``, ``"compositional"`` or ``"blackoil"`` as the engine reads the flags; ``None`` for an
    injector, a network or anything that is not a model object."""
    if not is_obj(doc) or is_injector(doc) or is_network(doc):
        return None
    cfg = _config(doc) or {}
    if cfg.get(TABLE_FLAG) is True:
        return "table"
    if cfg.get(COMPOSITIONAL_FLAG) is True:
        return "compositional"
    return "blackoil"


def _set_config(doc: dict[str, Any], values: dict[str, Any]) -> list[tuple[str, Any]]:
    cfg = _config(doc)
    if cfg is None:  # no configuracaoInicial yet: the object with those keys
        return [(jp.join([CONFIG]), dict(values))]
    return [(jp.join([CONFIG, k]), v) for k, v in values.items() if cfg.get(k) is not v]


def regime_changes(doc: Any, wanted: str) -> list[tuple[str, Any]]:
    if wanted not in REGIMES or not is_obj(doc):
        raise ValueError(wanted)
    out = _set_config(doc, {TRANSIENT: wanted == "transient"})
    if wanted == "transient" and not is_obj(doc.get(TIME)):
        out.append((jp.join([TIME]), copy.deepcopy(DEFAULT_TIME)))
    return out


def fluid_changes(doc: Any, wanted: str) -> list[tuple[str, Any]]:
    if wanted not in FLUIDS or not is_obj(doc):
        raise ValueError(wanted)
    table, comp = FLAGS[wanted]
    return _set_config(doc, {TABLE_FLAG: table, COMPOSITIONAL_FLAG: comp})
