"""What the interface finds wrong with a model: its text, the schema, the geometry and ids, the files it names.

``problems`` is the whole answer, now (*Verificar erros*, before a run). The views that follow each edit ask
``latest`` and ``schema_problems`` instead: with a large model (``LARGE`` characters) these answer with what is
known, and the check runs on a worker thread; ``controller.checked`` tells when it is done. In a small one both
are immediate.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer

from ..core import geometry, i18n, model_checks, network, translation
from ..core.jobs.plan import file_issues
from ..core.jsondoc import Issue
from . import tasks
from .controller import DocumentController, cached, known, line

LARGE = 120_000  # characters: some 90 ducts, from where a check takes a tenth of a second
QUIET_MS = 300  # after the last edit: Python runs one thread at a time, and a check would slow the edit down

log = logging.getLogger(__name__)


def _model_key() -> str:
    return f"model_issues {i18n.language()}"  # their messages are translated


def _to_doc(value: Any, english: bool, issues: list[Issue]) -> list[Issue]:
    """``issues`` with the pointers of an English document's own keys."""
    return [replace(i, pointer=translation.doc_pointer(value, i.pointer)) for i in issues] if english else issues


def _find_in_model(model: Any, lines: list[geometry.Line]) -> list[Issue]:
    """What the schema cannot say: the geometry of the lines, repeated or dangling ids, implausible values."""
    if not isinstance(model, dict):
        return []
    if network.is_network(model):
        return network.structure(model)
    checks = model_checks.check(model)
    told = {i.pointer for i in checks if i.severity == "error"}  # a section or an id, said once
    return [i for built in lines for i in built.diagnostics if i.pointer not in told] + checks


def _files(model: Any, folder: Path) -> list[Issue]:
    """What is wrong with the files the model names; of a network, also how its branches fit together."""
    fit = network.misfits(model, network.infos(model, folder)) if network.is_network(model) else []
    return file_issues(model, folder) + fit


def _keys(value: Any, english: bool) -> list[Issue]:
    """The engine reads a network's keys in Portuguese only."""
    return [Issue("", i18n.tr("network.err.english"), "error", network.SOURCE)] \
        if english and network.is_network(value) else []


def schema_issues(ctl: DocumentController) -> list[Issue]:
    """What the schema says is wrong with the document, validated once per parse."""
    schema = ctl.schema
    return cached(ctl, "issues", lambda doc: schema.validate(ctl.value) if schema is not None else []) or []


def _model_issues(ctl: DocumentController) -> list[Issue]:
    def find(_doc: Any) -> list[Issue]:
        lines = [line(ctl, which) for which in (geometry.PRODUCTION, geometry.SERVICE)]
        return _to_doc(ctl.value, ctl.language == "en", _find_in_model(ctl.model, lines))
    return cached(ctl, _model_key(), find) or []


def problems(ctl: DocumentController) -> list[Issue]:
    """Everything the interface finds wrong with the document: its text, or else the schema, the model and the
    files it names (looked for on disk each time: they come and go without the document changing)."""
    doc = ctl.doc
    if doc is None:
        return []
    out = list(doc.parsed.issues)
    if doc.visual_ok:
        out += schema_issues(ctl) + _keys(ctl.value, ctl.language == "en") + _model_issues(ctl)
        if doc.path is not None:
            out += _to_doc(ctl.value, ctl.language == "en", _files(ctl.model, doc.path.parent))
    return out


class _BackgroundCheck(QObject):
    """The checks of one large document on a worker thread, once the edits pause: one at a time, again when the
    document changed meanwhile."""

    def __init__(self, ctl: DocumentController):
        super().__init__(ctl)
        self.ctl = ctl
        self.running = False
        self.timer = QTimer(self, singleShot=True, interval=QUIET_MS)
        self.timer.timeout.connect(self._start)
        self._asked: object = None  # the parse the timer waits for
        self.result: tuple[object, list[Issue]] | None = None  # of a parse, until a view takes it

    @classmethod
    def of(cls, ctl: Any) -> _BackgroundCheck:
        ctl = ctl.__dict__.get("_ctl", ctl)  # the active document's: on its own controller
        found = ctl.__dict__.get("_background_check")
        if found is None:
            found = ctl.__dict__["_background_check"] = cls(ctl)
        return found

    def take(self) -> list[Issue] | None:
        """The problems of the document as it is now, once; ``None`` when they are still being looked for."""
        doc = self.ctl.doc
        found, self.result = self.result, None
        if found is not None and doc is not None and found[0] is doc.parsed:
            return found[1]
        self.ask()
        return None

    def ask(self) -> None:
        doc = self.ctl.doc
        if self.running or doc is None or (self.timer.isActive() and self._asked is doc.parsed):
            return  # a check that runs serves, or looks again when the document changed meanwhile
        self._asked = doc.parsed
        self.timer.start()

    def _start(self) -> None:
        ctl, doc = self.ctl, self.ctl.doc
        if doc is None or not doc.visual_ok or len(doc.text) < LARGE:
            return
        parsed, value, model = doc.parsed, ctl.value, ctl.model  # shared: read, never changed
        schema, english, key = ctl.schema, ctl.language == "en", _model_key()
        folder: Path | None = doc.path.parent if doc.path is not None else None
        known_schema, known_model = known(ctl, "issues"), known(ctl, key)

        def work() -> tuple[list[Issue], list[Issue], list[Issue]]:
            by_schema = known_schema
            if by_schema is None:
                by_schema = schema.validate(value) if schema is not None else []
            in_model = known_model
            if in_model is None:
                lines = [geometry.build_line(model, which) for which in (geometry.PRODUCTION, geometry.SERVICE)]
                in_model = _to_doc(value, english, _find_in_model(model, lines))
            files = _to_doc(value, english, _files(model, folder)) if folder is not None else []
            return by_schema, in_model, files

        def done(found: tuple[list[Issue], list[Issue], list[Issue]]) -> None:
            self.running = False
            doc = ctl.doc
            if doc is None or doc.parsed is not parsed:
                self.ask()
                return
            cached(ctl, "issues", lambda _doc: found[0])
            cached(ctl, key, lambda _doc: found[1])
            self.result = (parsed, list(parsed.issues) + found[0] + _keys(value, english) + found[1] + found[2])
            ctl.checked.emit()

        def failed(e: BaseException) -> None:
            self.running = False
            log.error("the check of the model failed", exc_info=e)

        self.running = True
        tasks.run(work, done, failed, owner=self)


def ready(ctl: DocumentController) -> bool:
    """What is wrong with the document as it is now is known, or quick to find; if not, it is being looked for."""
    doc = ctl.doc
    if doc is None or len(doc.text) < LARGE or not doc.visual_ok:
        return True
    if known(ctl, "issues") is not None and known(ctl, _model_key()) is not None:
        return True
    _BackgroundCheck.of(ctl).ask()
    return False


def latest(ctl: DocumentController) -> list[Issue] | None:
    """``problems`` for a view that follows the edits: ``None`` while a large model is being checked
    (``controller.checked`` comes next; ask again then)."""
    doc = ctl.doc
    if doc is None or len(doc.text) < LARGE or not doc.visual_ok:
        return problems(ctl)
    return _BackgroundCheck.of(ctl).take()


def schema_problems(ctl: DocumentController) -> dict[str, list[str]]:
    """The schema's messages per document pointer (what the tables mark in bold red), once per parse. While a
    large model is being checked, those of the text before the last edit."""
    def by_pointer(_doc: Any) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for issue in schema_issues(ctl):
            out.setdefault(issue.pointer, []).append(issue.message)
        return out
    if not ready(ctl):
        return known(ctl, "problems", stale=True) or {}
    return cached(ctl, "problems", by_pointer) or {}
