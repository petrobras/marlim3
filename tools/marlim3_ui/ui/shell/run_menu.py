"""The menus of the run controls: Rodar's arrow and the status chip's menu.

They hold what the Tramo bar used to show (results path, open folder, log, TPL/PPL, copy the
command, run again), so the command bar can be one row.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QMenu

from ...core.i18n import tr
from .. import icons

RESULT_MENU_STATES = ("completed", "failed", "cancelled", "results")  # states with results or a log


def result_folder(runs) -> Path | None:
    """The folder the chip's menu offers: the inspected results, else the job's output folder."""
    job = runs.current_job()
    folder = runs.folder if runs.folder and runs.inspection and runs.inspection.exists else None
    if job is None or job.state != "failed":
        folder = folder or (Path(job.output) if job and Path(job.output).is_dir() else None)
    return folder


def fill_result_menu(menu: QMenu, window, runs) -> QMenu:
    """Results path, log, results and copy actions for the simulation the status chip shows."""
    from ..simulation_page import job_command

    menu.clear()
    job = runs.current_job()
    folder = result_folder(runs)
    shown = runs.result_folder()
    info = menu.addAction(f"{tr('bar.results')} {shown}" if shown else tr("bar.noResults"))
    info.setEnabled(False)  # where the results are (was the Tramo bar's second line)
    menu.addSeparator()
    menu.addAction(icons.icon("logs"), tr("jobs.viewLog"),
                   lambda: _show_log(window, job.id) if job else None).setEnabled(job is not None)
    menu.addAction(icons.icon("results"), tr("jobs.openResults"),
                   lambda: window.show_results([folder])).setEnabled(folder is not None)
    menu.addAction(icons.icon("open-folder"), tr("jobs.openFolder"),
                   lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))).setEnabled(folder is not None)
    tpl = menu.addAction(icons.icon("tplppl"), tr("bar.tplppl"), lambda: runs.export_tplppl(window))
    tpl.setEnabled(shown is not None and not runs.tplppl_busy)
    menu.addSeparator()
    error = (job.error if job else None) or runs.status_error
    if error:
        menu.addAction(icons.icon("copy"), tr("bar.copyError"), lambda: QGuiApplication.clipboard().setText(error))
    menu.addAction(icons.icon("copy"), tr("bar.copyResultsPath"),
                   lambda: QGuiApplication.clipboard().setText(str(folder))).setEnabled(folder is not None)
    menu.addAction(icons.icon("copy"), tr("jobs.copyCommand"),
                   lambda: QGuiApplication.clipboard().setText(job_command(job))).setEnabled(job is not None)
    menu.addSeparator()
    ok, _why = runs.can_run()
    menu.addAction(icons.icon("run"), tr("bar.runAgain"), lambda: runs.run(window)).setEnabled(ok)
    return menu


def fill_run_menu(menu: QMenu, window) -> QMenu:
    """Rodar's arrow: checking the current model, and the other ways to run it."""
    menu.clear()
    commands = window.commands
    for command_id in ("model.check", "model.run", "model.addToBatch", "model.tplppl", "model.openResults"):
        menu.addAction(commands.action(command_id))
    runs = window.runs
    if runs.tplppl_busy:
        menu.addAction(icons.icon("stop"), tr("bar.tplpplCancel"), runs.cancel_tplppl)
    menu.addSeparator()
    menu.addAction(commands.action("simulation.engine"))
    return menu


def _show_log(window, job_id: str) -> None:
    show_run(window, job_id)


def show_run(window, job_id: str) -> None:
    """Simulação with the run selected and its engine log (``simulacao.log``) shown."""
    window.show_page("simulation")
    sim = window.simulation
    sim.status_panel.select(job_id)
    sim.show_log(job_id)
    logs = sim.log_panel
    i = next((k for k in range(logs.log_file.count()) if logs.log_file.itemText(k) == "simulacao.log"), -1)
    if i >= 0:
        logs.log_file.setCurrentIndex(i)
