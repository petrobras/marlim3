"""Canonical input schema: contextual help and scoped validation.

The schema is a local packaged resource (draft-07, inline ``properties`` and
``items``, a custom ``unit`` keyword). Validation never coerces, inserts
defaults or removes fields: it only reports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from . import jsonpointer as jp
from .jsondoc import Issue
from .presentation import format_cell

_MISSING = object()


def _draft7() -> Any:
    """``jsonschema``'s draft-07 validator class, imported when a model is first validated rather than at the
    start, before the splash screen (with what it imports, a twentieth of a second, most of a second on a
    first start on Windows). ``None`` without the package: a declared dependency, but help must work without it."""
    try:
        from jsonschema import Draft7Validator
    except ImportError:  # pragma: no cover - exercised only in broken installs
        return None
    return Draft7Validator


# Units the engine's schemas have wrong, or leave out: the ones the engine reads. The gas-lift valve's calibration
# is in kgf/cm2 (gauge, shown as any pressure) and in °C (SisProd.cpp), while the schemas say psi and degF; the
# others have none, though a like object's same key does (``dt`` of ``tendP`` for the other trends), or though the
# description says it. ``*``: the items of a list. They go into the schema when it is loaded, so the help, the
# tables and the conversions agree. Remove an entry once the schemas have it (tests/test_unit_system.py notices).
UNIT_FIXES: dict[str, str] = {
    "/fonteGasLift/*/pressaoCalibracao": "kgf/cm2", "/fonteGasLift/*/temperaturaCalibracao": "degC",
    "/secaoTransversal/*/diametroExterno": "m", "/secaoTransversal/*/diametroInterno": "m",
    "/fluidosProducao/*/tempOleoMorto/*": "degC", "/fluidosProducao/*/viscOleoMorto/*": "cP",
    "/master2/tempo/*": "s", "/tempo/tempoSegrega/*": "s", "/parafina/TIACusuario": "degC",
    "/tendS/*/comprimentoMedido": "m", "/tendS/*/dt": "s",
    "/tendTransP/*/comprimentoMedido": "m", "/tendTransP/*/dt": "s",
    "/tendTransS/*/comprimentoMedido": "m", "/tendTransS/*/dt": "s",
    "/bcs/*/eficiencia/*": "%", "/bcs/*/EficienciaMotor": "%",
    "/deltaPressao/*/eficLiq": "%", "/deltaPressao/*/eficGas": "%",
    # the same in the English schema
    "/gasLiftSource/*/calibrationPressure": "kgf/cm2", "/gasLiftSource/*/calibrationTemperature": "degC",
    "/crossSection/*/outerDiameter": "m", "/crossSection/*/innerDiameter": "m",
    "/productionFluid/*/deadOilTemp/*": "degC", "/productionFluid/*/deadOilVisc/*": "cP",
    "/masterValve2/time/*": "s", "/time/segregationTime/*": "s",
    "/serviceTrend/*/measuredLength": "m", "/serviceTrend/*/dt": "s",
    "/crossProductionTrend/*/measuredLength": "m", "/crossProductionTrend/*/dt": "s",
    "/crossServiceTrend/*/measuredLength": "m", "/crossServiceTrend/*/dt": "s",
    "/esp/*/efficiency/*": "%", "/esp/*/motorEfficiency": "%",
    "/pressureDrop/*/liquidEfficiency": "%", "/pressureDrop/*/gasEfficiency": "%",
}


@dataclass
class PropertyHelp:
    pointer: str
    key: str | None
    type: str | None
    unit: str | None
    has_default: bool
    default: Any
    description: str | None
    enum: list[Any] | None
    known: bool  # the schema describes this path

    @property
    def default_text(self) -> str | None:
        """Default as displayed: ``0``/``false``/lists without outer brackets are kept."""
        return format_cell(self.default) if self.has_default else None


def detect_language(value: Any) -> str:
    """``"en"`` for documents with English keys, else ``"pt"``."""
    if isinstance(value, dict):
        if any(k in value for k in ("system", "initialConfig", "productionPipe", "crossSection", "connection")):
            return "en"
    return "pt"


def fix_node(schema: dict[str, Any], path: str) -> dict[str, Any] | None:
    """The schema node a path of ``UNIT_FIXES`` names; None in the schema of the other language."""
    node: Any = schema
    for token in jp.split(path):
        node = node.get("items") if token == "*" else (node.get("properties") or {}).get(token)
        if not isinstance(node, dict):
            return None
    return node if isinstance(node, dict) else None


class SchemaIndex:
    def __init__(self, schema: dict[str, Any], source: Path | None = None):
        self.schema = schema
        self.source = source
        self._sub_validators: dict[int, Any] = {}

    @classmethod
    def load(cls, path: Path) -> SchemaIndex:
        schema = json.loads(Path(path).read_text(encoding="utf-8"))
        for where, unit in UNIT_FIXES.items():
            node = fix_node(schema, where)
            if node is not None:
                node["unit"] = unit
        return cls(schema, Path(path))

    # ---- navigation

    def subschema(self, pointer: str) -> dict[str, Any] | None:
        node: Any = self.schema
        for token in jp.split(pointer):
            if not isinstance(node, dict):
                return None
            props = node.get("properties")
            items = node.get("items")
            if isinstance(props, dict) and token in props:
                node = props[token]
            elif items is not None and jp.array_index(token) is not None:
                if isinstance(items, list):
                    idx = jp.array_index(token)
                    node = items[idx] if idx is not None and idx < len(items) else node.get("additionalItems")
                else:
                    node = items
            elif isinstance(node.get("additionalProperties"), dict):
                node = node["additionalProperties"]
            else:
                return None
        return node if isinstance(node, dict) else None

    def help(self, pointer: str) -> PropertyHelp:
        sub = self.subschema(pointer)
        tokens = jp.split(pointer)
        key = tokens[-1] if tokens else None
        if sub is None:
            return PropertyHelp(pointer, key, None, None, False, None, None, None, False)
        t = sub.get("type")
        type_text = " | ".join(t) if isinstance(t, list) else t
        default = sub.get("default", _MISSING)
        items = sub.get("items")
        unit = sub.get("unit") or (items.get("unit") if isinstance(items, dict) else None)  # a list's: its items'
        description = sub.get("description")
        enum = sub.get("enum")
        return PropertyHelp(
            pointer=pointer,
            key=key,
            type=type_text,
            unit=unit if isinstance(unit, str) and unit.strip() else None,
            has_default=default is not _MISSING,
            default=None if default is _MISSING else default,
            description=description if isinstance(description, str) and description.strip() else None,
            enum=enum if isinstance(enum, list) else None,
            known=True,
        )

    def property_names(self, pointer: str) -> list[str]:
        sub = self.subschema(pointer)
        props = sub.get("properties") if sub else None
        return list(props) if isinstance(props, dict) else []

    # ---- validation

    @cached_property
    def _validator(self) -> Any:
        """The whole-document validator, built when first used."""
        validator = _draft7()
        return validator(self.schema) if validator is not None else None

    @property
    def can_validate(self) -> bool:
        return self._validator is not None

    def validate(self, value: Any) -> list[Issue]:
        if not self._validator:
            return []
        out = []
        for err in self._validator.iter_errors(value):
            out.append(
                Issue(jp.join(err.absolute_path), err.message, severity="warning", source="schema")
            )
        out.sort(key=lambda i: i.pointer)
        return out

    def violations(self, value: Any) -> list[tuple[tuple[Any, ...], str, str]]:
        """``(key, pointer, message)`` per error; ``key`` ignores the message text.

        oneOf/anyOf/minItems messages quote the whole failing value, so the same
        violation reads differently once a nested value changes: compare keys.
        """
        if not self._validator:
            return []
        out = []
        for err in self._validator.iter_errors(value):
            ptr = jp.join(err.absolute_path)
            out.append(((ptr, err.validator, tuple(str(p) for p in err.schema_path)), ptr, err.message))
        return out

    def validate_at(self, pointer: str, value: Any) -> list[str]:
        """Messages for ``value`` against the subschema at ``pointer`` (empty when unknown)."""
        draft7 = _draft7()
        sub = self.subschema(pointer) if draft7 is not None else None
        if sub is None:
            return []
        validator = self._sub_validators.get(id(sub))
        if validator is None:
            validator = draft7(sub)
            self._sub_validators[id(sub)] = validator
        return sorted(
            f"{jp.display(jp.join(list(jp.split(pointer)) + list(e.absolute_path)))}: {e.message}"
            for e in validator.iter_errors(value)
        )


_CACHE: dict[str, SchemaIndex | None] = {}


def for_language(language: str, network: bool = False) -> SchemaIndex | None:
    """The schema of a branch model, or of a network of them, with the keys of ``language``."""
    from ..resources import schema_file, schema_path

    key = f"network {language}" if network else language
    if key not in _CACHE:
        path = schema_file(f"network.{language}.json") if network else schema_path(language)
        _CACHE[key] = SchemaIndex.load(path) if path else None
    return _CACHE[key]


def for_document(value: Any) -> SchemaIndex | None:
    """The schema that describes ``value``, by its keys."""
    from .network import is_network

    return for_language(detect_language(value), is_network(value))
