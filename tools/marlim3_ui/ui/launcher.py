"""Start simulations for one or more cases × engines.

1. Unsaved open models among the inputs: ask to save; refusing cancels.
2. Plan every case × engine in the background (engine checked once).
3. Show blocking errors; schema warnings never block.
4. One confirmation lists every destination whose results would be replaced.
5. Queue the jobs; the job service applies the parallelism limit.
"""

from __future__ import annotations

from pathlib import Path
from collections.abc import Callable

from PySide6.QtWidgets import QMessageBox, QWidget

from ..core import jobs as jobs_mod
from ..core import schema as schema_mod
from ..core.i18n import tr
from ..core.jsondoc import parse
from ..core.settings import Engine
from ..app.context import context
from . import tasks
from ..app.services import services


def _same(a: Path, b: Path) -> bool:
    return jobs_mod.path_key(Path(a)) == jobs_mod.path_key(Path(b))


def _save_dirty(window: QWidget, inputs: list[Path]) -> bool:
    for ctl in list(context().workspace.controllers):
        doc = getattr(ctl, "doc", None)
        if doc is None or doc.path is None:
            continue
        ctl.flush()
        if doc.dirty and any(_same(doc.path, p) for p in inputs):
            answer = QMessageBox.question(window, tr("run.title"),
                                          tr("dialog.saveBeforeRun.named", name=doc.path.name),
                                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Save)
            if answer != QMessageBox.StandardButton.Save or not ctl.save():
                return False
    return True


def _schema_for(path: Path):
    try:
        parsed = parse(Path(path).read_text(encoding="utf-8"))
        value = parsed.root.to_python() if parsed.ok else None
    except (OSError, UnicodeDecodeError):
        value = None
    return schema_mod.for_language(schema_mod.detect_language(value))


def launch(window: QWidget, inputs: list[Path], engines: list[Engine],
           on_finished: Callable[[list], None] | None = None) -> bool:
    svc = services()
    inputs = [Path(p).resolve() for p in inputs]
    if not inputs:
        svc.error.emit(tr("run.err.noInputs"))
        return False
    if not engines:
        svc.error.emit(tr("bar.run.noEngine"))
        return False
    if not _save_dirty(window, inputs):
        return False
    setting = svc.settings.outputDirectory
    count = len(engines)

    def plan_all():
        checks = {e.id: jobs_mod.check_engine(e) for e in engines}
        plans = []
        for inp in inputs:
            schema = _schema_for(inp)
            for e in engines:
                plans.append(svc.jobs.plan(inp, e, setting, schema, engine_count=count, check=checks[e.id]))
        return plans

    def planned(plans: list) -> None:
        bad = [p for p in plans if not p.ok]
        good = [p for p in plans if p.ok]
        if bad:
            lines = []
            for p in bad[:10]:
                name = p.case.input.name if p.case else "?"
                engine = p.engine.name if p.engine else "?"
                lines.append(f"• {name} · {engine}: " + "; ".join(p.errors[:3]))
            svc.error.emit(tr("run.err.blocked", count=len(bad)) + "\n" + "\n".join(lines))
        replace = [p for p in good if p.needs_confirmation]
        confirmed = set()
        if replace and not svc.settings.confirmReplace:  # off by default (Preferências › Execução)
            confirmed = {id(p) for p in replace}
        elif replace:
            listing = "\n".join(f"• {p.output} ({len(p.existing.files)})" for p in replace[:15])
            answer = QMessageBox.warning(window, tr("run.title"),
                                         tr("run.confirmReplaceMany", count=len(replace), list=listing),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                         QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Yes:
                confirmed = {id(p) for p in replace}
            else:
                good = [p for p in good if not p.needs_confirmation]
        started = []
        for p in good:
            try:
                started.append(svc.jobs.start(p, replace_confirmed=id(p) in confirmed))
            except Exception as e:  # noqa: BLE001 - shown to the user
                svc.error.emit(f"{p.case.input.name}: {e}")
        if started:
            warn = sum(len(p.warnings) for p in good)
            note = tr("run.queued", count=len(started))
            if warn:
                note += " " + tr("run.warnings", count=warn)
            svc.notice.emit(note)
        if on_finished:
            on_finished(started)

    def failed(e: BaseException) -> None:
        svc.error.emit(str(e))
        if on_finished:
            on_finished([])

    tasks.run(plan_all, planned, failed)
    return True
