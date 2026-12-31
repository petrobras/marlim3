"""Reference screenshots of the main screens, in both themes, at a fixed size.

Run from tools/ (CI uploads the folder for review on every pull request)::

    QT_QPA_PLATFORM=offscreen uv run --project marlim3_ui python -m marlim3_ui.devtools.screenshots shots/

Each image is ``<theme>-<screen>.png``; ``<theme>-gallery.png`` is the whole design-system gallery
(``python -m marlim3_ui.gallery``). ``manifest.json`` records the versions, the font, the window
size and the window's minimum size (``minimumSizeHint``), so two sets can be compared. Settings,
recent files and the batch are isolated in a temporary folder: the user's own are never read or
changed. Fonts come from the system until the design system bundles its own, so images taken on
different machines can differ slightly.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from collections.abc import Callable

from ..resources import repo_demos_dir

THEMES = ("dark", "light")
DEFAULT_SIZE = (1480, 900)
DEFAULT_MODEL = repo_demos_dir() / "MultiESP" / "MultiBCS.mr3"


def _pump(app, seconds: float) -> None:
    """Process events for ``seconds`` (background work delivers its results meanwhile)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def _screens(window, model: Path, results: Path | None = None) -> list[tuple[str, Callable[[], object]]]:
    """``(name, action)`` in capture order; an action may return the widget to grab (default: the window)."""
    from ..ui.errors import ErrorDialog

    def open_model():
        window.open_path(model)

    def view(name: str):
        def show():
            window.show_page("models")
            window.current_tab().show_view(name)
        return show

    def problems():
        view("overview")()
        window.set_bottom_visible(True)
        window.bottom.show_problems()

    def preferences():
        window.preferences.open_section(None)
        return window.preferences

    def error():
        dialog = ErrorDialog(window)
        dialog.add("ValueError: exemplo de erro inesperado",
                   'Traceback (most recent call last):\n  File "exemplo.py", line 1, in <module>\n'
                   "ValueError: exemplo de erro inesperado")
        dialog.show()
        return dialog

    def page(name: str):
        def show():
            window.set_bottom_visible(False)
            window.show_page(name)
        return show

    def tramo():
        open_model()
        view("overview")()

    def xy_trends():
        view("overview")()
        window.current_tab().xy.trends_btn.setChecked(True)

    def library():
        window.set_bottom_visible(False)
        window.show_page("library")
        tab = window.library.profiles["temperature"]
        tab.editor.name.setText("Sea, summer")
        tab.editor.table.set_points([0, -50, -200, -500, -1000, -2000], [26, 24, 16, 8, 4.5, 4])
        tab.editor.settle()  # an example: closing the window does not ask about it

    def results_view(key: str):
        def show():
            window.set_bottom_visible(False)
            window.show_page("results")
            if results is not None:
                window.results.show_folders([results])
                window.results.ws.show_view(key)
        return show

    def simulation_log():
        """The run of ``model`` that wrote ``results``, with the engine's log, as after running it here."""
        from ..core.jobs import Job
        from ..core.settings import Engine
        from ..ui.components.toast import Toast

        engine = Engine("marlim3", "Marlim3", str(results / "Marlim3"), default=True)  # only its name is shown
        window.svc.apply_settings(replace(window.svc.settings, engines=[engine]))
        times = sorted(f.stat().st_mtime for f in results.iterdir())
        started, finished = (datetime.fromtimestamp(t).isoformat(timespec="seconds") for t in (times[0], times[-1]))
        job = Job("shown", str(model), str(results), {"id": engine.id, "name": engine.name}, state="completed",
                  startedAt=started, finishedAt=finished)
        window.svc.jobs.jobs[job.id] = job
        window.svc.jobsChanged.emit(job)
        Toast.for_window(window).hide()  # "Simulation completed", over the log
        window.set_bottom_visible(False)
        window.show_page("simulation")
        window.simulation.show_log(job.id)

    def generator(tab: str):
        def show():
            window.set_bottom_visible(False)
            window.show_page("generator")
            window.generator.show_tab(tab)
        return show

    return [
        ("simulation-empty", page("simulation")),
        ("start", page("models")),
        ("results-empty", page("results")),
        ("tools", page("tools")),
        ("tramo", tramo),
        ("table", view("table")),
        ("summary", view("summary")),
        ("text", view("text")),
        ("sections", view("sections")),
        ("steady", view("steady")),
        ("fluids", view("fluids")),
        ("output", view("output")),
        ("transients", view("transients")),
        ("xy-trends", xy_trends),
        ("problems", problems),
        ("simulation-model", page("simulation")),
        ("results-model", page("results")),
        *([("results-trends", results_view("trends")), ("results-profiles", results_view("profiles")),
           ("results-3d", results_view("flow3d")), ("simulation-log", simulation_log)] if results is not None else []),
        ("generator", generator("cases")),
        ("ap", generator("ap")),
        ("vfp", generator("vfp")),
        ("library", library),
        ("preferences", preferences),
        ("error-dialog", error),
    ]


def _close(window) -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from ..app.context import context

    workspace = context().workspace
    for w in list(workspace.windows) or [window]:
        for t in w.documents.all_tabs():
            t.docs.doc = None  # no unsaved-changes prompt
        w.close()
        w.deleteLater()
    workspace.clear()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def capture(out: Path, themes=THEMES, size=DEFAULT_SIZE, model: Path = DEFAULT_MODEL,
            only: set[str] | None = None, settle: float = 0.8, lang: str = "pt-BR",
            results: Path | None = None) -> dict:
    """Save the screens in ``out`` for each theme; returns (and writes) the manifest.

    Needs a ``QApplication``; its settings and services are replaced while capturing and restored afterwards.
    """
    import PySide6
    from PySide6.QtCore import QSettings, QStandardPaths, qVersion
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from .. import __version__
    from ..core import i18n
    from ..ui import theme
    from ..ui.main_window import MainWindow
    from ..app.context import AppContext, install
    from ..app.services import Services

    app = QApplication.instance()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    language = i18n.language()
    manifest: dict = {
        "app": __version__, "python": platform.python_version(), "pyside6": PySide6.__version__,
        "qt": qVersion(), "platform": platform.platform(), "qpa": app.platformName(),
        "font": None, "size": list(size), "scale": None, "model": model.name, "screens": [],
    }
    QStandardPaths.setTestModeEnabled(True)
    i18n.set_language(lang)
    try:
        for name in themes:
            with tempfile.TemporaryDirectory(prefix="marlim3-ui-shots-") as tmp:
                tmp = Path(tmp)
                prefs = QSettings(str(tmp / "prefs.ini"), QSettings.IniFormat)
                ctx = install(AppContext())  # a clean workspace and task pool per theme
                ctx.set_services(Services(prefs, tmp / "storage", tmp / "settings.json", tasks=ctx.tasks))
                ctx.services.settings.language = lang  # what Preferências shows
                theme.apply(app, name, 0)
                window = MainWindow(prefs)
                window.resize(*size)
                window.show()
                _pump(app, settle * 2)
                manifest["font"] = f"{app.font().family()} {app.font().pointSizeF():g} pt"
                manifest["scale"] = window.devicePixelRatioF()
                hint = window.minimumSizeHint()
                manifest["minimumSizeHint"] = [hint.width(), hint.height()]
                try:
                    for screen, action in _screens(window, model, results):
                        target = action() or window
                        if only and screen not in only:
                            continue
                        _pump(app, settle)
                        file = f"{name}-{screen}.png"
                        image = target.grab()
                        image.save(str(out / file))
                        manifest["screens"].append({"file": file, "theme": name, "screen": screen,
                                                    "width": image.width(), "height": image.height()})
                        if target is not window:
                            target.close()
                finally:
                    _close(window)
                    ctx.services.jobs.stop_all()
                if not only or "gallery" in only:  # every component of the design system on one page
                    from .. import gallery

                    shown = gallery.Gallery()
                    shown.resize(*size)
                    shown.show()
                    _pump(app, settle)
                    file = f"{name}-gallery.png"
                    gallery.save(shown, out / file)
                    image = QImage(str(out / file))
                    manifest["screens"].append({"file": file, "theme": name, "screen": "gallery",
                                                "width": image.width(), "height": image.height()})
                    shown.close()
                    shown.deleteLater()
    finally:
        i18n.set_language(language)
        theme.apply(app, theme.DARK, 0)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m marlim3_ui.devtools.screenshots",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("out", type=Path, help="folder for the PNG files and manifest.json")
    parser.add_argument("--themes", default=",".join(THEMES), help="comma-separated: dark,light")
    parser.add_argument("--size", default="x".join(map(str, DEFAULT_SIZE)), help="window size, e.g. 1480x900")
    parser.add_argument("--scale", type=float, default=1.0, help="device pixel ratio, e.g. 2 for HiDPI images")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="model opened for the model screens")
    parser.add_argument("--only", default="", help="comma-separated screen names (default: all)")
    parser.add_argument("--settle", type=float, default=0.8, help="seconds to wait before each capture")
    parser.add_argument("--lang", default="pt-BR", choices=("pt-BR", "en"), help="interface language")
    parser.add_argument("--results", type=Path, default=None,
                        help="a results folder (a run of the model) for results-trends, results-profiles, simulation-log")
    args = parser.parse_args(argv)
    width, height = (int(v) for v in args.size.lower().split("x"))
    if args.scale != 1:
        os.environ["QT_SCALE_FACTOR"] = f"{args.scale:g}"
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not args.model.is_file():
        parser.error(f"model not found: {args.model}")

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setOrganizationName("Marlim3Screenshots")
    app.setApplicationName("Marlim 3")
    themes = [t for t in args.themes.split(",") if t]
    only = {s for s in args.only.split(",") if s} or None
    manifest = capture(args.out, themes, (width, height), args.model.resolve(), only, args.settle, args.lang,
                       args.results.resolve() if args.results else None)
    print(f"{len(manifest['screens'])} screenshots in {args.out}")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # skips the interpreter's teardown of Qt objects that pyqtgraph still holds
