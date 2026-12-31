"""Entry point: ``python -m marlim3_ui [model.mr3 ...]``.

Only one Marlim 3 runs per user: a later launch hands its files to the
running instance, which opens them as tabs (``--new-instance`` opts out).
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import sys

LOGGER = "marlim3_ui.main"  # not __name__: run with -m, that is "__main__", outside the package logger


def _active_window(fallback):
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import windows

    active = QApplication.activeWindow()
    if active in windows():
        return active
    return windows()[-1] if windows() else fallback


def _smoke_tplppl() -> bool:
    """--smoke-test: the bundled TPL/PPL converter loads and converts a tiny result folder (a build that
    left it out, or a module it needs, fails here rather than on the user's first conversion)."""
    import tempfile
    from pathlib import Path

    from .core import tplppl

    try:
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "smoke"
            case.mkdir()
            rows = "".join(f"{t};0.0;0.0;100.0\n{t};10.0;-5.0;95.0\n" for t in (0, 60))
            (case / "PERFISP-0.dat").write_bytes((  # as the Windows engine writes it: ANSI accents
                "PERFISP Simulação\nTempo (s);Comprimento (m) Fronteira F;Elevacao (m) F;Pressao (kgf/cm2) F\n"
                + rows).encode("cp1252"))
            published = tplppl.publish(tplppl.convert(case))
        logging.getLogger(LOGGER).info("smoke test: TPL/PPL conversion gave %s", published)
        return published == ["smoke.ppl"]
    except Exception:  # noqa: BLE001 - reported through the exit code
        logging.getLogger(LOGGER).exception("smoke test: TPL/PPL conversion failed")
        return False


def _smoke_scene() -> bool:
    """--smoke-test: the 3D view of Results, whose modules only load when it is first shown, draws a picture; which
    drawing it used here goes to the log and to the console."""
    from .core import flow_patterns as fp
    from .core import flow_scene as fs

    try:
        from .ui.design.flow import scene_colors
        from .ui.scene3d.canvas import Scene, SceneCanvas
        from .ui.scene3d.scenery import build

        drawing = fs.draw(fs.Layout((0.0, 1000.0), (0.0, 1000.0), (0.0, 0.0), (0.1,)))
        stage = fs.stage(drawing)
        flow = fs.Flow(0.0, (0.0, 500.0), (250.0, 750.0), (fp.SLUG, fp.BUBBLE), (0.5, 0.9))
        canvas = SceneCanvas()
        canvas.set_scene(Scene(drawing, stage, build(drawing, stage, scene_colors("dark"))))
        canvas.set_flow(fs.stations(drawing, flow), (), 0.0)
        drawn = canvas.image(320, 240, 1.0)
        drawer = canvas.kept.drawer
        device = drawer.device if drawer is not None else "nothing"
        canvas.kept.drop()
        logging.getLogger(LOGGER).info("smoke test: 3D view drawn with %s", device)
        print(f"3D view: {device}", flush=True)
        return len({drawn.pixel(x, 120) for x in range(0, 320, 4)}) > 10
    except Exception:  # noqa: BLE001 - reported through the exit code
        logging.getLogger(LOGGER).exception("smoke test: the 3D view failed")
        return False


def open_request(window, models: list[str], batch: list[str]) -> None:
    """Open ``models`` as tabs and add ``batch`` to the batch (start-up or a later launch)."""
    for m in models:
        window.open_path(m)
    if batch:
        from .app.services import services

        services().add_to_batch(batch)
        window.show_batch()
    # Always brought forward: a second launch without files must show the running window.
    if window.isMinimized():
        window.showNormal()
    window.raise_()
    window.activateWindow()


def main(argv: list[str] | None = None) -> int:
    from . import diagnostics

    clock = diagnostics.StartupClock()  # first: the log says how long each phase of the start took
    parser = argparse.ArgumentParser(prog="marlim3_ui", description="Marlim 3 desktop interface")
    parser.add_argument("models", nargs="*", metavar="model", help=".mr3 / .json models to open (one tab each)")
    parser.add_argument("--theme", choices=("system", "dark", "light"), help="override the saved theme")
    parser.add_argument("--lang", choices=("pt-BR", "en"), help="override the interface language")
    parser.add_argument("--add-to-batch", nargs="+", metavar="MODEL", help="add models to the batch and open Simulação")
    parser.add_argument("--new-instance", action="store_true",
                        help="do not hand the files over to a running Marlim 3 (the two windows then share the "
                             "run history without coordination: do not run the same model in both)")
    parser.add_argument("--smoke-test", action="store_true",
                        help="start, show the window, print the start-up times, draw a 3D view and quit after a "
                             "moment (exit code 0): checks a build")
    args = parser.parse_args(argv)
    if args.smoke_test:  # no hand-over to a running app, no restored session
        os.environ["MARLIM3_UI_NO_SINGLE_INSTANCE"] = "1"

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication

    from .app import preferences as pref
    from .app.context import AppContext, install
    from .core.i18n import tr
    from .ui import live, theme

    from PySide6.QtCore import QSettings

    from .app import identity
    from .app.services import config_dir, data_dir

    app = QApplication(sys.argv[:1])
    identity.apply(app)
    clock.mark("qt")

    server = None
    if not (args.new_instance or os.environ.get("MARLIM3_UI_NO_SINGLE_INSTANCE")):
        from .ui import single_instance

        handed_over, server = single_instance.handle_launch(args.models, args.add_to_batch or [])
        if handed_over:
            return 0

    crashes = _start_diagnostics(app)
    identity.migrate(QSettings(), [config_dir(), data_dir()])  # once, from the name of earlier versions
    ctx = install(AppContext())  # the composition root, on the GUI thread before any background work
    prefs = ctx.prefs  # migrated to the current version when the services start
    live.set_language(args.lang or prefs.get(pref.LANGUAGE))  # Qt's standard buttons too
    clock.mark("services")
    from .ui.splash import Splash

    splash = Splash()  # before the heavy imports and the window: the start is seen at once (a smoke test too)
    splash.show()
    splash.step(tr("splash.starting"))  # painted now
    clock.mark("splash")
    theme_name = args.theme or prefs.get(pref.THEME)  # follows the system by default
    theme.apply(app, theme_name, prefs.get(pref.FONT_SIZE), prefs.get(pref.DENSITY), prefs.get(pref.HIGH_CONTRAST))
    ctx.services.ensure_local_engine()  # first start: the engine in <UI folder>/engine
    clock.mark("theme")
    splash.step(tr("splash.window"))
    from .ui.main_window import MainWindow

    clock.mark("imports")  # the charts, numpy, the model tabs
    window = MainWindow(prefs)
    window.setAttribute(Qt.WA_DeleteOnClose)  # closing it while other windows stay open frees it
    window.show()
    clock.mark("window")
    if prefs.get(pref.UPDATE_CHECK) and not args.smoke_test:
        _check_for_updates(ctx)
    if args.smoke_test:
        QTimer.singleShot(1500, app.quit)
    else:
        restored = window.restore_session(step=lambda name: splash.step(tr("splash.opening", name=name)))
        if restored:  # the model shown; the other tabs open theirs when first shown
            clock.mark("model" if restored == 1 else f"model ({restored} tabs)")
    splash.finish(window)
    QTimer.singleShot(0, lambda: _started(clock, args.smoke_test))  # when the event loop starts: the window is up
    autosave = None
    if not args.smoke_test:
        from .core.drafts import Drafts
        from .ui import autosave as autosave_mod

        autosave = autosave_mod.Autosave(ctx.workspace, Drafts(ctx.services.storage / "drafts"), app)
        if crashes:
            _tell_crash(window, crashes[-1])
        autosave_mod.recover(window, autosave)  # what a crash left
        _offer_backup_removal(window, ctx.services.jobs)
    open_request(window, args.models, args.add_to_batch or [])
    if args.models:  # before the event loop runs: part of the start
        clock.mark(f"{len(args.models)} files" if len(args.models) > 1 else "1 file")
    if server is not None:
        server.on_request = lambda models, batch: open_request(_active_window(window), models, batch)
    code = app.exec()
    if autosave is not None:
        autosave.stop()  # a normal end: no draft is kept
    if args.smoke_test and code == 0:
        code = 0 if _smoke_tplppl() and _smoke_scene() else 3
    if server is not None:
        server.close()
    ctx.tasks.shutdown()
    logging.getLogger(LOGGER).info("exiting with code %s", code)
    diagnostics.uninstall_hooks()
    diagnostics.end_crash_watch()
    return code


def _tell_crash(window, trace) -> None:
    """The last session ended in a crash: where its trace is, to send to whoever gives support."""
    from PySide6.QtWidgets import QPushButton

    from .core.i18n import tr
    from .ui.errors import open_log_folder

    show = QPushButton(tr("crash.open"))
    show.clicked.connect(open_log_folder)
    window.banner.show_message("warning", tr("crash.text", file=trace.name), [show])


def _started(clock, smoke_test: bool) -> None:
    """The window is up and the event loop runs: the start-up times go to the log, and for a smoke test to the
    console too (a build check prints them)."""
    clock.mark("ready")
    line = clock.summary()
    logging.getLogger(LOGGER).info("%s", line)
    if smoke_test:
        print(line, flush=True)  # nothing happens when a windowed build has no console


def _offer_backup_removal(window, jobs) -> None:
    """Earlier versions moved each run's previous results to the data folder; runs now replace them in place.
    Those private copies are offered for removal (they are kept when the user says no)."""
    found = jobs.leftover_backups()
    if not found:
        return
    from PySide6.QtWidgets import QMessageBox

    from .core.i18n import tr

    size = sum(f.stat().st_size for p in found for f in p.rglob("*") if f.is_file())
    answer = QMessageBox.question(window, tr("backups.title"),
                                  tr("backups.text", count=len(found), size=f"{size / 2**20:.0f} MB"))
    if answer == QMessageBox.StandardButton.Yes:
        jobs.remove_leftover_backups()


def _check_for_updates(ctx) -> None:
    """Help › Procurar atualizações ao iniciar (off by default): a notice when a newer release exists."""
    from . import __version__
    from .core import updates
    from .core.i18n import tr

    def done(release) -> None:
        if release is not None and updates.is_newer(release.version, __version__):
            ctx.services.notice.emit(tr("update.available", version=release.version, url=release.url))

    def failed(e: BaseException) -> None:  # offline or blocked: not worth bothering the user
        logging.getLogger(LOGGER).info("update check failed: %s", e)

    ctx.tasks.run(updates.latest_release, done, failed)


def _start_diagnostics(app) -> list:
    """Log to the app data folder (never fatal); unhandled errors are logged and shown in a dialog. Returns the
    traces that earlier crashes left."""
    import PySide6
    from PySide6.QtCore import qVersion

    from . import __version__, diagnostics
    from .ui import errors

    path = diagnostics.setup_logging(errors.log_folder())
    errors.install_qt_message_handler()
    reporter = errors.ErrorReporter(app)  # kept alive by the app and by the hooks
    diagnostics.install_hooks(reporter.report)
    logging.getLogger(LOGGER).info("Marlim 3 UI %s starting (Python %s, PySide6 %s, Qt %s, %s); log: %s",
                                   __version__, sys.version.split()[0], PySide6.__version__, qVersion(),
                                   platform.platform(), path or "the console only")
    return diagnostics.watch_crashes(path.parent) if path is not None else []


if __name__ == "__main__":
    sys.exit(main())
