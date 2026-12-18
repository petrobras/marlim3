"""Job records: what was run, its state, and the in-memory tail of its output."""

from __future__ import annotations

from typing import Any

import threading
from dataclasses import asdict, dataclass, field

from ..results import LOG_TAIL_BYTES


@dataclass
class Job:
    id: str
    input: str
    output: str
    engine: dict[str, Any]
    state: str = "queued"
    error: str | None = None
    startedAt: str | None = None
    finishedAt: str | None = None
    pid: int | None = None
    exitCode: int | None = None
    signal: str | None = None
    unreconciled: bool = False
    schemaWarnings: list[str] = field(default_factory=list)
    args: list[str] = field(default_factory=list)
    hidden: bool = False  # "Limpar lista": hidden from the status table, history kept
    logDirectory: str | None = None
    failedCases: int = 0  # completed, but this many parametric cases (or network solutions) failed
    processStart: float | None = None  # when the engine process started (epoch s): a reused pid is not it

    @property
    def shown_state(self) -> str:
        """The state as the interface shows it: ``partial`` for a run completed with failed cases."""
        return "partial" if self.state == "completed" and self.failedCases else self.state

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Job:
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)


class _Tail:
    """Bounded in-memory tail of a process stream (files keep everything)."""

    def __init__(self, limit: int = LOG_TAIL_BYTES):
        self.limit = limit
        self.buf = ""
        self.lock = threading.Lock()

    def add(self, text: str) -> None:
        with self.lock:
            self.buf = (self.buf + text)[-self.limit:]

    def get(self) -> str:
        with self.lock:
            return self.buf
