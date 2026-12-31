"""The engine's log (``simulacao.log``) read for people.

The engine writes it as JSON when it ends (``Log.cpp``)::

    {"resultadoSimulacao": {"arquivo": "caso.mr3", "data": "13/12/2026 hora: 17:5", "status": "falha",
                            "logs": [{"log": "FALHA", "codigo": "1003",
                                      "descricao": "<what the code means>:<message>", "propriedade": "#/separador",
                                      "causa": "...", "linha": 0}]},
     "versao": "Marlim - 3.10.3"}

``read`` gives its messages one by one. A message written many times (a warning at every iteration) is kept
once, with how many times it came.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .i18n import tr

ERROR, WARNING, INFO = "error", "warning", "info"
KINDS = {"FALHA": ERROR, "AVISO": WARNING}  # the others tell a step done
CODES = ("1000", "1001", "1002", "1003", "1004", "1008")  # what a failure or a warning is about (``logs.code.*``)
STEPS = {  # the steps the engine tells, as it writes them (``logs.step.*``)
    "Verificar formato JSON": "json",
    "Validar MRT x Schema-MRT": "schema",
    "Validar regras de negocio do MRT": "rules",
    "Verificar formato JSON de Analise de Parametrica": "parametric",
    "Validar Rede x Schema-Rede": "network",
}
ENDS = {"1200": "finished", "1300": "cancelled"}  # by their code: they come with no message
DONE = "SUCESSO"  # the cause of a step that went well: nothing to tell
MAX_BYTES = 16 * 1024 * 1024  # a larger file is shown as text
_DATE = re.compile(r"(\d+)/(\d+)/(\d+)\s+hora:\s*(\d+):(\d+)")
_POINTER = re.compile(r"#((?:/[^\s/,;:'\"()]+)+)")


@dataclass(frozen=True)
class Entry:
    kind: str  # ERROR, WARNING or INFO
    code: str
    text: str
    where: str = ""  # the property, as a pointer of the model (``#/separador``) or in a few words
    line: int = 0  # of the model's file; 0 when the engine does not tell
    times: int = 1

    @property
    def message(self) -> str:
        """The message; the engine's own steps, in the language of the interface."""
        step = (ENDS.get(self.code) or STEPS.get(self.text)) if self.kind == INFO else None
        return tr(f"logs.step.{step}") if step else self.text

    @property
    def about(self) -> str:
        """What a failure or a warning is about: the model's rules, the JSON syntax…"""
        return tr("logs.code", what=tr(f"logs.code.{self.code}"), code=self.code) if self.code in CODES else ""


@dataclass(frozen=True)
class RunLog:
    file: str
    date: str  # 2026-12-13 17:05
    version: str
    failed: bool
    entries: tuple[Entry, ...]
    partial: bool = False  # it went on without a case or a branch that failed

    def count(self, kind: str) -> int:
        return sum(e.times for e in self.entries if e.kind == kind)


def pointers(text: str) -> list[tuple[int, int, str]]:
    """The properties a message names (``#/dutosServico/0``): where each starts and ends, and its pointer."""
    out = []
    for m in _POINTER.finditer(text):
        pointer = m.group(1).rstrip(".")  # the end of a sentence
        out.append((m.start(), m.start() + 1 + len(pointer), pointer))
    return out


def repaired(text: str) -> str:
    """Some of the engine's messages have their accents encoded twice (``nÃ£o``)."""
    for encoding in ("latin-1", "cp1252") if "Ã" in text or "Â" in text else ():
        try:
            return text.encode(encoding).decode("utf-8")
        except UnicodeError:
            continue
    return text


def _entry(data: Mapping[str, Any]) -> Entry:
    def text(key: str) -> str:
        value = data.get(key)
        return "" if value is None else repaired(str(value)).strip()

    kind, line = KINDS.get(text("log"), INFO), data.get("linha")
    meaning, colon, what = text("descricao").partition(":")  # what the code means, then the message
    what = what.strip() if colon else meaning
    where = "" if text("propriedade") == "N/A" else text("propriedade")
    cause = "" if text("causa") == DONE else text("causa")
    if cause:
        what = cause if what in ("", where) else f"{what}: {cause}"
    if kind == INFO:
        where = ""  # what it writes there is for its developers (the whole file, in one of them)
    return Entry(kind, text("codigo"), what or meaning, where, line if isinstance(line, int) and line > 0 else 0)


def parse(text: str) -> RunLog | None:
    """The log in ``text``; ``None`` when it is not one of the engine's (plain text, or not whole yet)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    result = data.get("resultadoSimulacao") if isinstance(data, dict) else None
    if not isinstance(result, dict):
        return None
    logs = result.get("logs")
    seen = Counter(_entry(e) for e in (logs if isinstance(logs, list) else []) if isinstance(e, dict))
    m = _DATE.search(str(result.get("data", "")))
    day, month, year, hour, minute = (int(g) for g in m.groups()) if m else (0, 0, 0, 0, 0)
    return RunLog(
        file=re.split(r"[\\/]", repaired(str(result.get("arquivo", ""))))[-1],
        date=f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}" if m else str(result.get("data", "")),
        version=re.sub(r"\s+-\s+", " ", str(data.get("versao", ""))),
        failed=result.get("status") == "falha",
        partial=result.get("status") == "parcial",
        entries=tuple(replace(e, times=n) for e, n in seen.items()),
    )


def read(path: Path) -> RunLog | None:
    """The engine's log at ``path``; ``None`` when it is not one."""
    try:
        with open(path, "rb") as f:
            if f.read(64).lstrip()[:1] != b"{" or path.stat().st_size > MAX_BYTES:
                return None
            f.seek(0)
            data = f.read()
    except OSError:
        return None
    try:
        return parse(data.decode("utf-8"))
    except UnicodeDecodeError:  # a message of the system, in the code page of Windows
        return parse(data.decode("cp1252", errors="replace"))
