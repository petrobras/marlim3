"""The cases the last run left out, checked again until they can start.

A case with something wrong (a file the model names is missing, the engine is not where it was, the output
folder is in use…) does not start, and the window's bar says why. ``BlockedRuns`` remembers those cases and
plans them again, in the background, when something that may put them right happens: the model shown or the
settings change, a run ends, the user comes back from another program (where the missing file may have been
copied) or asks for it (*Verificar erros*). The bar then says what is left, or its message goes.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from ..core.i18n import tr
from ..core.jobs import RunPlan, check_engine, path_key

if TYPE_CHECKING:
    from .services import Services

RUN = "run"  # what the message is about (``Services.problem``)
DELAY_MS = 400  # after a change, before the cases are planned again: one check for several changes
MAX_CASES, MAX_ERRORS = 10, 3  # told in the message

Case = tuple[Path, str, int]  # the model, the engine's id, how many engines were asked to run it


def message(plans: Sequence[RunPlan]) -> str:
    """Why these cases do not start, one line each; empty for none."""
    if not plans:
        return ""
    lines = [tr("run.err.blocked", count=len(plans))]
    for p in plans[:MAX_CASES]:
        name = " · ".join(filter(None, (p.input.name if p.input else "", p.engine.name if p.engine else "")))
        lines.append(f"• {name}: " + "; ".join(p.errors[:MAX_ERRORS]))
    return "\n".join(lines)


class BlockedRuns(QObject):
    def __init__(self, svc: Services):
        super().__init__(svc)
        self.svc = svc
        self.cases: list[Case] = []
        self.message = ""
        self._turn = 0  # checks started, and lists changed: an older check's answer does not count
        self._asked = False  # the user is waiting for the answer
        self._timer = QTimer(self, singleShot=True, interval=DELAY_MS)
        self._timer.timeout.connect(self.check)
        for signal in (svc.settingsChanged, svc.jobsChanged, svc.cameBack):
            signal.connect(self.later)

    def tell(self, plans: Sequence[RunPlan], engines: int) -> None:
        """These cases, asked to run with ``engines`` engines, do not start: say why and remember them."""
        self._set([(p.input, p.engine.id, engines) for p in plans if p.input and p.engine], message(plans))
        self.svc.problem.emit(RUN, self.message)

    def clear(self) -> None:
        """Nothing to say any more: the cases are asked to run again, or the message was dismissed."""
        self._set([], "")
        self.svc.settled.emit(RUN, "")

    def _set(self, cases: list[Case], text: str) -> None:
        self._turn += 1
        self._asked = False
        self._timer.stop()
        self.cases, self.message = cases, text

    # ---- checking again

    def later(self, *_a: object) -> None:
        """Something changed: check soon, if there is anything to check."""
        if self.cases:
            self._timer.start()

    def check(self, asked: bool = False) -> None:
        """Plan the cases again, the unsaved changes of open models included. ``asked`` by the user: a notice
        says the result, also when nothing changed."""
        svc = self.svc
        engines = {e.id: e for e in svc.settings.engines if e.enabled}
        cases = [(path, engines[i], count) for path, i, count in self.cases if i in engines]
        self._turn += 1
        self._asked = asked or self._asked  # also when this check takes the place of the one asked for
        turn, setting, unsaved = self._turn, svc.settings.outputDirectory, self._unsaved()

        def plan() -> list[RunPlan]:
            checks = {e.id: check_engine(e) for _path, e, _count in cases}
            return [svc.jobs.plan(path, e, setting, engine_count=count, check=checks[e.id],
                                  data=unsaved.get(path_key(path))) for path, e, count in cases]

        def planned(plans: list[RunPlan]) -> None:
            if turn == self._turn:
                self._checked([p for p in plans if not p.ok])

        svc.tasks.run(plan, planned, owner=self)

    def _checked(self, blocked: list[RunPlan]) -> None:
        text, asked = message(blocked), self._asked
        changed = text != self.message
        left = {(p.input, p.engine.id) for p in blocked if p.engine}
        self._set([c for c in self.cases if c[:2] in left], text)
        if changed:
            self.svc.settled.emit(RUN, text)
        if asked:
            self.svc.notice.emit(tr("check.runs.left", count=len(blocked)) if blocked else tr("check.runs.none"))

    @staticmethod
    def _unsaved() -> dict[str, bytes]:
        """The text of the open models with changes not saved yet, by file."""
        from .context import context

        out = {}
        for ctl in list(context().workspace.controllers):
            doc = getattr(ctl, "doc", None)
            if doc is not None and doc.path is not None and doc.dirty:
                out[path_key(doc.path)] = doc.text.encode("utf-8")
        return out
