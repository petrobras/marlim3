"""Árvore: a domain icon for each top-level key of the model (PT and EN schemas)."""

from __future__ import annotations

from PySide6.QtGui import QIcon

from . import icons
from .theme import tokens

_GROUPS = {
    "configuracoes": ("sistema", "configuracaoInicial", "correcao", "tela", "detalheCelulaUnitaria",
                      "system", "initialConfig", "correction", "screenConfig"),
    "fluidos": ("tabela", "fluidoGas", "fluidosProducao", "fluidoComplementar", "parafina",
                "compTable", "gasFluid", "productionFluid", "complementaryFluid", "wax"),
    "materiais": ("material",),
    "secoesTransversais": ("secaoTransversal", "crossSection"),
    "tempo": ("tempo", "time"),
    "dutos": ("dutosProducao", "dutosServico", "productionPipe", "servicePipe"),
    "condicoesContorno": ("ipr", "fonteLiquido", "fonteMassa", "fonteGas", "fontePoroRadial", "fontePoro2D",
                          "fonteCalor", "fontePressao", "CondicaoContPocInjec", "separador",
                          "liquidSource", "massSource", "gasSource", "porousRadialSource", "porous2DSource",
                          "pressureSource", "injectionWellBC", "separator"),
    "acessorios": ("valvula", "fonteGasLift", "bcs", "multibcs", "bombaVolumetrica", "deltaPressao", "master1",
                   "master2", "pig", "gasInj", "chokeSup", "chokeInj",
                   "valve", "gasLiftSource", "esp", "volumetricPump", "pressureDrop", "masterValve",
                   "masterValve2", "surfaceChoke", "injectionChoke"),
    "saida": ("perfilProducao", "perfilServico", "tendP", "tendS", "perfisTransP", "perfisTransS", "tendTransP",
              "tendTransS", "productionProfile", "serviceProfile", "productionTrend", "serviceTrend",
              "crossProductionProfile", "crossServiceProfile", "crossProductionTrend", "crossServiceTrend"),
    "analiseSurgencia": ("intermitenciaSevera", "severeSlugging"),
}
ICON_FOR_KEY = {key: name for name, keys in _GROUPS.items() for key in keys}

_cache: dict[tuple[str, str], QIcon] = {}


def icon_for(key: str) -> QIcon | None:
    """Themed icon for a top-level key, or ``None`` for keys without a group."""
    name = ICON_FOR_KEY.get(key)
    if name is None:
        return None
    t = tokens()
    cache_key = (name, t.name)
    if cache_key not in _cache:
        _cache[cache_key] = icons.icon(name, color=t.muted, active=t.text, knockout=t.surface)
    return _cache[cache_key]
