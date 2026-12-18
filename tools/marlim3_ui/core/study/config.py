"""Case generator configuration: the data, JSON pointers into the base model, configuration files, column values."""

from __future__ import annotations

import copy
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import jsonpointer as jp
from ..presentation import CellError, parse_cell


MODES = ("combination", "grouped", "mixed")
RELATIONS = ("combination", "grouped")
SEQUENCE_LIMIT = 100_000
PREVIEW_PAGE = 100
MAX_NAME = 200
MANIFEST = "study-manifest.json"
NAME_SYNTAX = "Sintaxe: %n: número sequencial; %k1: chave da coluna 1; %v1: valor da coluna 1; %b: nome base."
DEPENDENCY_KEYS = frozenset({"pvtsimArq", "SnapShotArq", "arquivoAP", "arquivoPvtsim", "arquivoWax", "arquivo"})
_RESERVED_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_MAX_SAFE = 2**53 - 1

_MODE_ALIASES = {
    "combination": "combination", "combinacao": "combination", "combinação": "combination", "combine": "combination",
    "product": "combination", "cartesian": "combination",
    "grouped": "grouped", "group": "grouped", "agrupado": "grouped", "agrupar": "grouped", "zip": "grouped",
    "mixed": "mixed", "misto": "mixed", "mixto": "mixed",
}
_RELATION_ALIASES = {
    "combination": "combination", "combinar": "combination", "combine": "combination", "combinacao": "combination",
    "combinação": "combination", "grouped": "grouped", "agrupar": "grouped", "group": "grouped", "agrupado": "grouped",
}


class StudyError(ValueError):
    pass


# ---------------------------------------------------------------- data


@dataclass
class Match:
    key: str
    value: Any


@dataclass
class StudyColumn:
    path: str
    values: list[Any]
    relation: str = "combination"
    match: Match | None = None
    targets: list[str] | None = None

    def effective_targets(self) -> list[str]:
        if self.match is not None:
            return list(self.targets or [])
        return [self.path] if self.path else []


@dataclass
class StudyConfig:
    directory: str = ""
    mode: str = "combination"
    nameTemplate: str = ""
    columns: list[StudyColumn] = field(default_factory=list)
    version: int = 1


# ---------------------------------------------------------------- pointers


def normalize_path(path: str) -> str | None:
    """JSON Pointer from a pointer or a legacy ``\\``-separated path; ``None`` if invalid."""
    p = (path or "").strip()
    if not p:
        return ""
    if p.startswith("/"):
        return p
    if "\\" in p:
        parts = [t for t in p.split("\\") if t != ""]
        return jp.join(parts) if parts else None
    return jp.join([p])


def lookup(doc: Any, pointer: str) -> tuple[bool, Any]:
    node = doc
    for token in jp.split(pointer):
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and (idx := jp.array_index(token)) is not None and idx < len(node):
            node = node[idx]
        else:
            return False, None
    return True, node


def _index(token: str) -> int:
    idx = jp.array_index(token)
    if idx is None:
        raise ValueError(f"not an array index: {token!r}")
    return idx


def _assign(doc: Any, pointer: str, value: Any) -> None:
    tokens = jp.split(pointer)
    node = doc
    for token in tokens[:-1]:
        node = node[_index(token)] if isinstance(node, list) else node[token]
    last = tokens[-1]
    if isinstance(node, list):
        node[_index(last)] = value
    else:
        node[last] = value


def category(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def deep_equal(a: Any, b: Any) -> bool:
    """JSON equality: lists ordered, objects by keys/values, ``10`` ≠ ``"10"``, ``true`` ≠ ``1``."""
    if category(a) != category(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(deep_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(deep_equal(a[k], b[k]) for k in a)
    return bool(a == b)


def _json_issue(value: Any) -> str | None:
    if isinstance(value, float) and not math.isfinite(value):
        return "número não finito"
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > _MAX_SAFE:
        return "inteiro fora da faixa segura"
    if isinstance(value, list):
        return next((i for i in map(_json_issue, value) if i), None)
    if isinstance(value, dict):
        return next((i for i in map(_json_issue, value.values()) if i), None)
    return None


# ---------------------------------------------------------------- configuration files


def _pick(obj: dict[str, Any], keys: list[str]) -> tuple[bool, Any]:
    for k in keys:
        if k in obj:
            return True, obj[k]
    return False, None


def _alias(table: dict[str, Any], value: Any) -> str | None:
    return table.get(str(value).strip().lower()) if isinstance(value, str) else None


def normalize_config(data: Any) -> StudyConfig:
    """Accept current and older study files (no version/template/relation, ``\\`` paths, PT aliases)."""
    if not isinstance(data, dict):
        raise StudyError("Configuração de estudo inválida: esperado um objeto JSON.")
    if data.get("version") not in (None, 0, 1, "1"):
        raise StudyError(f"Versão de configuração de estudo não suportada: {data.get('version')}.")
    found, directory = _pick(data, ["directory", "diretorio", "diretório", "outputDirectory"])
    if found and not isinstance(directory, str):
        raise StudyError("Diretório inválido na configuração.")
    found_mode, mode_raw = _pick(data, ["mode", "modo", "method", "metodo", "método"])
    mode = _alias(_MODE_ALIASES, mode_raw) if found_mode else "combination"
    if not mode:
        raise StudyError(f"Modo de estudo desconhecido: {mode_raw}.")
    found_t, template = _pick(data, ["nameTemplate", "template", "nomeCasos", "caseName"])
    if found_t and template is not None and not isinstance(template, str):
        raise StudyError("Nome dos casos inválido na configuração.")
    _f, cols = _pick(data, ["columns", "colunas"])
    if not isinstance(cols, list):
        raise StudyError("Configuração de estudo sem lista de colunas.")
    columns = []
    for i, raw in enumerate(cols, 1):
        try:
            columns.append(_normalize_column(raw))
        except StudyError as e:
            raise StudyError(f"Coluna {i}: {e}") from None
    return StudyConfig(directory or "", mode, template if isinstance(template, str) else "", columns)


def _normalize_column(raw: Any) -> StudyColumn:
    if not isinstance(raw, dict):
        raise StudyError("coluna inválida.")
    found_p, path = _pick(raw, ["path", "key", "chave", "caminho", "pointer"])
    if found_p and not isinstance(path, str):
        raise StudyError("caminho inválido.")
    _f, values = _pick(raw, ["values", "valores"])
    if not isinstance(values, list):
        raise StudyError("lista de valores ausente.")
    issue = _json_issue(values)
    if issue:
        raise StudyError(issue)
    found_r, rel = _pick(raw, ["relation", "relacao", "relação"])
    relation = _alias(_RELATION_ALIASES, rel) if found_r else "combination"
    if not relation:
        raise StudyError(f"relação desconhecida: {rel}.")
    col = StudyColumn("", copy.deepcopy(values), relation)
    found_m, m = _pick(raw, ["match", "correspondencia", "correspondência"])
    if found_m and m is not None:
        if not isinstance(m, dict) or not isinstance(m.get("key"), str) or "value" not in m:
            raise StudyError("critério de chave/valor inválido.")
        col.match = Match(m["key"], copy.deepcopy(m["value"]))
    found_t, targets = _pick(raw, ["targets", "alvos"])
    if found_t and targets is not None:
        if not isinstance(targets, list) or any(not isinstance(t, str) for t in targets):
            raise StudyError("lista de alvos inválida.")
        if col.match is None:
            raise StudyError("alvos múltiplos exigem critério de chave/valor.")
        col.targets = []
        for t in targets:
            p = normalize_path(t)
            if not p:
                raise StudyError(f"alvo inválido: {t}")
            if p not in col.targets:
                col.targets.append(p)
    p = normalize_path(path) if found_p and path.strip() else ""
    if p is None:
        raise StudyError(f"caminho inválido: {path}")
    col.path = p or (col.targets[0] if col.targets else "")
    return col


def config_to_json(config: StudyConfig) -> dict[str, Any]:
    """Canonical version-1 JSON: the computed values, never the sequence form fields."""
    cols = []
    for c in config.columns:
        out: dict[str, Any] = {"path": c.path, "values": copy.deepcopy(c.values), "relation": c.relation}
        if c.match is not None:
            out["match"] = {"key": c.match.key, "value": copy.deepcopy(c.match.value)}
            out["targets"] = list(c.targets or [])
        cols.append(out)
    return {"version": 1, "directory": config.directory, "mode": config.mode,
            "nameTemplate": config.nameTemplate, "columns": cols}


def stem(base_name: str) -> str:
    return re.sub(r"\.[^.\\/]*$", "", Path(base_name).name)


def default_directory(base_name: str) -> str:
    return f"estudo_{stem(base_name)}"


def config_file(base_path: Path, directory: str) -> Path:
    """``<base folder>/<last folder of directory>.json`` (``estudos/rodada1`` → ``rodada1.json``)."""
    d = (directory or default_directory(base_path.name)).replace("\\", "/").rstrip("/")
    name = d.split("/")[-1] or default_directory(base_path.name)
    target = base_path.parent / f"{name}.json"
    if os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(base_path)):
        raise StudyError("A configuração do estudo não pode substituir o caso base.")
    return target


def is_study_config(path: Path) -> bool:
    """True when ``path`` holds a study configuration written by this tool (safe to replace)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("columns"), list) and "nameTemplate" in data


def save_config(config: StudyConfig, base_path: Path) -> Path:
    target = Path(os.path.realpath(config_file(Path(base_path), config.directory)))  # links are written through
    if target.exists() and not is_study_config(target):  # a model, a dependency (AP table…): never replaced
        raise StudyError(f"{target} já existe e não é uma configuração de estudo; escolha outro nome de "
                         "diretório para o estudo.")
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.write_text(json.dumps(config_to_json(config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_config(path: Path) -> StudyConfig:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise StudyError(f"{path}: {e}") from None
    return normalize_config(data)


def output_directory(base_path: Path, directory: str) -> Path:
    d = Path((directory or default_directory(Path(base_path).name)).strip())
    return d if d.is_absolute() else Path(base_path).parent / d


# ---------------------------------------------------------------- column values (grid cells)


def column_values(cells: list[str], previous: Any = ..., schema: dict[str, Any] | None = None) -> list[Any]:
    """Interpret one grid column: trailing blanks are omitted, an inner blank is an error."""
    texts = list(cells)
    while texts and not texts[-1].strip():
        texts.pop()
    values = []
    for i, t in enumerate(texts, 1):
        if not t.strip() and category(previous) not in ("array", "string"):
            raise StudyError(f"linha {i}: célula vazia não interpretável.")
        try:
            values.append(parse_cell(t, previous, schema))
        except CellError as e:
            raise StudyError(f"linha {i}: {e}") from None
    return values
