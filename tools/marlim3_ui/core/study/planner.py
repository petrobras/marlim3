"""Case generator planning: combinations of the columns, numeric sequences, key/value matching, the plan."""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from typing import Any
from collections.abc import Iterator

from .. import jsonpointer as jp
from ..presentation import format_cell
from .config import (
    MODES, PREVIEW_PAGE, SEQUENCE_LIMIT, StudyConfig, StudyError, _MAX_SAFE, _assign, _json_issue, category,
    deep_equal, lookup, stem,
)
from .naming import NameRegistry, format_name, key_name, validate_template


# ---------------------------------------------------------------- combinations


def build_blocks(config: StudyConfig) -> list[list[int]]:
    if config.mode not in MODES:
        raise StudyError("Modo de estudo desconhecido.")
    if not config.columns:
        raise StudyError("Adicione ao menos uma chave.")
    blocks: list[list[int]] = []
    for i, c in enumerate(config.columns):
        if not c.values:
            raise StudyError(f"Coluna {i + 1}: sem valores.")
        grouped = i > 0 and (config.mode == "grouped" or (config.mode == "mixed" and c.relation == "grouped"))
        if grouped:
            blocks[-1].append(i)
        else:
            blocks.append([i])
    for b in blocks:
        sizes = {len(config.columns[i].values) for i in b}
        if len(sizes) > 1:
            names = ", ".join(str(i + 1) for i in b)
            raise StudyError(f"Colunas agrupadas ({names}) com quantidades diferentes de valores.")
    return blocks


def total(blocks: list[list[int]], config: StudyConfig) -> int:
    n = 1
    for b in blocks:
        n *= len(config.columns[b[0]].values)  # Python int: no float overflow
    return n


def indices_at(blocks: list[list[int]], config: StudyConfig, ordinal: int) -> list[int]:
    """Value index of every column for a 0-based ordinal; the last block varies fastest."""
    out = [0] * len(config.columns)
    rest = ordinal
    for b in reversed(blocks):
        size = len(config.columns[b[0]].values)
        rest, idx = divmod(rest, size)
        for i in b:
            out[i] = idx
    return out


# ---------------------------------------------------------------- sequences


def parse_number(text: str | float | int | None) -> float | None:
    if text is None:
        return None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    t = str(text).strip()
    if not t:
        return None
    if re.fullmatch(r"[+-]?\d+,\d+(?:[eE][+-]?\d+)?", t):
        t = t.replace(",", ".")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", t):
        raise StudyError(f"número inválido: {text}")
    return float(t)


def _clean(value: float, scale: float) -> float:
    if value == int(value) and abs(value) <= _MAX_SAFE:
        return float(int(value))
    magnitude = max(abs(scale), abs(value))
    if not magnitude:
        return value
    digits = min(100, max(0, 14 - math.floor(math.log10(magnitude))))
    rounded = round(value, digits)
    tol = 64 * 2.220446049250313e-16 * magnitude
    result = rounded if abs(rounded - value) <= tol else value
    return 0.0 if result == 0 else result


def as_number(v: float) -> int | float:
    return int(v) if v == int(v) and abs(v) <= _MAX_SAFE else v


def solve_sequence(start: Any = None, end: Any = None, count: Any = None,
                   step: Any = None) -> tuple[list[int | float], str, float]:
    """Compute the missing one of start/end/count/step; returns (values, computed field, computed value)."""
    labels = {"start": "Inicial", "end": "Final", "count": "Quantidade", "step": "Passo"}
    given: dict[str, float] = {}
    for name, raw in (("start", start), ("end", end), ("count", count), ("step", step)):
        try:
            v = parse_number(raw)
        except StudyError:
            raise StudyError(f"{labels[name]}: número inválido.") from None
        if v is None:
            continue
        if not math.isfinite(v):
            raise StudyError(f"{labels[name]}: número não finito.")
        if v == int(v) and abs(v) > _MAX_SAFE:
            raise StudyError(f"{labels[name]}: inteiro fora da faixa segura.")
        given[name] = v
    missing = [f for f in ("start", "end", "count", "step") if f not in given]
    if len(missing) != 1:
        raise StudyError("Informe exatamente 3 dos 4 campos (Inicial, Final, Quantidade, Passo).")
    fld = missing[0]
    if "count" in given:
        if given["count"] != int(given["count"]):
            raise StudyError("Quantidade deve ser inteira.")
        if not 1 <= given["count"] <= SEQUENCE_LIMIT:
            raise StudyError(f"Quantidade deve estar entre 1 e {SEQUENCE_LIMIT}.")
    # the missing field is NaN until its branch below computes it
    s, e, n, st = (given.get(k, math.nan) for k in ("start", "end", "count", "step"))
    if fld == "count":
        if st == 0:
            raise StudyError("Passo zero não permite calcular a quantidade.")
        intervals = (e - s) / st
        if not math.isfinite(intervals):
            raise StudyError("Passo pequeno demais para distinguir os valores.")
        r = round(intervals)
        if intervals < 0 and r != 0:
            raise StudyError("Direção incoerente: o sinal do passo não leva do inicial ao final.")
        if abs(intervals - r) > 1e-9 * max(1, abs(intervals)):
            raise StudyError("O passo não alcança exatamente o valor final.")
        if r + 1 > SEQUENCE_LIMIT:
            raise StudyError(f"A sequência teria mais de {SEQUENCE_LIMIT} valores.")
        n = r + 1
        computed = float(n)
    elif fld == "step":
        n = int(n)
        if n == 1:
            if s != e:
                raise StudyError("Com um único valor, Inicial e Final devem ser iguais.")
            st = 0.0
        else:
            st = (e - s) / (n - 1)
        computed = _clean(st, max(abs(s), abs(e)))
    elif fld == "start":
        n = int(n)
        s = _clean(e - (n - 1) * st, max(abs(e), abs((n - 1) * st)))
        computed = s
    else:
        n = int(n)
        e = _clean(s + (n - 1) * st, max(abs(s), abs((n - 1) * st)))
        computed = e
    n = int(n)
    scale = max(abs(s), abs(e))
    values: list[float] = []
    for i in range(n):
        if i == 0:
            v = s
        elif i == n - 1:
            v = e
        else:
            v = _clean(s + i * st, max(scale, abs(i * st)))
        if not math.isfinite(v):
            raise StudyError("A sequência produz números não finitos.")
        if v == int(v) and abs(v) > _MAX_SAFE:
            raise StudyError("A sequência produz inteiros fora da faixa segura.")
        if i > 0 and st != 0 and (v == values[-1] or (v - values[-1]) * st < 0):
            raise StudyError("Passo pequeno demais para distinguir os valores.")
        values.append(v)
    return [as_number(v) for v in values], fld, computed


# ---------------------------------------------------------------- matching


def find_matches(base: Any, key_filter: str, value_json: str | Any) -> list[str]:
    """Pointers in the base whose key contains ``key_filter`` (case-insensitive) and value equals the JSON."""
    flt = (key_filter or "").strip().lower()
    if not flt:
        raise StudyError("Informe parte do nome da chave a pesquisar.")
    if isinstance(value_json, str):
        try:
            value = json.loads(value_json)
        except ValueError:
            raise StudyError("Valor a localizar deve ser JSON válido (texto entre aspas).") from None
    else:
        value = value_json
    out: list[str] = []

    def visit(node: Any, ptr: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                p = jp.child(ptr, k)
                if flt in k.lower() and deep_equal(v, value):
                    out.append(p)
                visit(v, p)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                visit(v, jp.child(ptr, i))

    visit(base, "")
    return out


def check_targets(config: StudyConfig, base: Any) -> list[list[str]]:
    """Resolve and validate every column's targets against the base."""
    resolved: list[list[str]] = []
    for i, c in enumerate(config.columns, 1):
        if c.match is not None:
            if not c.targets:
                raise StudyError(f"Coluna {i}: nenhum alvo selecionado para {c.match.key} = {json.dumps(c.match.value)}.")
            for t in c.targets:
                ok, v = lookup(base, t)
                if not ok or not deep_equal(v, c.match.value):
                    raise StudyError(f"Coluna {i}: o alvo {t} não tem mais o valor procurado no caso base.")
        targets = c.effective_targets()
        if not targets:
            raise StudyError(f"Coluna {i}: informe o caminho da chave.")
        for t in targets:
            if t == "":
                raise StudyError(f"Coluna {i}: a raiz não pode ser alterada.")
            ok, current = lookup(base, t)
            if not ok:
                ok_parent, parent = lookup(base, jp.parent(t) or "")
                if not ok_parent or not isinstance(parent, dict):
                    raise StudyError(f"Coluna {i}: caminho inexistente no caso base: {t}.")
                continue
            for v in c.values:
                if category(v) != category(current) and current is not None:
                    raise StudyError(
                        f"Coluna {i}: valor {format_cell(v)!s} incompatível com {t} ({category(current)}).")
        resolved.append(targets)
    flat = [(i, t) for i, ts in enumerate(resolved) for t in ts]
    for a in range(len(flat)):
        for b in range(a + 1, len(flat)):
            (ia, ta), (ib, tb) = flat[a], flat[b]
            if ta == tb or jp.is_ancestor(ta, tb) or jp.is_ancestor(tb, ta):
                if ia == ib and ta == tb:
                    continue
                raise StudyError(f"Alvos sobrepostos entre as colunas {ia + 1} e {ib + 1}: {ta} e {tb}.")
    return resolved


def apply_case(base: Any, targets: list[list[str]], config: StudyConfig, indices: list[int]) -> Any:
    doc = copy.deepcopy(base)
    for col, ts, idx in zip(config.columns, targets, indices):
        for t in ts:
            _assign(doc, t, copy.deepcopy(col.values[idx]))
    return doc


# ---------------------------------------------------------------- plan


@dataclass
class PlannedCase:
    ordinal: int
    name: str
    indices: list[int]
    values: list[Any]


@dataclass
class StudyPlan:
    config: StudyConfig
    base_name: str
    blocks: list[list[int]]
    total: int
    targets: list[list[str]]
    keys: list[str]
    tokens: list[tuple[str, Any]]

    def case(self, ordinal: int) -> PlannedCase:
        idx = indices_at(self.blocks, self.config, ordinal)
        values = [c.values[i] for c, i in zip(self.config.columns, idx)]
        name = format_name(self.tokens, ordinal, self.total, stem(self.base_name), self.keys, values)
        return PlannedCase(ordinal, name, idx, values)

    def page(self, start: int, count: int = PREVIEW_PAGE) -> list[PlannedCase]:
        """Cases of one preview page; names on the page are checked for repetition."""
        reg = NameRegistry()
        out = []
        for o in range(start, min(self.total, start + count)):
            c = self.case(o)
            reg.add(c.name, o)
            out.append(c)
        return out

    def iterate(self) -> Iterator[PlannedCase]:
        for o in range(self.total):
            yield self.case(o)


def plan(config: StudyConfig, base: Any, base_name: str) -> StudyPlan:
    """Single planning function shared by preview and generation."""
    if not isinstance(base, dict):
        raise StudyError("O caso base precisa ser um objeto JSON válido.")
    issue = _json_issue(base)
    if issue:
        raise StudyError(f"Caso base: {issue}.")
    blocks = build_blocks(config)
    targets = check_targets(config, base)
    tokens = validate_template(config.nameTemplate, len(config.columns))
    keys = [key_name(t) for t in targets]
    return StudyPlan(config, base_name, blocks, total(blocks, config), targets, keys, tokens)
