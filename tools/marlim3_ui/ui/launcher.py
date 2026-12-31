"""Start simulations for one or more cases × engines.

1. Unsaved open models among the inputs: ask to save, unless told always to; refusing cancels.
2. Plan every case × engine in the background (engine checked once).
3. Show blocking errors; schema warnings never block.
4. One confirmation lists every destination whose results would be replaced.
5. Queue the jobs; the job service applies the parallelism limit.

What keeps a case from starting is told until it is put right (``app/blocked_runs.py``).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QCheckBox, QMessageBox, QWidget

from ..core import jobs as jobs_mod
from ..core import schema as schema_mod
from ..core.i18n import tr
from ..core.jsondoc import parse
from ..core.network import branch_files
from ..core.settings import Engine, SettingsError
from ..app.blocked_runs import RUN
from ..app.context import context
from . import tasks
from ..app.services import INPUT, SETTINGS, services


def _same(a: Path, b: Path) -> bool:
    return jobs_mod.path_key(Path(a)) == jobs_mod.path_key(Path(b))


def _save_first(window: QWidget, name: str) -> bool:
    """Whether to save ``name`` and go on: asked, unless the user chose always to save (Preferências › Execução)."""
    if not services().settings.confirmSave:
        return True
    box = QMessageBox(QMessageBox.Icon.Question, tr("run.title"), tr("dialog.saveBeforeRun.named", name=name),
                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel, window)
    box.setInformativeText(tr("dialog.saveBeforeRun.cancel"))
    box.setDefaultButton(QMessageBox.StandardButton.Save)
    box.button(QMessageBox.StandardButton.Save).setText(tr("dialog.saveBeforeRun.save"))
    always = QCheckBox(tr("dialog.saveBeforeRun.always"), box)
    always.setToolTip(tr("dialog.saveBeforeRun.always.tip"))
    box.setCheckBox(always)
    if box.exec() != QMessageBox.StandardButton.Save:
        return False
    if always.isChecked():
        _always_save()
    return True


def _always_save() -> None:
    """Not to be asked again; what is being changed in Preferências and not applied yet stays there."""
    svc = services()
    draft = svc.draft() if svc.has_draft else None
    try:
        svc.apply_settings(replace(svc.settings, confirmSave=False))
        if draft is not None:
            svc.save_draft(replace(draft, confirmSave=False))
    except (SettingsError, OSError) as e:  # this run goes on; the next one asks again
        svc.problem.emit(SETTINGS, str(e))


def _save_models(window: QWidget, files: list[Path]) -> bool:
    for ctl in list(context().workspace.controllers):
        doc = getattr(ctl, "doc", None)
        if doc is None or doc.path is None:
            continue
        ctl.flush()
        if doc.dirty and any(_same(doc.path, p) for p in files):
            if not _save_first(window, doc.path.name) or not ctl.save():
                return False
    return True


def _save_dirty(window: QWidget, inputs: list[Path]) -> bool:
    """Ask to save what a run of ``inputs`` reads from the disk: the open models, a network's
    branches among them, and their AP or VFP files."""
    if not _save_models(window, inputs):
        return False
    branches = [f for p in inputs for f in branch_files(p)]  # of the networks as saved now
    if branches and not _save_models(window, branches):
        return False
    editors = [e for w in context().workspace.windows for e in w.side_editors()]
    for editor in editors:
        editor.flush()
    editors = [e for e in editors if e.is_dirty_now() and e.path is not None]
    if not editors:
        return True
    read = {jobs_mod.path_key(p.resolve()) for p in map(jobs_mod.ap_file, inputs) if p is not None}  # the models as saved
    return all(_save_first(window, e.path.name) and e.save() for e in editors
               if jobs_mod.path_key(e.path.resolve()) in read)


def _schema_for(path: Path):
    try:
        parsed = parse(Path(path).read_text(encoding="utf-8"))
        value = parsed.root.to_python() if parsed.ok else None
    except (OSError, UnicodeDecodeError):
        value = None
    return schema_mod.for_document(value)


def launch(window: QWidget, inputs: list[Path], engines: list[Engine],
           on_finished: Callable[[list], None] | None = None, owner: QObject | None = None) -> bool:
    """See the module. With ``owner`` (a model's tab), nothing starts once it is gone."""
    svc = services()
    inputs = [Path(p).resolve() for p in inputs]
    if inputs and engines and not _save_dirty(window, inputs):
        return False
    svc.blocked.clear()  # what the last run left out is asked again, or no longer wanted
    svc.settled.emit(INPUT, "")  # the case is there now; its results will be
    if not inputs:
        svc.problem.emit(RUN, tr("run.err.noInputs"))
        return False
    if not engines:
        svc.problem.emit(SETTINGS, tr("bar.run.noEngine"))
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
        if getattr(owner, "closed", False):
            return
        bad = [p for p in plans if not p.ok]
        good = [p for p in plans if p.ok]
        if bad:
            svc.blocked.tell(bad, count)
        replace = [p for p in good if p.needs_confirmation]
        confirmed = set()
        if replace and not svc.settings.confirmReplace:  # off by default (Preferências › Execução)
            confirmed = {id(p) for p in replace}
        elif replace:
            listing = "\n".join(f"• {p.output} ({len(p.existing.files)}): {p.existing.shown(8 if len(replace) < 4 else 3)}"
                                for p in replace[:15])
            answer = QMessageBox.warning(window, tr("run.title"),
                                         tr("run.confirmReplaceMany", count=len(replace), list=listing),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                         QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Yes:
                confirmed = {id(p) for p in replace}
            else:
                good = [p for p in good if not p.needs_confirmation]
        started, refused = [], []
        for p in good:
            try:
                started.append(svc.jobs.start(p, replace_confirmed=id(p) in confirmed))
            except jobs_mod.RunError as e:  # its folder was taken by a case started just now
                p.errors.append(str(e))
                refused.append(p)
            except Exception as e:  # noqa: BLE001 - shown to the user
                svc.problem.emit(RUN, f"{p.case.input.name}: {e}")
        if refused:
            svc.blocked.tell(bad + refused, count)
        if started:
            warn = sum(len(p.warnings) for p in good)
            note = tr("run.queued", count=len(started))
            if warn:
                note += " " + tr("run.warnings", count=warn)
            svc.notice.emit(note)
        if on_finished:
            on_finished(started)

    def failed(e: BaseException) -> None:
        svc.problem.emit(RUN, str(e))
        if on_finished:
            on_finished([])

    tasks.run(plan_all, planned, failed, owner=owner)
    return True
