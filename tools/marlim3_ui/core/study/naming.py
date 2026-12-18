"""Case generator names: the template tokens (%n, %b, %k1, %v1), safe file names, unique names."""

from __future__ import annotations

import re
from typing import Any

from .. import jsonpointer as jp
from ..presentation import format_cell
from .config import MAX_NAME, StudyError, _RESERVED_CHARS, _WINDOWS_RESERVED


# ---------------------------------------------------------------- names


_TOKEN_RE = re.compile(r"%(?:(n|b|%)|([kv])(\d+))")


def tokenize(template: str) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    pos = 0
    while pos < len(template):
        i = template.find("%", pos)
        if i < 0:
            out.append(("text", template[pos:]))
            break
        if i > pos:
            out.append(("text", template[pos:i]))
        m = _TOKEN_RE.match(template, i)
        if not m:
            raise StudyError(f"Token desconhecido no nome: {template[i:i + 3]!r}.")
        if m.group(1) == "%":
            out.append(("text", "%"))
        elif m.group(1):
            out.append((m.group(1), None))
        else:
            out.append((m.group(2), int(m.group(3))))
        pos = m.end()
    return out


def effective_template(template: str) -> str:
    return template if template.strip() else "%b_%n"


def validate_template(template: str, column_count: int) -> list[tuple[str, Any]]:
    tokens = tokenize(effective_template(template))
    for kind, arg in tokens:
        if kind == "text" and arg is None:
            continue
        if kind == "text":
            if arg != "%" and _RESERVED_CHARS.search(arg):
                raise StudyError(f"Caractere inválido no nome dos casos: {arg!r}.")
        elif kind in ("k", "v") and not 1 <= arg <= column_count:
            raise StudyError(f"Coluna inexistente no nome: %{kind}{arg}.")
    return tokens


def sanitize(text: str) -> str:
    return _RESERVED_CHARS.sub("_", text)


def name_issue(name: str) -> str | None:
    if not name:
        return "nome vazio"
    if len(name) > MAX_NAME:
        return f"nome com mais de {MAX_NAME} caracteres"
    if name[-1] in ". ":
        return "nome termina com ponto ou espaço"
    if name.split(".")[0].upper().rstrip() in _WINDOWS_RESERVED:
        return f"nome reservado do Windows: {name}"
    return None


def key_name(targets: list[str]) -> str:
    names: list[str] = []
    for t in targets:
        tokens = [x for x in jp.split(t) if jp.array_index(x) is None]
        n = tokens[-1] if tokens else ""
        if n and n not in names:
            names.append(n)
    return "-".join(names)


def format_name(tokens: list[tuple[str, Any]], ordinal: int, count: int, base: str,
                keys: list[str], values: list[Any]) -> str:
    width = len(str(count))
    parts = []
    for kind, arg in tokens:
        if kind == "text":
            parts.append(arg)
        elif kind == "n":
            parts.append(str(ordinal + 1).zfill(width))
        elif kind == "b":
            parts.append(sanitize(base))
        elif kind == "k":
            parts.append(sanitize(keys[arg - 1]))
        else:
            value = values[arg - 1]  # a list without the space a cell shows after its commas: 1,2
            text = ",".join(format_cell(v) for v in value) if isinstance(value, list) else format_cell(value)
            parts.append(sanitize(text))
    name = "".join(parts)
    issue = name_issue(name)
    if issue:
        raise StudyError(f"Nome inválido para o caso {ordinal + 1}: {issue}.")
    return name + ".mr3"


class NameRegistry:
    """Incremental, case-insensitive duplicate detection."""

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def add(self, name: str, ordinal: int) -> None:
        k = name.casefold()
        if k in self._seen:
            raise StudyError(
                f"Nome repetido: {name} (casos {self._seen[k] + 1} e {ordinal + 1}). Use %n no nome dos casos.")
        self._seen[k] = ordinal
