"""Application shell: document tabs, detaching, single instance and session (pytest-qt, offscreen).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_shell.py``
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import shutil
import time
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")
shiboken6 = pytest.importorskip("shiboken6")

from PySide6.QtCore import QEvent, QPoint, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.ui import association, document_tab, icons, main_window, single_instance, theme  # noqa: E402
from marlim3_ui.ui.document_tabs import PendingTab  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.shell.file_menus import fill_demos  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"


def _folders(window):
    """Resultados › Múltiplos resultados (folders added by hand), shown."""
    window.show_page("results")
    window.results.workspaces.setCurrentWidget(window.results.folders)
    return window.results.folders


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"shell-{tmp_path.name}")
    theme.apply(app, theme.DARK, 0, theme.COMFORTABLE)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())  # fresh windows, closed tabs and tasks per test
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
        generator = w.built_page("generator")  # built when first used
        for page in (generator.ap, generator.vfp) if generator is not None else ():
            page.history.dirty = False  # nothing to ask on close
        w.close()
        w.deleteLater()
    ctx.workspace.clear()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # no widgets left for the next restyle
    ctx.tasks.shutdown()
    install(AppContext())  # nothing of this test reaches the next


@pytest.fixture
def window(qtbot, prefs):
    # Not registered with qtbot: it would close the windows (and prompt for
    # unsaved tabs) before the ``prefs`` teardown discards the documents.
    w = MainWindow(prefs)
    w.resize(1700, 850)  # wide: the three-column Tramo (narrower widths: test_ui_layout.py)
    w.show()
    yield w
    if w not in windows() and shiboken6.isValid(w):  # closed by the test: the prefs teardown would miss it
        w.deleteLater()


@pytest.fixture
def models(tmp_path):
    out = []
    for name in ("a", "b", "c"):
        dst = tmp_path / name / f"{name}.mr3"
        dst.parent.mkdir()
        shutil.copy(DEMO, dst)
        out.append(dst)
    return out


def _answer(monkeypatch, method: str, answer, calls: list | None = None):
    def fake(*args, **_kw):
        if calls is not None:
            calls.append(args)
        return answer
    monkeypatch.setattr(QMessageBox, method, staticmethod(fake))


def _edit(tab, value: str = "INJETOR") -> None:
    assert tab.docs.edit_text("/sistema", value)
    assert tab.is_dirty_now()


# ---------------------------------------------------------------- tabs


def test_each_model_opens_in_its_own_tab(window, models):
    a, b = (window.open_path(p) for p in models[:2])
    assert window.documents.count() == 2
    assert window.current_tab() is b
    assert window.documents.tabText(0) == "a.mr3" and window.documents.tabToolTip(1) == str(models[1])
    assert a.docs is not b.docs and a.runs is not b.runs
    assert window.current_page() == "models" and window.models.currentIndex() == 1


def test_opening_an_open_file_focuses_its_tab(window, models, qtbot):
    first = window.open_path(models[0])
    window.open_path(models[1])
    window.show_page("results")
    assert window.open_path(models[0]) is first
    assert window.documents.count() == 2 and window.current_tab() is first
    other = MainWindow(window.prefs)
    assert other.open_path(models[1]) is window.documents.tab(1)  # any window
    assert other.documents.count() == 0


def test_unreadable_file_opens_no_tab(window, tmp_path):
    assert window.open_path(tmp_path / "missing.mr3") is None
    assert window.documents.count() == 0
    assert window.banner.isVisible()


def test_unsaved_marker_on_tab_and_title(window, models):
    tab = window.open_path(models[0])
    _edit(tab)
    assert window.documents.is_marked_unsaved(0)
    assert window.windowTitle().startswith("•")
    assert window.commands.action("file.saveAll").isEnabled()
    assert tab.save()
    assert window.documents.tabText(0) == "a.mr3"


def test_active_document_follows_the_current_tab(window, models, qtbot):
    a = window.open_path(models[0])
    b = window.open_path(models[1])
    assert window.docs.doc is b.docs.doc
    with qtbot.waitSignal(window.docs.pathChanged):
        window.documents.setCurrentWidget(a)
    assert window.docs.doc is a.docs.doc and window.runs is a.runs
    # Signals of the current tab reach the window-wide pages; others do not.
    seen = []
    window.docs.changed.connect(lambda: seen.append(1))
    _edit(b)
    assert not seen
    _edit(a)
    assert seen


def test_closing_a_clean_tab_needs_no_prompt(window, models, monkeypatch):
    calls = []
    _answer(monkeypatch, "question", QMessageBox.Cancel, calls)
    tab = window.open_path(models[0])
    window.open_path(models[1])
    assert window.close_tab(tab)
    assert not calls and window.documents.count() == 1
    assert main_window.context().workspace.closed == [str(models[0])]


def test_closing_an_unsaved_tab_asks(window, models, monkeypatch):
    tab = window.open_path(models[0])
    _edit(tab)
    calls = []
    _answer(monkeypatch, "question", QMessageBox.Cancel, calls)
    assert not window.close_tab(tab)
    assert len(calls) == 1 and window.documents.count() == 1
    _answer(monkeypatch, "question", QMessageBox.Discard)
    assert window.close_tab(tab)
    assert window.documents.count() == 0 and window.models.currentIndex() == 0  # start page
    assert window.docs.doc is None


def test_reopen_closed_tab(window, models):
    window.open_path(models[0])
    window.open_path(models[1])
    window.close_current_tab()
    assert window.documents.count() == 1
    window.reopen_closed()
    assert window.documents.count() == 2 and window.current_tab().path == models[1]


def test_close_others_and_to_the_right(window, models):
    tabs = [window.open_path(p) for p in models]
    window.close_right(tabs[0])
    assert window.documents.all_tabs() == [tabs[0]]
    tabs[1:] = [window.open_path(p) for p in models[1:]]
    window.close_others(tabs[1])
    assert window.documents.all_tabs() == [tabs[1]]


def test_window_close_lists_every_unsaved_tab_once(window, models, monkeypatch):
    a, b = (window.open_path(p) for p in models[:2])
    _edit(a)
    _edit(b)
    calls = []
    _answer(monkeypatch, "warning", QMessageBox.Cancel, calls)
    assert not window.close()
    assert len(calls) == 1 and "a.mr3" in calls[0][2] and "b.mr3" in calls[0][2]
    assert window in windows()
    _answer(monkeypatch, "warning", QMessageBox.SaveAll)
    assert window.close()
    assert not a.docs.doc.dirty and not b.docs.doc.dirty


def test_tab_context_menu(window, models):
    window.open_path(models[0])
    window.open_path(models[1])
    menu = window.build_tab_menu(0)
    texts = [a.text() for a in menu.actions()]
    for key in ("doc.copyPath", "doc.reveal", "doc.openExternal", "tab.moveToWindow", "tab.close",
                "tab.closeOthers", "tab.closeRight"):
        assert main_window.tr(key) in texts


def test_no_native_editor_button(window, models):
    tab = window.open_path(models[0])
    from PySide6.QtWidgets import QAbstractButton

    texts = [b.text().lower() for b in tab.findChildren(QAbstractButton)]
    assert texts and not any("nativo" in t or "native" in t for t in texts)


# ---------------------------------------------------------------- detach


def test_detach_moves_the_document_with_its_history(window, models, qtbot):
    tab = window.open_path(models[0])
    window.open_path(models[1])
    _edit(tab)
    new = window.detach_tab(tab)
    assert window.documents.count() == 1 and new.documents.all_tabs() == [tab]
    assert new.current_tab() is tab and new.docs.doc is tab.docs.doc
    assert tab.window() is new
    new.docs.undo()  # the undo history moved with the tab
    assert tab.docs.doc.value["sistema"] == "MULTIFASICO" and not tab.is_dirty_now()
    # The old window no longer reacts to the moved tab.
    _edit(tab, "INJETOR")
    assert not window.documents.is_marked_unsaved(0)
    assert new.documents.is_marked_unsaved(0)
    new.docs.undo()


def test_closed_second_window_ignores_app_wide_signals(window, models, qtbot):
    """H2: a closed window's slots are dropped; app-wide signals raise nothing afterwards."""
    from marlim3_ui.core.jobs import Job

    window.open_path(models[0])
    tab = window.open_path(models[1])
    new = window.detach_tab(tab)
    new.close()
    new.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(new)
    errors = []
    old_hook, sys.excepthook = sys.excepthook, lambda *a: errors.append(a)
    try:
        svc = services()
        svc.error.emit("x")
        svc.notice.emit("x")
        svc.progress.emit("tool", "x")
        svc.jobsChanged.emit(Job("j", str(models[1]), str(models[1].parent / "b"), {"id": "x"}))
        svc.toolStateChanged.emit()
        svc.settingsChanged.emit()
        svc.jobOutput.emit("id", "stdout", "x")
        QApplication.processEvents()
    finally:
        sys.excepthook = old_hook
    assert errors == []


# ---------------------------------------------------------------- engine choice


def test_engine_choice_applies_to_every_tab(window, models):
    from marlim3_ui.core import settings as settings_mod

    engines = [settings_mod.Engine("a", "A", "/x/a", default=True), settings_mod.Engine("b", "B", "/x/b")]
    services().apply_settings(settings_mod.Settings(engines=engines))
    a = window.open_path(models[0])
    assert a.runs.engine.id == "a"
    window.set_engine("b")
    b = window.open_path(models[1])
    assert a.runs.engine.id == "b" and b.runs.engine.id == "b"
    assert "B" in window.sb_engine.text()
    window.set_engine(None)
    assert b.runs.engine.id == "a"


# ---------------------------------------------------------------- session


def test_session_restores_open_tabs(window, models, prefs, qtbot):
    for p in models[:2]:
        window.open_path(p)
    window.save_session()
    for t in window.documents.all_tabs():
        window.close_tab(t)
    again = MainWindow(prefs)
    assert again.restore_session() == 2
    assert [t.path for t in again.documents.entries()] == models[:2]
    prefs.setValue("ui/restoreSession", False)
    for t in again.documents.entries():
        again.close_tab(t)
    assert again.restore_session() == 0


def test_session_restore_opens_the_model_shown_names_it_for_the_splash_screen_and_logs_its_time(
        window, models, prefs, caplog):
    window.prefs.set(pref.SESSION_FILES, [str(p) for p in models])
    again = MainWindow(prefs)
    steps = []
    with caplog.at_level(logging.INFO, logger="marlim3_ui"):
        assert again.restore_session(step=steps.append) == 3
    assert steps == [models[2].name]  # the last one, shown; the others open when first shown
    timed = [m for m in caplog.messages if m.startswith("session: ")]
    assert [re.sub(r"opened in \d+\.\d\d s$", "", m) for m in timed] == [f"session: {models[2].name} "]
    assert [type(e) for e in again.documents.entries()] == [PendingTab, PendingTab, document_tab.DocumentTab]


def _restored(prefs, paths):
    window = MainWindow(prefs)
    window.resize(1400, 850)
    window.show()
    window.prefs.set(pref.SESSION_FILES, [str(p) for p in paths])
    assert window.restore_session() == len(paths)
    return window


def test_a_restored_tab_opens_its_model_in_its_place_when_first_shown(prefs, models):
    window = _restored(prefs, models)
    docs = window.documents
    assert [docs.tabText(i) for i in range(3)] == [p.name for p in models]
    assert docs.tabToolTip(0) == str(models[0]) and docs.currentIndex() == 2
    assert window.workspace.session_paths() == [str(p) for p in models]  # in their order, opened or not
    seen = []
    docs.currentChanged.connect(lambda _i: seen.append(window.current_tab()))
    docs.setCurrentIndex(0)
    tab = docs.tab(0)
    assert isinstance(tab, document_tab.DocumentTab) and tab.path == models[0]
    assert seen == [tab]  # whoever hears of the change sees the model, never the tab standing for it
    assert window.docs.controller is tab.docs and tab.view_bar.isVisible()
    assert isinstance(docs.entry(1), PendingTab) and docs.count() == 3
    assert window.recent_files()[0] == str(models[0])  # opened: a recent file again


def test_a_restored_tab_closes_without_opening_its_model_and_opens_it_when_used(prefs, models, monkeypatch):
    window = _restored(prefs, models)
    docs = window.documents
    loaded = []
    load = window.load
    monkeypatch.setattr(window, "load", lambda path: loaded.append(path.name) or load(path))
    docs.bar.closeRequested.emit(0)  # ×: nothing to save, nothing opened
    assert [e.path for e in docs.entries()] == models[1:] and window.workspace.closed == [str(models[0])]
    assert loaded == []
    tab = window.open_path(models[1], focus=False)  # its file opened again: the tab opens it, in place
    assert docs.tab(0) is tab and tab.path == models[1] and docs.currentIndex() == 1 and loaded == ["b.mr3"]
    window.reopen_closed()
    assert isinstance(docs.entry(2), document_tab.DocumentTab) and docs.entry(2).path == models[0]
    window.close_others(docs.tab(2))  # closing never opens a model first
    assert docs.entries() == [docs.tab(0)] and loaded == ["b.mr3", "a.mr3"]


def test_the_tab_menu_of_a_restored_tab_opens_its_model(prefs, models):
    window = _restored(prefs, models)
    menu = window.build_tab_menu(0)
    assert menu is not None and window.documents.tab(0).path == models[0] and window.documents.currentIndex() == 2
    assert menu.findChild(QAction, "tab.run") is not None
    menu.deleteLater()


def test_a_restored_tab_whose_model_no_longer_opens_goes_and_the_tab_shown_stays(prefs, models):
    window = _restored(prefs, models)
    models[0].unlink()
    window.documents.setCurrentIndex(0)
    assert [e.path for e in window.documents.entries()] == models[1:]
    assert window.current_tab().path == models[2] and window.banner.isVisible()
    assert isinstance(window.documents.entry(0), PendingTab)  # its neighbour still waits


@pytest.mark.parametrize("name, kind", [("results", "ResultsPage"), ("generator", "GeneratorWindow"),
                                        ("library", "LibraryPage"), ("tools", "ToolsPage")])
def test_pages_are_built_when_first_used(window, name, kind):
    assert window.built_page(name) is None  # most of the window's build time: not built until needed
    assert window.current_page() == "simulation"
    window.show_page(name)
    page = window.built_page(name)
    assert type(page).__name__ == kind and window.pages.currentWidget() is page is getattr(window, name)
    assert window.current_page() == name
    window.show_page("simulation")
    assert getattr(window, name) is page and window.pages.indexOf(page) >= 0  # once, in its place
    assert window.pages.count() == 6


def test_a_page_used_from_code_is_built_without_being_shown(window, tmp_path):
    assert window.built_page("results") is None
    window.results.add_folders([tmp_path], quiet=True)  # dropped folders, a run's results…
    assert window.built_page("results") is window.results and window.current_page() == "simulation"


def test_a_placeholder_gives_way_in_place_shown_if_it_was_and_without_a_change_signal(qtbot):
    import shiboken6
    from PySide6.QtWidgets import QStackedWidget, QWidget

    from marlim3_ui.ui.widgets import swap_in

    stack = QStackedWidget()
    qtbot.addWidget(stack)
    first, slot, last = QWidget(), QWidget(), QWidget()
    for w in (first, slot, last):
        stack.addWidget(w)
    stack.setCurrentWidget(slot)
    changes = []
    stack.currentChanged.connect(changes.append)
    built = QWidget()
    swap_in(stack, 1, built)
    assert [stack.widget(i) for i in range(stack.count())] == [first, built, last]
    assert stack.currentWidget() is built and not changes  # the same page, for whoever listens
    other = QWidget()
    swap_in(stack, 2, other)  # one not shown: what is shown stays
    assert stack.currentWidget() is built and stack.widget(2) is other and not changes
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(slot) and not shiboken6.isValid(last)


def test_preferences_are_built_when_first_opened(window):
    assert window._preferences is None
    window.set_theme(theme.LIGHT)  # Preferências shows the theme: nothing to refill before it exists
    window.set_theme(theme.DARK)
    assert window._preferences is None
    window.open_preferences()
    assert window.preferences.isVisible() and window.settings_page is window.preferences.page
    window.preferences.close()


def test_model_tab_views_are_built_when_first_shown(window, models):
    from marlim3_ui.ui.document_parts import VIEWS
    from marlim3_ui.ui.document_tab import LAZY_VIEWS
    from marlim3_ui.ui.edit.output_view import OutputView

    tab = window.open_path(models[0])
    assert not any(name in tab.__dict__ for name in LAZY_VIEWS)  # Tramo and Tabela only, until needed
    mode = window.prefs.get(pref.THEME)
    window.set_theme("dark")  # what is not built yet is built in the theme of the moment
    window.set_language("en")
    assert "text_tree" not in tab.__dict__
    window.set_language("pt-BR")
    window.set_theme(mode)
    tab.show_view("output")
    assert isinstance(tab.output, OutputView) and tab.views.currentWidget() is tab.output
    assert tab.output_split is tab.output.split and tab.memory.splitters["output"] is tab.output.split
    assert "transients" not in tab.__dict__
    assert tab.views.count() == len(VIEWS)
    output = tab.output
    tab.show_view("overview")
    tab.show_view("output")
    assert tab.output is output  # once
    assert tab.fluids_split is not None and "fluids" in tab.__dict__  # a part builds its view
    assert tab.views.indexOf(tab.fluids) == VIEWS.index("fluids")


def test_lazy_view_takes_its_remembered_sizes(window, models, prefs):
    tab = window.open_path(models[0])
    tab.prefs.set(pref.PANE_SIZES.of("ducts"), [700, 300])
    tab.show_view("ducts")
    QApplication.processEvents()
    a, b = tab.ducts.split.sizes()
    assert a > b  # [700, 300] scaled to the space, not the default


def test_slow_updates_show_the_slug_flow_cursor_and_a_notice(window, monkeypatch):
    from marlim3_ui.core.i18n import tr
    from marlim3_ui.ui import busy
    from marlim3_ui.ui.components.toast import Toast

    frames = busy.ani_frames(busy.cursor_path(busy.CURSOR_FILE).read_bytes())
    assert len(frames) == 16
    image, hot_x, hot_y = busy.cur_image(frames[0], 32)
    assert (image.width(), hot_x, hot_y) == (32, 16, 16)
    assert busy.cur_image(frames[0], 40)[0].width() == 48 and busy.cur_image(frames[0], 99)[0].width() == 64
    cursor = busy.still_cursor()
    assert cursor.shape() == Qt.CursorShape.BitmapCursor and cursor.hotSpot() == QPoint(16, 16)
    assert busy.ani_frames(b"RIFF....WAVE") == []
    seen = []
    real = busy.busy

    def spy(*a, **k):
        seen.append((QApplication.overrideCursor() is None, a[1:] if len(a) > 1 else ()))
        return real(*a, **k)

    with real(window, "Aplicando…"):
        assert QApplication.overrideCursor() is not None
        toast = Toast.for_window(window)
        assert toast.isVisible() and toast.text() == "Aplicando…"
    assert QApplication.overrideCursor() is None and not toast.isVisible()
    from marlim3_ui.ui.shell import command_targets

    monkeypatch.setattr(command_targets, "busy", spy)
    window.set_font_size(11)
    assert seen == [(True, (tr("notice.applyingLook"),))]
    window.set_font_size(0)


def test_splash_screen_says_what_the_about_box_says():
    from marlim3_ui.ui.splash import Splash, about_html, about_parts

    dev, versions, text = about_parts()
    assert versions in about_html() and text in about_html()
    splash = Splash()
    splash.step("Abrindo x.mr3 (1 de 2)…")
    assert splash.message() == "Abrindo x.mr3 (1 de 2)…" and not splash.pixmap().isNull()
    splash.close()


def test_the_splash_screen_shows_at_once():
    """Qt 6.12's splash screen waited a second when shown, for a window Qt maps only after that wait."""
    from marlim3_ui.ui.design.tokens import LIGHT_TOKENS
    from marlim3_ui.ui.splash import Splash

    splash = Splash()
    started = time.perf_counter()
    splash.show()
    assert time.perf_counter() - started < 0.5 and splash.isVisible()
    splash.step("x")
    assert splash.grab().toImage().pixelColor(40, 3).name() == LIGHT_TOKENS.accent  # still painted by Qt
    splash.close()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="a Linux display-less start")
def test_the_smoke_test_starts_the_app_and_prints_the_start_up_times(tmp_path):
    home = tmp_path / "home"
    (home / "runtime").mkdir(parents=True, mode=0o700)
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
           "XDG_DATA_HOME": str(home / "data"), "XDG_CACHE_HOME": str(home / "cache"),
           "XDG_RUNTIME_DIR": str(home / "runtime"), "QT_QPA_PLATFORM": "offscreen",
           "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    done = subprocess.run([sys.executable, "-m", "marlim3_ui", "--smoke-test"], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    line = next((t for t in done.stdout.splitlines() if t.startswith("start-up: ")), done.stdout)
    m = re.fullmatch(r"start-up: ready in (\d+\.\d\d) s \((.+); seconds since (the launch|the start of main\(\))\)",
                     line)
    assert m, line
    marks = dict((name, float(t)) for name, t in (part.rsplit(" ", 1) for part in m[2].split(", ")))
    phases = ["qt", "services", "splash", "theme", "imports", "window"]
    assert list(marks) == (["python", *phases] if m[3] == "the launch" else phases)
    assert list(marks.values()) == sorted(marks.values()) and marks["window"] <= float(m[1])
    assert marks["splash"] - marks["services"] < 0.6  # a second more before Splash skipped Qt's wait
    log = home / "data" / "Marlim3" / "Marlim 3" / "logs" / "marlim3-ui.log"
    assert line in log.read_text(encoding="utf-8")
    drawn = next((t for t in done.stdout.splitlines() if t.startswith("3D view: ")), done.stdout)
    assert drawn == "3D view: simple drawing" or drawn.startswith("3D view: OpenGL ")  # with a display that has it


# ---------------------------------------------------------------- single instance


def test_second_launch_hands_files_over(qtbot, tmp_path):
    name = f"marlim3-test-{uuid.uuid4().hex[:8]}"
    received = []
    server = single_instance.InstanceServer(lambda o, b: received.append((o, b)), name)
    assert server.listen()
    try:
        model = tmp_path / "m.mr3"
        model.write_text("{}")
        code = "import sys; from marlim3_ui.ui import single_instance as s; " \
               "print('ready', flush=True); print(s.hand_over([sys.argv[1]], [], sys.argv[2]))"
        launch = subprocess.Popen([sys.executable, "-c", code, str(model), name], text=True, stdout=subprocess.PIPE,
                                  env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])})
        assert launch.stdout.readline().strip() == "ready"
        time.sleep(2.5)  # this program is busy (a large model opens): the other waits for it
        qtbot.waitUntil(lambda: bool(received), timeout=10000)
        assert received == [([str(model.resolve())], [])]
        qtbot.waitUntil(lambda: launch.poll() is not None, timeout=10000)
        assert launch.stdout.read().strip() == "True"
    finally:
        server.close()
    assert not single_instance.hand_over([], [], f"marlim3-test-{uuid.uuid4().hex[:8]}")


def test_server_name_is_stable_per_user():
    assert single_instance.server_name() == single_instance.server_name()
    assert single_instance.server_name().startswith("marlim3-ui-")


# ---------------------------------------------------------------- icons


def test_icons_are_bundled_and_recoloured(qapp):
    names = icons.names()
    for required in ("inicio", "gerenciadorSimulacoes", "resultados", "ferramentas", "configuracoes", "execucao"):
        assert required in names
    dark = icons.pixmap("execucao", 24, "#ff0000", "#000000").toImage()
    light = icons.pixmap("execucao", 24, "#00ff00", "#000000").toImage()
    assert not dark.isNull() and dark.size().width() == 24
    assert dark != light
    assert not icons.icon("inicio").isNull()


# ---------------------------------------------------------------- document workspace (Phase 2)


def test_document_layout_explorer_views_inspector(window, models):
    tab = window.open_path(models[0])
    assert tab.current_view() == "overview"
    assert tab.panel_visible("explorer") and tab.panel_visible("inspector")
    assert list(tab.kind.views) == ["overview", "steady", "ducts", "sections", "fluids", "transients", "output",
                                    "summary", "table", "text"]
    for name in tab.kind.views:
        tab.show_view(name)
        assert tab.views.currentWidget() is tab.view(name) and tab.view_buttons[name].isChecked()
        assert tab.panels_btn.isVisibleTo(tab)  # the timeline pane is above every view
    # One Árvore / Edição / Ajuda Contextual, shown by Visão Geral and Tabela in turn.
    tab.show_view("overview")
    assert tab.workbench.parent() is tab.overview.slot
    assert tab.overview.isAncestorOf(tab.tree) and tab.overview.isAncestorOf(tab.inspector)
    assert tab.overview.isAncestorOf(tab.xy.xy) and tab.overview.isAncestorOf(tab.xy.ambient)
    tab.show_view("table")
    assert tab.table_view.isAncestorOf(tab.table) and not tab.overview.isAncestorOf(tab.tree)


def test_inspector_follows_the_selection(window, models):
    tab = window.open_path(models[0])
    window.docs.select("/dutosProducao/0")
    assert tab.inspector.card.values["path"].text().endswith("dutosProducao/0")
    window.docs.set_help("/dutosProducao/0/angulo")
    model = tab.inspector.properties.model
    assert model.current >= 0 and model.rows[model.current].path == "dutosProducao[].angulo"


def test_panel_toggle_follows_in_every_tab_and_new_tabs(window, models, prefs):
    a = window.open_path(models[0])
    b = window.open_path(models[1])
    b.set_panel_visible("explorer", False)
    assert not a.panel_visible("explorer")
    assert not window.commands.action("view.explorer").isChecked()
    c = window.open_path(models[2])
    assert not c.panel_visible("explorer")  # remembered in the preferences
    window.commands.action("view.explorer").trigger()
    assert all(t.panel_visible("explorer") for t in (a, b, c))
    window.commands.action("view.inspector").trigger()
    assert not any(t.panel_visible("inspector") for t in (a, b, c))
    assert prefs.value("layout/inspector") in (False, "false")


def test_hiding_a_panel_applies_table_drafts(window, models):
    tab = window.open_path(models[0])
    flushed = []
    tab.docs.register_flusher(lambda: flushed.append(1))
    tab.set_panel_visible("inspector", False)
    assert flushed


def test_parse_error_banner_offers_text_and_file_actions(window, tmp_path):
    f = tmp_path / "bad.mr3"
    f.write_text('{"a": 1,}')
    tab = window.open_path(f)
    assert tab.banner.isVisible()
    buttons = [tab.banner.extra.itemAt(i).widget() for i in range(tab.banner.extra.count())]
    assert buttons[0].text() == main_window.tr("doc.gotoText")
    menu_texts = [a.text() for a in buttons[1].menu().actions()]
    assert main_window.tr("doc.openExternal") in menu_texts and main_window.tr("doc.reveal") in menu_texts
    buttons[0].click()
    assert tab.current_view() == "text"


# ---------------------------------------------------------------- bottom panel


def test_bottom_panel_toggles_and_remembers(window, prefs):
    assert not window.bottom.isVisible()
    window.commands.action("view.bottom").trigger()
    assert window.bottom.isVisible() and prefs.value("layout/bottom") in (True, "true")
    window.bottom.close_btn.click()
    assert not window.bottom.isVisible()


def test_problems_follow_the_current_tab(window, models, tmp_path):
    bad = tmp_path / "p.mr3"
    bad.write_text('{"sistema": "MULTIFASICO", "dutosProducao": [{"id": 0, "idCorte": 9}]}')
    clean = window.open_path(models[0])
    clean_count = window.bottom.problem_count
    broken = window.open_path(bad)
    assert window.bottom.problem_count > clean_count
    assert f"({window.bottom.problem_count})" in window.bottom.tabs.tabText(0)
    assert window.problems_btn.text() == str(window.bottom.problem_count) and not window.problems_btn.icon().isNull()
    window.documents.setCurrentWidget(clean)
    assert window.bottom.problem_count == clean_count
    window.documents.setCurrentWidget(broken)
    window.toggle_problems()
    assert window.bottom.isVisible() and window.bottom.tabs.currentWidget() is window.bottom.problems
    item = window.bottom.problems.topLevelItem(0)
    texts = [a.text() for a in window.bottom.build_problems_menu(item).actions()]
    assert texts == [main_window.tr(k) for k in ("problems.goto", "problems.copy", "problems.copyAll")] + [
        "", main_window.tr("menu.check")]
    window.bottom.problems._go(item)
    assert broken.current_view() == "text"
    window.bottom.copy_all_problems()
    assert QApplication.clipboard().text().count("\n") == max(0, window.bottom.problem_count - 1)


def test_jobs_list_menu_and_log_tail(window, models, tmp_path):
    from marlim3_ui.core.jobs import Job

    out = tmp_path / "out"
    out.mkdir()
    (out / "run.log").write_text("linha 1\nlinha 2 ok\n")
    job = Job("j1", str(models[0]), str(out), {"id": "a", "name": "A"}, state="completed",
              startedAt="2026-11-29T10:00:00")
    services().jobs.jobs[job.id] = job
    window.bottom.jobs.refresh()
    assert window.bottom.jobs.topLevelItemCount() == 1
    assert window.bottom.jobs.topLevelItem(0).text(1) == models[0].name
    texts = [a.text() for a in window.bottom.jobs.build_menu(job).actions() if a.text()]
    assert main_window.tr("jobs.viewLog") in texts and main_window.tr("jobs.openResults") in texts
    stop = next(a for a in window.bottom.jobs.build_menu(job).actions() if a.text() == main_window.tr("jobs.stop"))
    assert not stop.isEnabled()  # finished jobs cannot be stopped
    window.set_bottom_visible(True)
    window.bottom.show_log("j1")
    assert "linha 2 ok" in window.bottom.log.view.toPlainText()
    del services().jobs.jobs[job.id]


# ---------------------------------------------------------------- no VS Code leftovers


def test_no_vs_code_wording_in_the_interface():
    from marlim3_ui.core import i18n

    for lang in i18n.LANGUAGES:
        i18n.set_language(lang)
        catalogue = i18n.catalogue(lang)
        for key, text in catalogue.items():
            low = text.lower()
            assert "vs code" not in low and "webview" not in low and "nativo" not in low, key
    i18n.set_language("pt-BR")


def test_settings_form_keeps_hidden_legacy_key(window):
    from marlim3_ui.core import settings as settings_mod

    page = window.settings_page
    assert not hasattr(page, "hide_panel")
    page.load(settings_mod.Settings(hidePanelOnFocus=False))
    assert page.value().hidePanelOnFocus is False  # still written back to the shared JSON


# ---------------------------------------------------------------- plots (Phase 3)


def _texts(menu) -> list[str]:
    out = []
    for a in menu.actions():
        if a.menu() is not None:
            out.append(a.menu().title())
        elif a.text():
            out.append(a.text())
    return out


@pytest.fixture
def chart(qtbot, prefs):
    from marlim3_ui.ui.charts import MultiAxisPlot

    plot = MultiAxisPlot(log_y=True, export_name="teste")
    qtbot.addWidget(plot)
    plot.resize(600, 400)
    plot.show()
    plot.reset("Comprimento", "m")
    plot.add_curve([0, 1, 2], [10, 20, 30], "bar", "Pressão", "#ff0000")
    plot.add_curve([0, 1, 2], [1, 2, 3], "°C", "Temperatura", "#00ff00")
    plot.finish()
    qtbot.waitExposed(plot)
    return plot


def test_plot_menu_has_the_common_items(chart):
    texts = _texts(chart.build_menu())
    for key in ("plot.copyImage", "plot.copyData", "plot.saveImage", "plot.exportCsv", "plot.resetZoom",
                "plot.fitY", "plot.mode", "plot.grid", "plot.legend", "plot.crosshair", "plot.logY"):
        assert main_window.tr(key) in texts, key
    from marlim3_ui.ui.plotting import PlotView

    plain = PlotView()
    assert main_window.tr("plot.logY") not in _texts(plain.build_menu())  # only where it makes sense
    plain.deleteLater()


def test_plot_copy_image_and_data(chart, tmp_path):
    QApplication.clipboard().clear()
    chart.copy_image()
    assert not QApplication.clipboard().image().isNull()
    chart.copy_data()
    lines = QApplication.clipboard().text().splitlines()
    shown = ["Pressão · x (m)", "Pressão · y (bar)", "Temperatura · x (m)", "Temperatura · y (°C)"]  # units shown
    assert lines[0].split("\t") == shown
    assert lines[1].split("\t") == ["0", "10", "0", "1"] and len(lines) == 4
    out = tmp_path / "c.csv"
    from marlim3_ui.ui import plot_menu

    plot_menu.write_csv(str(out), chart.table())  # the one writer (``core.dat``), with Excel's mark
    assert out.read_text(encoding="utf-8-sig").splitlines()[2] == "1;20;1;2"


def test_plot_reset_zoom_restores_auto_range(chart):
    vb = chart.getPlotItem().getViewBox()
    vb.setRange(xRange=(5, 6), yRange=(100, 200), padding=0)
    assert vb.viewRange()[0][0] >= 5
    chart.reset_zoom()
    x0, x1 = vb.viewRange()[0]
    assert x0 <= 0 and x1 >= 2


def test_plot_series_hide_only_and_show_all(chart):
    p, t = chart.named_curves()
    chart.only_series(t)
    assert not p.isVisible() and t.isVisible()
    assert main_window.tr("plot.showAll") in _texts(chart.build_menu())
    chart.show_all_series()
    assert p.isVisible() and t.isVisible()
    # The curve under the pointer gets its own items.
    vb = p.getViewBox()
    scene_pos = vb.mapViewToScene(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(1, 20))
    assert chart.curve_at(scene_pos) is p
    texts = _texts(chart.build_menu(scene_pos))
    assert "Pressão" in texts and main_window.tr("plot.hideSeries") in texts


def test_plot_modes_grid_crosshair_and_log(chart):
    chart.set_mouse_mode(True)
    assert chart.mouse_mode_rect()
    chart.set_grid(False)
    assert not chart.grid_on
    chart.set_crosshair(True)
    assert "Pressão: 20" in chart.crosshair.readout(1.1)
    chart.set_crosshair(False)
    chart.set_log_y(True)
    assert chart.getPlotItem().getAxis("left").logMode
    chart.set_log_y(False)


def test_plot_toolbar_has_the_five_tools_and_shows_over_the_chart(chart):
    from marlim3_ui.ui.plot_toolbar import TOOLS

    bar = chart.toolbar
    assert list(bar.buttons) == [k for k, *_r in TOOLS]
    for key, _icon, label, checkable in TOOLS:
        b = bar.buttons[key]
        assert b.toolTip() == main_window.tr(label) == b.accessibleName() and b.isCheckable() == checkable
    bar.hide()  # until the pointer comes over the chart (or the focus into it)
    QApplication.sendEvent(chart, QEvent(QEvent.Type.Enter))
    assert bar.isVisible() and bar.geometry().right() < chart.width() and bar.y() < 20  # top-right corner
    vb = chart.getPlotItem().getViewBox()
    vb.setRange(xRange=(5, 6), yRange=(100, 200), padding=0)
    bar.buttons["fit"].click()
    assert vb.viewRange()[0][0] <= 0 <= 2 <= vb.viewRange()[0][1]


def test_plot_toolbar_tracks_the_nearest_point_with_x_and_y(chart):
    from PySide6.QtCore import QPointF

    chart.set_crosshair(True)
    chart.toolbar.buttons["track"].click()
    assert chart.tracker.on and not chart.crosshair.on  # one readout at a time
    pressure, temperature = chart.named_curves()
    chart.set_series_visible(temperature, False)  # the two lines lie on each other, each on its own axis
    vb = pressure.getViewBox()
    near = vb.mapViewToScene(QPointF(1.1, 20.5))
    chart.tracker.moved(near)
    dot, label = chart.tracker.items
    assert label.toPlainText().splitlines() == ["Pressão", "Comprimento = 1 m", "y = 20 bar"]
    assert list(dot.data["x"]) == [1] and dot.getViewBox() is vb
    chart.set_axis_unit(chart.getPlotItem().getAxis("bottom"), "km")
    chart.tracker.moved(near)
    assert "Comprimento = 0.001 km" in chart.tracker.items[1].toPlainText()  # in the units shown
    chart.set_axis_unit(chart.getPlotItem().getAxis("bottom"), None)
    chart.set_crosshair(True)
    assert not chart.tracker.on and not chart.toolbar.buttons["track"].isChecked() and not chart.tracker.items


def test_plot_toolbar_markers_and_copies(chart):
    curves = chart.named_curves()
    chart.toolbar.buttons["markers"].click()
    assert chart.markers and all(c.opts["symbol"] == "o" for c in curves)
    texts = _texts(chart.build_menu())
    assert main_window.tr("plot.markers") in texts and main_window.tr("plot.track") in texts
    chart.toolbar.buttons["markers"].click()
    assert all(c.opts["symbol"] is None for c in curves)
    chart.set_markers(True)
    added = chart.add_curve([0, 1], [5, 6], "bar", "Nova", "#0000ff")
    assert added.opts["symbol"] == "o"  # drawn while markers are on
    chart.set_markers(False)
    assert added.opts["symbol"] is None
    QApplication.clipboard().clear()
    chart.toolbar._show()
    chart.toolbar.buttons["copy-image"].click()
    image = QApplication.clipboard().image()
    assert not image.isNull() and chart.toolbar.isVisible()  # left out of the copy, shown again
    chart.toolbar.buttons["copy-data"].click()
    assert QApplication.clipboard().text().splitlines()[0].startswith("Pressão · x (m)\tPressão · y (bar)")


def test_xy_menu_offers_actions_for_the_object_under_the_pointer(window, models, qtbot):
    tab = window.open_path(models[0])
    tab.show_view("overview")
    xy = tab.overview.xy
    qtbot.waitUntil(lambda: bool(xy.icons), timeout=5000)
    xy.relayout_icons()
    icon = next(i for i in xy.icons if i.accessory.pointer == "/fonteGasLift/0")
    pos = icon.sceneBoundingRect().center()
    assert xy.pointer_at(pos) == "/fonteGasLift/0"
    menu = xy.plot.build_menu(pos)
    texts = _texts(menu)
    for key in ("xy.menu.editTable", "xy.menu.reveal", "xy.menu.gotoText", "xy.menu.fit", "plot.copyImage"):
        assert main_window.tr(key) in texts
    assert main_window.tr("plot.hideSeries") not in texts  # ducts are not series
    next(a for a in menu.actions() if a.text() == main_window.tr("xy.menu.editTable")).trigger()
    assert tab.current_view() == "table" and window.docs.selection == "/fonteGasLift/0"


def test_full_xy_menu_has_projection_and_colouring(window, models):
    tab = window.open_path(models[0])
    menu = tab.xy.xy.plot.build_menu()
    subs = {a.menu().title(): a.menu() for a in menu.actions() if a.menu() is not None}
    assert main_window.tr("xy.cells") in _texts(menu)
    proj = next(m for t, m in subs.items() if t.startswith(main_window.tr("xy.projection").rstrip(": ")))
    proj.actions()[1].trigger()
    assert tab.xy.projection.currentIndex() == 1


def test_section_drawing_menu(window, models):
    tab = window.open_path(models[0])
    tab.show_view("sections")
    texts = _texts(tab.sections.drawing.build_context_menu(None))
    assert texts == [main_window.tr("plot.copyImage"), main_window.tr("plot.saveImage")]


# ---------------------------------------------------------------- other context menus (Phase 3)


def test_table_menu_cell_row_default_help_and_text(window, models):
    tab = window.open_path(models[0])
    window.docs.select("/dutosProducao/0")
    table = tab.table
    keys = [table.model.data(table.model.index(r, 0), Qt.ItemDataRole.EditRole) for r in range(table.model.rowCount())]
    row = keys.index("angulo")
    pos = table.view.visualRect(table.model.index(row, 1)).center()
    menu = table.build_context_menu(pos)
    texts = _texts(menu)
    for key in ("table.copyCell", "table.copyRow", "table.copy", "table.paste", "table.showHelp", "table.gotoText"):
        assert main_window.tr(key) in texts, key
    assert any(t.startswith(main_window.tr("table.restoreDefault")) for t in texts)
    next(a for a in menu.actions() if a.text() == main_window.tr("table.copyRow")).trigger()
    assert QApplication.clipboard().text().startswith("angulo\t")
    tab.set_panel_visible("inspector", False)
    next(a for a in menu.actions() if a.text() == main_window.tr("table.showHelp")).trigger()
    assert tab.panel_visible("inspector") and window.docs.help_pointer == "/dutosProducao/0/angulo"
    next(a for a in menu.actions() if a.text() == main_window.tr("table.gotoText")).trigger()
    assert tab.current_view() == "text"


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
def test_resting_on_a_key_of_the_text_describes_that_key(window, tmp_path, monkeypatch, line_end):
    """The request for a tooltip comes in the editor's coordinates, with the column of the line numbers in them:
    the help was of what is that far to the right. The menu took the place in the editor for the one in the file."""
    from PySide6.QtGui import QHelpEvent
    from marlim3_ui.ui.edit import text_view

    f = tmp_path / "m.mr3"
    keys = ("rugosidade", "id", "diametroInterno")
    rows = [f'      "{key}": 0,' for key in keys]
    lines = ["{", '  "secaoTransversal": [', "    {", *rows, '      "anular": false', "    }", "  ]", "}"]
    f.write_bytes(line_end.join(lines).encode("utf-8"))
    tab = window.open_path(f)
    tab.show_view("text")
    QApplication.processEvents()
    edit, asked = tab.text.edit, []
    assert edit.viewport().mapTo(edit, QPoint(0, 0)).x() > 0  # the line numbers
    monkeypatch.setattr(text_view, "help_tooltip", lambda _help, pointer: asked.append(pointer) or pointer)
    for key in keys:
        cursor = edit.textCursor()
        cursor.setPosition(edit.toPlainText().index(f'"{key}"') + 2)
        pos = edit.cursorRect(cursor).center()
        QApplication.sendEvent(edit.viewport(), QHelpEvent(QEvent.Type.ToolTip, pos, edit.viewport().mapToGlobal(pos)))
        assert asked[-1:] == [f"/secaoTransversal/0/{key}"]
        assert tab.text.pointer_at(pos) == asked[-1]


def test_text_menu_formats_and_reveals(window, tmp_path):
    f = tmp_path / "m.mr3"
    f.write_text('{"sistema": "MULTIFASICO", "a": [1, 2]}')
    tab = window.open_path(f)
    tab.show_view("text")
    view = tab.text
    assert view.format_json()
    assert view.edit.toPlainText().startswith('{\n  "sistema": "MULTIFASICO"')
    window.docs.undo()  # an ordinary, undoable edit
    assert window.docs.doc.text == '{"sistema": "MULTIFASICO", "a": [1, 2]}'
    view._load()
    cursor = view.edit.textCursor()
    cursor.setPosition(view.edit.toPlainText().index("MULTI"))
    pos = view.edit.cursorRect(cursor).center()
    assert view.pointer_at(pos) == "/sistema"
    texts = _texts(view.build_context_menu(pos))
    assert main_window.tr("text.format") in texts and main_window.tr("text.reveal") in texts
    tab.set_panel_visible("explorer", False)
    tab.text_split.set_collapsed("tree", True)
    view.reveal_in_tree("/a")  # Texto's own Árvore opens; the workbench one is left as it was
    assert window.docs.selection == "/a" and not tab.text_split.is_collapsed("tree")
    assert not tab.panel_visible("explorer")
    assert tab.text_tree.view.currentIndex().data(Qt.UserRole + 1) == "/a"


def test_batch_and_job_menus(window, models, tmp_path):
    from marlim3_ui.core.jobs import Job
    from marlim3_ui.ui.simulation_page import job_command

    page = window.simulation
    services().add_to_batch([str(models[0]), str(models[1])])
    first = page.vm.batch.index(0)
    page.batch_list.setCurrentIndex(first)
    texts = _texts(page.batch_panel.build_menu(page.batch_list.visualRect(first).center()))
    for key in ("batch.menu.runSelected", "batch.menu.open", "doc.reveal", "batch.remove", "batch.menu.clear"):
        assert main_window.tr(key) in texts

    job = Job("j9", str(models[0]), str(tmp_path), {"id": "a", "name": "A", "executable": "/opt/m3"},
              state="completed", startedAt="2026-11-30T09:00:00", args=["/opt/m3", "caso com espaço.json"])
    services().jobs.jobs[job.id] = job
    page.filter.setCurrentIndex(page.filter.findData("all"))
    page.vm.runs.reload()
    menu = page.status_panel.build_menu(page.table.visualRect(page.vm.runs.index(0, 0)).center())
    texts = _texts(menu)
    for key in ("jobs.stop", "jobs.viewLog", "jobs.openResults", "jobs.copyCommand", "jobs.hide"):
        assert main_window.tr(key) in texts
    quote = '"' if sys.platform.startswith("win") else "'"
    assert job_command(job) == f"/opt/m3 {quote}caso com espaço.json{quote}"
    next(a for a in menu.actions() if a.text() == main_window.tr("jobs.hide")).trigger()
    assert job.hidden and page.vm.runs.rowCount() == 0
    del services().jobs.jobs[job.id]


def test_results_case_menu(window, tmp_path):
    from marlim3_ui.ui.results_page import case_model

    root = tmp_path / "res"
    for name in ("a", "b"):
        (root / name).mkdir(parents=True)
        (root / name / "TENDP-1.dat").write_text("Tempo (s);Pressao (bar) F;\n0;10;\n")
    (root / "a.mr3").write_text("{}")
    page = _folders(window)
    page.add_folders([root / "a", root / "b"])
    item = page.cases_list.item(0)
    menu = page.build_case_menu(page.cases_list.visualItemRect(item).center())
    texts = _texts(menu)
    for key in ("results.menu.hide", "results.menu.only", "results.menu.all", "jobs.openModel", "doc.reveal",
                "results.menu.remove"):
        assert main_window.tr(key) in texts
    page.only_case(page.results.cases[1])
    assert [c.checked for c in page.results.cases] == [False, True]
    page.all_cases()
    assert all(c.checked for c in page.results.cases)
    assert case_model(root / "a") == root / "a.mr3" and case_model(root / "b") is None


def test_a_value_copied_fills_the_cells_selected_of_the_cases(window, models, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtWidgets import QMessageBox

    window.open_path(models[0])
    gen = window.generator.cases
    gen.n_cols.setValue(2)
    grid = gen.grid
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    for row in (0, 1, 2):
        for col in (0, 1):
            grid.selectionModel().select(grid.model().index(row, col), QItemSelectionModel.SelectionFlag.Select)
    QApplication.clipboard().setText("7")
    grid.paste_cells()
    assert not any(gen.cells(0))  # not agreed
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    grid.paste_cells()
    assert gen.cells(0)[:4] == ["7", "7", "7", ""] and gen.cells(1)[:3] == ["7"] * 3
    grid.clearSelection()
    rows = grid.rowCount()
    grid.setCurrentCell(rows - 1, 0)
    QApplication.clipboard().setText("1\n2\n3")
    grid.paste_cells()  # past the last row: more rows
    assert grid.rowCount() == rows + 2 and gen.cells(0)[rows - 1:rows + 2] == ["1", "2", "3"]


def test_generator_column_menu(window, models):
    window.open_path(models[0])
    gen = window.generator.cases
    gen.n_cols.setValue(2)
    gen.set_cell(0, 0, "1")
    gen.set_cell(1, 0, "2")
    gen.columns[0]["path"] = "/sistema"
    gen.duplicate_column(0)
    assert len(gen.columns) == 3 and gen.n_cols.value() == 3 and gen.grid.columnCount() == 3
    assert gen.cells(1)[:2] == ["1", "2"] and gen.columns[1]["path"] == "/sistema"
    gen.remove_column(0)
    assert len(gen.columns) == 2 and gen.cells(0)[:2] == ["1", "2"]
    texts = _texts(gen.build_grid_menu(gen.grid.visualItemRect(gen.grid.item(0, 0)).center()))
    for key in ("table.copy", "table.paste", "gen.menu.clear", "gen.menu.sequence", "gen.menu.duplicate",
                "gen.menu.remove"):
        assert main_window.tr(key) in texts


# ---------------------------------------------------------------- pages (Phase 4)


def test_simulation_page_is_one_layout(window, models, tmp_path):
    from marlim3_ui.core.jobs import Job

    page = window.simulation
    assert not hasattr(page, "sub")  # no Simular / Lote / Logs sub-tabs any more
    assert page.batch_panel.isAncestorOf(page.batch_list) and page.batch_panel.isAncestorOf(page.case_edit)
    assert page.log_panel.isAncestorOf(page.log_view)
    window.open_path(models[0])
    window.add_current_to_batch()
    assert window.current_page() == "simulation" and page.vm.batch.rowCount() == 1
    # Selecting a run in the status table shows its log below.
    out = tmp_path / "out"
    out.mkdir()
    (out / "simulacao.log").write_text("passo 1\npasso 2\n")
    job = Job("j5", str(models[0]), str(out), {"id": "a", "name": "A"}, state="failed",
              startedAt="2026-11-30T10:00:00")
    services().jobs.jobs[job.id] = job
    page.vm.runs.reload()
    page.table.selectRow(0)
    assert page.log_job.currentData() == "j5" and "passo 2" in page.log_view.toPlainText()
    del services().jobs.jobs[job.id]


def test_simulation_buttons_follow_the_case_and_the_runs(window, models, tmp_path):
    from marlim3_ui.core.jobs import Job

    page = window.simulation
    page.case_edit.clear()
    assert not page.run_btn.isEnabled() and not page.stop_btn.isEnabled()  # no case chosen
    assert not page.run_batch_btn.isEnabled() and not page.stop_batch_btn.isEnabled()  # empty batch
    page.case_edit.setText(str(models[0]))
    assert page.run_btn.isEnabled() and not page.stop_btn.isEnabled()  # nothing runs
    services().add_to_batch([str(models[0]), str(models[1])])
    assert page.run_batch_btn.isEnabled() and not page.stop_batch_btn.isEnabled()
    job = Job("j7", str(models[1]), str(tmp_path / "out"), {"id": "a", "name": "A"}, state="running",
              startedAt="2026-12-01T10:00:00")
    services().jobs.jobs[job.id] = job
    services().jobsChanged.emit(job)
    assert page.stop_batch_btn.isEnabled()  # a case of the batch runs
    assert not page.stop_btn.isEnabled()  # but not the chosen case
    page.case_edit.setText(str(models[1]))
    assert page.stop_btn.isEnabled()
    job.state = "completed"
    services().jobsChanged.emit(job)
    assert not page.stop_btn.isEnabled() and not page.stop_batch_btn.isEnabled()
    del services().jobs.jobs[job.id]


def test_empty_batch_shows_a_drop_zone(window, models):
    page, panel = window.simulation, window.simulation.batch_panel
    window.show_page("simulation")
    services().clear_batch()
    QApplication.processEvents()
    assert panel.stack.currentWidget() is panel.empty and not page.batch_count.isVisible()
    assert panel.acceptDrops()
    services().add_to_batch([str(models[0])])
    QApplication.processEvents()
    assert panel.stack.currentWidget() is page.batch_list and page.batch_count.isVisible()
    count, listing, run = (page.batch_count.geometry(), panel.stack.geometry(), page.run_batch_btn.geometry())
    assert listing.bottom() < count.top() and count.bottom() < run.top()  # between the list and the buttons
    assert not panel.remove_batch_btn.isEnabled()  # nothing selected
    page.batch_list.selectAll()
    assert panel.remove_batch_btn.isEnabled()
    services().clear_batch()


def test_results_controls_sit_beside_the_chart(window):
    page = _folders(window)
    assert page.split.widget(0) is page.cases_panel  # cases (and import) on the left
    assert page.cases_panel.isAncestorOf(page.import_files_btn) and page.cases_panel.isAncestorOf(page.folder_edit)
    assert list(page.summary.stack.panes) == ["details"]  # Resumo permanente: Dados only, no chart options
    assert not page.summary.findChildren(QCheckBox)  # no "Mostrar marcadores" left over
    for view in (page.trends, page.profiles):
        # Produção, Serviço and Opções: three resizable panes beside the chart
        assert view.split.widget(1) is view.panes and list(view.panes.panes) == ["production", "service", "options"]
        assert all(box.isAncestorOf(box.variables) and box.isAncestorOf(box.filter) for box in view.boxes.values())
        assert view.options_panel.isAncestorOf(view.display) and view.options_panel.isAncestorOf(view.markers)
    assert page.trends.options_panel.isAncestorOf(page.trends.x_axis)
    assert page.profiles.chart.isAncestorOf(page.profiles.slider)  # the time slider sits above the chart


def test_results_options_pane_shows_all_its_controls(window, qtbot, tmp_path):
    from PySide6.QtWidgets import QScrollArea

    window.resize(1480, 900)
    window.show_page("results")
    page = _folders(window)
    case = tmp_path / "caso"
    case.mkdir()
    (case / "TENDP-1.dat").write_text("# Rotulo = PDG\nTempo (s);Pressao (bar) F;\n0;10;\n60;11;\n")
    page.add_folders([case])  # the charts show once there is a case
    for view in (page.trends, page.profiles):
        page.tabs.setCurrentWidget(view)
        view.options_drawer.open()  # Opções slides in over the chart
        qtbot.wait(200)
        assert view.options_drawer.drawer.isVisible() and view.options_drawer.button.isChecked()
        scroll = view.options_panel.findChild(QScrollArea)
        assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        assert scroll.widget().minimumSizeHint().width() <= scroll.viewport().width()  # nothing cut on the right
        assert scroll.viewport().height() >= scroll.widget().sizeHint().height(), type(view).__name__
        assert not scroll.verticalScrollBar().isVisible()
    # The labels sit beside their fields, and follow the language.
    label, _key = page.trends.option_labels[0]
    assert label.buddy() is page.trends.x_axis
    assert abs(label.geometry().center().y() - page.trends.x_axis.geometry().center().y()) <= 2
    window.set_language("en")
    assert [label.text() for label, _key in page.trends.option_labels] == ["X axis", "Display"]
    window.set_language("pt-BR")
    for view in (page.trends, page.profiles):
        view.options_drawer.panes.set_collapsed("options", True)  # the pane's own toggle closes it
        assert view.options_drawer.drawer.isHidden() and not view.options_drawer.button.isChecked()


def test_results_empty_state_recent_folders_and_swatches(window, tmp_path, prefs):
    from marlim3_ui.app import preferences as pref
    from marlim3_ui.ui.results_parts import swatch

    page = _folders(window)
    for case in list(page.results.cases):
        page.results.remove(case)
    page._render_cases()
    assert page.views.currentWidget() is page.empty and page.empty.acceptDrops()
    folders = []
    for name in ("a", "b"):
        f = tmp_path / name
        f.mkdir()
        (f / "TENDP-1.dat").write_text("# Rotulo = PDG\nTempo (s);Pressao (bar) F;\n0;10;\n60;11;\n")
        folders.append(f)
    services().prefs.set(pref.RESULTS_RECENT, [])
    page.empty.foldersChosen.emit(folders)
    assert page.views.currentWidget() is page.tabs and page.cases_list.count() == 2
    assert services().prefs.get(pref.RESULTS_RECENT)[:2] == [str(folders[1]), str(folders[0])]
    first = page.cases_list.item(0).icon().pixmap(12, 12).toImage()
    assert first == swatch(0).pixmap(12, 12).toImage()  # the first chart colour
    for case in list(page.results.cases):
        page.results.remove(case)
    page._render_cases()
    assert page.views.currentWidget() is page.empty and not page.empty.recent_title.isHidden()
    assert page.empty.recent.count() == 2


def test_results_line_hint_is_short_and_explained(window, qtbot):
    window.show_page("results")
    qtbot.wait(20)
    for box in window.results.folders.trends.boxes.values():
        label = box.count_label
        assert label.text() == main_window.tr("results.noneChosen")
        assert label.toolTip() == main_window.tr("results.noneChosen.tip")
        assert label.wordWrap() and label.height() >= label.heightForWidth(label.width())  # nothing cut off
        box.variables.addItem("Pressao (bar)")
        box.variables.item(0).setSelected(True)
        assert label.text() == main_window.tr("results.variablesChosen", n=1) and label.toolTip() == ""


def test_results_tell_a_model_never_run_from_a_missing_folder(window, models, tmp_path):
    from marlim3_ui.core import results as results_mod
    from marlim3_ui.core.jobs import Job

    window.open_path(models[0])  # never run: no job, no output folder yet
    window.show_page("results")  # Resultados reads the case when shown
    expected = results_mod.output_base(models[0], services().settings.outputDirectory)
    assert window.results.ws.cases_hint.text() == main_window.tr("results.notRunYet", path=expected)
    gone = tmp_path / "gone"  # ran once, but its output folder was deleted since
    job = Job("jg", str(models[1]), str(gone), {"id": "a", "name": "A"}, state="completed",
              startedAt="2026-12-01T10:00:00")
    services().jobs.jobs[job.id] = job
    window.open_path(models[1])
    assert window.results.ws.cases_hint.text() == main_window.tr("results.missingFolder", path=gone)
    del services().jobs.jobs[job.id]


def test_pane_splitter_fit_respects_the_other_panes(qtbot):
    from PySide6.QtWidgets import QWidget

    from marlim3_ui.ui.widgets import Panel, PaneSplitter

    sp = PaneSplitter(Qt.Vertical)
    for key in ("a", "b", "c"):
        panel = Panel(key)
        body = QWidget()
        body.setMinimumHeight(100)
        panel.body_layout.addWidget(body)
        sp.add_pane(key, panel, 0 if key == "c" else 1)
    qtbot.addWidget(sp)
    sp.resize(300, 600)
    sp.show()
    qtbot.waitExposed(sp)
    assert sp.restore([1, 2], []) is False  # wrong count: ignored
    assert sp.restore([250, 250, 100], []) is True
    total = sum(sp.sizes())  # the height less the handles
    sp.fit("c", 220)
    half, extra = divmod(total - 220, 2)
    assert sp.sizes() == [half + extra, half, 220]  # the others share the rest
    least = sp.widget(0).minimumSizeHint().height()
    sp.fit("c", 1000)  # the others keep their minimum
    assert sp.sizes() == [least, least, total - 2 * least]
    sp.set_collapsed("c", True)
    before = sp.sizes()
    sp.fit("c", 300)  # a collapsed pane is left alone
    assert sp.sizes() == before


def test_eliding_combo_box_shortens_long_items_and_explains_them(qtbot):
    from marlim3_ui.ui.widgets import ElidingComboBox

    combo = ElidingComboBox(chars=6)
    combo.addItems(["Mesmo gráfico (Serviço tracejado)", "Curto"])
    qtbot.addWidget(combo)
    combo.resize(140, combo.sizeHint().height())
    combo.show()
    long_text = combo.itemText(0)
    assert combo.minimumSizeHint().width() < combo.fontMetrics().horizontalAdvance(long_text)  # never forces width
    assert combo.elided_text().endswith("…") and combo.toolTip() == long_text
    combo.setCurrentIndex(1)
    assert combo.elided_text() == "Curto" and combo.toolTip() == ""
    combo.setCurrentIndex(0)
    combo.resize(600, combo.height())
    assert combo.elided_text() == long_text and combo.toolTip() == ""
    combo.setPlaceholderText("Escolha…")
    combo.setCurrentIndex(-1)
    assert not combo.grab().isNull()  # the placeholder is painted too


def test_generator_is_a_page_of_its_own_and_keeps_its_draft(window, models):
    window.open_path(models[0])
    tools = window.tools
    assert [tools.nav.item(i).text() for i in range(tools.nav.count())] == [
        main_window.tr(k) for k in ("conv.mr2.title", "conv.flowedit.title", "tplppl.title")]  # no generator here
    window.show_page("generator")
    page = window.generator
    assert window.current_page() == "generator" and window.activity.buttons["generator"].isChecked()
    assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == [
        main_window.tr("gen.tab.cases"), main_window.tr("ap.tab"), main_window.tr("vfp.tab")]
    page.cases.set_cell(0, 0, "42")
    window.show_page("tools")
    tools.show_tool("tplppl")
    assert tools.current_tool() == "tplppl" and tools.stack.currentWidget().isAncestorOf(tools.tplppl)
    window.show_page("generator")
    assert page.cases.cells(0)[0] == "42"


def test_tools_open_on_a_landing_with_one_card_per_tool(window, tmp_path):
    tools = window.tools
    tools.show_landing()
    assert tools.stack.currentWidget() is tools.landing and tools.current_tool() == ""
    assert list(tools.cards) == ["mr2", "flowedit", "tplppl"]
    assert not tools.home_btn.isEnabled()
    tools.cards["flowedit"].click()
    assert tools.current_tool() == "flowedit" and tools.home_btn.isEnabled()
    tools.home_btn.click()
    assert tools.current_tool() == ""


def test_converter_runs_only_with_valid_paths(window, tmp_path):
    box = window.tools.mr2
    box.source.clear()
    box.dest.clear()
    assert not box.run_btn.isEnabled() and box.problem.isHidden()  # nothing typed: no complaint yet
    box.source.setText(str(tmp_path / "missing.mr2"))
    assert not box.run_btn.isEnabled() and box.source.property("invalid")
    assert box.problem_text() == main_window.tr("conv.err.source", path=tmp_path / "missing.mr2")
    source = tmp_path / "caso.mr2"
    source.write_text("")
    box.source.setText(str(source))
    assert not box.run_btn.isEnabled()  # no destination yet
    box.dest.setText(str(tmp_path / "caso.mr3"))
    assert box.run_btn.isEnabled() and not box.source.property("invalid") and box.problem_text() == ""
    box.source.clear()
    box.dest.clear()


def test_preferences_open_as_a_dialog(window):
    assert "settings" not in window._page_widgets
    before = window.current_page()
    window.activity.buttons["settings"].click()
    assert window.preferences.isVisible() and window.current_page() == before
    assert not window.activity.buttons["settings"].isCheckable()
    page = window.settings_page
    assert page.sections.count() == 8 and page.current_section() == "general"  # … Gráficos, Unidades … and Dados salvos
    window.preferences.close()
    window.configure_engine()
    assert window.preferences.isVisible() and page.current_section() == "engines"
    assert page.pages.currentWidget().isAncestorOf(page.add_btn)
    window.preferences.close()
    texts = [a.text() for a in window.menuBar().actions()[0].menu().actions()]
    assert main_window.tr("prefs.menu") in texts


def test_preferences_footer_cards_and_engine_check(window, tmp_path):
    page = window.settings_page
    assert all(not page.sections.item(i).icon().isNull() for i in range(page.sections.count()))
    assert [b.text() for b in (page.cancel_btn, page.apply_btn, page.ok_btn)] == [
        main_window.tr(k) for k in ("common.cancel", "settings.apply", "common.ok")]
    assert [a.text() for a in page.json_menu.actions()] == [
        main_window.tr("settings.export"), main_window.tr("settings.import")]
    window.configure_engine()
    page.add_engine("A", str(tmp_path / "nada"))
    row = page.rows[-1]
    assert row.exe.property("invalid") and row.result.text() == main_window.tr("settings.engine.notFound")
    row.exe.setText(str(tmp_path))
    assert row.result.text() == main_window.tr("settings.engine.isFolder")
    exe = tmp_path / "Marlim3"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    row.exe.setText(str(exe))
    assert not row.exe.property("invalid") and row.result.text() == ""
    assert row.verify.text() == main_window.tr("settings.engine.test")
    page.cancel_btn.click()  # drops the draft and closes
    assert not services().has_draft and not window.preferences.isVisible()
    assert all(r.value().name != "A" for r in page.rows)


def test_menus_survive_garbage_collection_and_language_switch(window):
    import gc

    for lang in ("en", "pt-BR"):
        window.set_language(lang)
        gc.collect()
        titles = []
        for a in window.menuBar().actions():
            menu = a.menu()
            titles.append(menu.title())
            for sub in (x.menu() for x in menu.actions() if x.menu() is not None):
                assert sub in (window.recent_menu, window.demos_menu) or sub.actions()  # Recentes, Demos fill on open
        assert len(titles) == 6
    assert window.menuBar().actions()[0].menu().title() == main_window.tr("menu.file")


# ---------------------------------------------------------------- finish (Phase 5)


def test_every_interface_key_is_translated():
    import re

    from marlim3_ui.core import i18n

    used = set()
    for path in (REPO / "tools" / "marlim3_ui" / "ui").rglob("*.py"):
        # Whole keys only: tr("a.b") or tr("a.b", ...), not prefixes joined at run time.
        used |= set(re.findall(r'\btr\("([a-zA-Z0-9_.]+)"\s*[,)]', path.read_text(encoding="utf-8")))
    missing = sorted(k for k in used if k not in i18n.catalogue("pt-BR"))
    assert not missing, missing


def test_explorer_shows_domain_icons_on_top_level_keys(window, models):
    from marlim3_ui.ui.tree_icons import ICON_FOR_KEY

    tab = window.open_path(models[0])
    model = tab.tree.model
    root = model.index(0, 0)
    keys = {model.index(r, 0).data(): model.index(r, 0) for r in range(model.rowCount())}
    assert not keys["dutosProducao"].data(Qt.DecorationRole).isNull()
    assert ICON_FOR_KEY["dutosProducao"] == "dutos" and ICON_FOR_KEY["productionPipe"] == "dutos"
    child = model.index(0, 0, keys["dutosProducao"])
    assert child.data(Qt.DecorationRole) is None  # only the top level gets an icon
    assert root.isValid()


# ---------------------------------------------------------------- window size


MAX_MIN_WIDTH = 1280  # a 1920 px laptop at 150 % scaling; WSLg/Wayland kills a window wider than the screen


def test_window_minimum_width_fits_a_small_screen(window, tmp_path):
    deep = tmp_path / ("pasta_com_um_nome_muito_comprido_" * 6) / "modelo"
    deep.mkdir(parents=True)
    model = deep / "modelo_de_producao_com_nome_comprido.mr3"
    shutil.copy(DEMO, model)
    tab = window.open_path(model)
    for view in document_tab.VIEWS:
        tab.show_view(view)
        QApplication.processEvents()
    for page in ("simulation", "results", "tools", "models"):
        window.show_page(page)
        QApplication.processEvents()
    window.set_bottom_visible(True)
    QApplication.processEvents()
    assert window.minimumSizeHint().width() <= MAX_MIN_WIDTH
    assert window.minimumSize().width() <= MAX_MIN_WIDTH


def test_flow_layout_wraps_instead_of_widening(qapp):
    from PySide6.QtWidgets import QPushButton, QWidget

    from marlim3_ui.ui.widgets import FlowLayout

    host = QWidget()
    lay = FlowLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    buttons = [QPushButton(f"botão número {i}") for i in range(8)]
    for b in buttons[:-1]:
        lay.addWidget(b)
    lay.add_trailing(buttons[-1])
    widest = max(b.sizeHint().width() for b in buttons)
    assert lay.minimumSize().width() <= widest + 1
    one_line = lay.heightForWidth(10_000)
    assert lay.heightForWidth(widest + 20) > 3 * one_line
    host.resize(10_000, one_line)
    lay.setGeometry(host.rect())
    assert buttons[-1].geometry().right() == host.rect().right()
    assert buttons[0].geometry().left() == 0


# ---------------------------------------------------------------- round 2, phase 1: Visão Geral


def test_every_pane_collapses_restores_and_is_remembered(window, models, prefs):
    tab = window.open_path(models[0])
    QApplication.processEvents()
    panes = [(tab.xy.split, "xy"), (tab.xy.split, "ambient"), (tab.work_top, "tree"), (tab.work_top, "table"),
             (tab.work, "help")]
    for sp, key in panes:
        before = sp.sizes()[sp.indexOf(sp.panes[key])]
        sp.set_collapsed(key, True)
        QApplication.processEvents()
        size = sp.sizes()[sp.indexOf(sp.panes[key])]
        assert size < 60 < before, key  # only the header (or the rail) is left
        sp.set_collapsed(key, False)
        QApplication.processEvents()
        assert sp.sizes()[sp.indexOf(sp.panes[key])] > 60, key
    tab.xy.split.set_collapsed("ambient", True)
    tab.set_panel_visible("inspector", False)
    tab.work_top.panes["tree"].collapse_btn.click()
    assert not tab.panel_visible("explorer") and tab.work_top.panes["tree"].rail.isVisible()
    tab.work_top.panes["tree"].rail.click()
    assert tab.panel_visible("explorer")
    other = MainWindow(prefs)
    try:
        other.resize(1700, 850)
        other.show()
        again = other.open_path(models[1])
        QApplication.processEvents()
        assert again.xy.split.is_collapsed("ambient") and not again.panel_visible("inspector")
        assert again.panel_visible("explorer")
    finally:
        for t in other.documents.all_tabs():
            t.docs.doc = None
        other.deleteLater()


def test_xy_double_click_edits_beside_the_plot_and_menu_opens_tabela(window, models):
    tab = window.open_path(models[0])
    tab.work_top.set_collapsed("table", True)
    tab.overview.xy.open_table("/fonteGasLift/0")  # what a double click calls
    assert tab.current_view() == "overview" and window.docs.selection == "/fonteGasLift/0"
    assert not tab.work_top.is_collapsed("table")
    tab.overview.xy.menu_open_table("/fonteGasLift/0")
    assert tab.current_view() == "table" and tab.table_view.isAncestorOf(tab.table)


def test_section_click_draws_and_button_opens_tabela(window, models):
    tab = window.open_path(models[0])
    tab.show_view("sections")
    sections = tab.sections
    sections.table.cellClicked.emit(1, 2)
    assert tab.current_view() == "sections"
    assert sections.drawing.radii == list(sections._data[1].radii)
    button = sections.table.cellWidget(2, 0)
    assert button.toolTip() == main_window.tr("sections.openTable") and not button.icon().isNull()
    button.click()
    assert tab.current_view() == "table" and window.docs.selection == sections._data[2].pointer


def test_contextual_help_shows_descriptions_and_dash(window, models):
    tab = window.open_path(models[0])
    assert tab.inspector.raw_title == "Ajuda Contextual" and tab.tree.raw_title == "Árvore"
    assert tab.table.raw_title == "Edição"
    props = tab.inspector.properties
    shown = [c for c in range(props.model.columnCount()) if not props.view.isColumnHidden(c)]
    headers = [props.model.headerData(c, Qt.Horizontal) for c in shown]
    assert main_window.tr("help.col.description") in headers
    hh = props.view.horizontalHeader()
    assert hh.logicalIndex(len(shown) - 1) == 5  # description is the last, stretching column
    window.docs.set_help("/sistema")
    tab.inspector.card.show_help("/nao/existe", None)
    assert tab.inspector.card.values["unit"].text() == "-"
    assert tab.inspector.card.values["default"].text() == "-"


# ---------------------------------------------------------------- round 2, phase 3: Preferências


def test_first_start_uses_the_engine_beside_the_ui(window, tmp_path, monkeypatch):
    folder = tmp_path / "engine"
    folder.mkdir()
    exe = folder / ("Marlim3-v3.10.3-windows-x64.exe" if os.name == "nt" else "Marlim3-v3.10.3-linux-x64")
    exe.write_text("x")
    monkeypatch.setenv("MARLIM3_ENGINE_DIR", str(folder))
    svc = services()
    assert not svc.settings.engines
    engine = svc.ensure_local_engine()
    assert engine is not None and engine.name == "3.10.3" and engine.default and engine.kind == "native"
    assert svc.settings.default_engine().executable == str(exe)
    (folder / "Marlim3-v9.9.9-linux-x64").write_text("x")
    assert svc.ensure_local_engine() is None  # engines already configured: never touched
    assert [e.name for e in svc.settings.engines] == ["3.10.3"]


def test_engine_name_is_suggested_from_the_version(window):
    page = window.settings_page
    page.add_engine()
    row = page.rows[-1]
    row.exe.setText("/opt/Marlim3-v3.10.3-linux-x64/Marlim3")
    assert row.name.text() == "3.10.3"
    row.wsl.setChecked(True)
    assert row.name.text() == "3.10.3_WSL"
    row.name.setText("Produção")  # typed by the user: kept from now on
    row.exe.setText("/opt/Marlim3-v3.11.0-linux-x64/Marlim3")
    assert row.name.text() == "Produção"
    page.add_engine(exe="/opt/Marlim3-v3.10.3-linux-x64/Marlim3")
    page.add_engine(exe="/opt/Marlim3-v3.10.3-linux-x64/Marlim3")
    assert [r.name.text() for r in page.rows[-2:]] == ["3.10.3", "3.10.3 (2)"]
    page.discard()
    window.preferences.close()


def test_association_lives_in_preferences_general(window):
    texts = [a.text() for m in window.menuBar().actions() if m.menu() for a in m.menu().actions()]
    assert main_window.tr("menu.associate") not in texts
    page = window.settings_page
    page.show_section("general")
    general = page.pages.currentWidget()
    assert general.isAncestorOf(page.assoc_btn) and page.assoc_btn.text() == main_window.tr("menu.associate")
    assert "Windows 11" in page.assoc_warning.text()  # it may not work there
    assert not hasattr(association, "offer_once")  # nobody is asked at the start
    for label, key in ((page.python_note, "settings.python.note"), (page.mr2_note, "settings.mr2.note"),
                       (page.parallelism_note, "settings.parallelism.note")):
        assert label.text() == main_window.tr(key)
    assert "FLOWedit" in page.python_note.text() and "Permitir execução MR2" in page.mr2_note.text()


# ---------------------------------------------------------------- tables throughout the application


def _tools_menu_action(tools, text):
    menu = tools.build_menu()
    return next(a for a in menu.actions() if a.text() == text), menu


def test_table_columns_hide_show_and_are_remembered(window, models, prefs):
    tab = window.open_path(models[0])
    QApplication.processEvents()
    problems = window.bottom.problems
    tools = problems.tools
    header = problems.header()
    first = problems.headerItem().text(0)
    action, _menu = _tools_menu_action(tools, first)
    assert action.isCheckable() and action.isChecked()
    action.setChecked(False)
    assert header.isSectionHidden(0)
    other = MainWindow(prefs)
    try:
        assert other.bottom.problems.header().isSectionHidden(0)  # remembered for every window
    finally:
        other.deleteLater()
    for c in range(1, header.count() - 1):
        tools.set_hidden(c, True)
    last = header.count() - 1
    action, _menu = _tools_menu_action(tools, problems.headerItem().text(last))
    assert not action.isEnabled()  # the last visible column cannot be hidden
    tools.show_all()
    assert not any(header.isSectionHidden(c) for c in range(header.count()))
    assert tab is window.current_tab()


def test_tables_fit_the_width_and_wrap_long_titles(window, models):
    tab = window.open_path(models[0])
    tab.show_view("table")
    QApplication.processEvents()
    props = tab.inspector.properties
    tools = props.tools
    tools.set_fit(True)
    tools.apply()
    view = props.view
    shown = [c for c in range(tools.header.count()) if not tools.header.isSectionHidden(c)]
    total = sum(tools.header.sectionSize(c) for c in shown)
    assert abs(total - view.viewport().width()) <= 2  # no horizontal scrolling
    assert all(tools.header.sectionSize(c) >= 56 for c in shown)
    header = tools.header
    header.resizeSection(shown[0], 60)  # "Propriedade" fits, a longer title wraps
    props.model.headerDataChanged.emit(Qt.Horizontal, 0, 6)
    tall = header.sizeHint().height()
    tools.set_wrap(False)
    assert header.sizeHint().height() <= tall
    tools.set_wrap(True)
    tools.set_fit(False)
    assert not tools.fit


def test_read_only_tables_copy_cells_for_spreadsheets(window, models):
    tab = window.open_path(models[0])
    tab.show_view("sections")
    sections = tab.sections
    sections.refresh()
    table = sections.table
    table.setSelectionMode(table.SelectionMode.ExtendedSelection)
    table.setSelectionBehavior(table.SelectionBehavior.SelectItems)
    table.clearSelection()
    for r in (0, 1):
        for c in (1, 2):
            table.item(r, c).setSelected(True)
    sections.tools.copy_selection()
    lines = QApplication.clipboard().text().split("\n")
    assert len(lines) == 2 and all(len(line.split("\t")) == 2 for line in lines)
    assert lines[0].split("\t")[1] == sections._data[0].label
    sections.tools.copy_selection(with_headers=True)
    assert QApplication.clipboard().text().split("\n")[0] == "id\t" + main_window.tr("sections.col.label")
    sections.tools.copy_table()
    assert len(QApplication.clipboard().text().split("\n")) == table.rowCount() + 1
    from marlim3_ui.ui.table_tools import _quote
    assert _quote("a\tb") == '"a\tb"' and _quote('x"y') == '"x""y"' and _quote("ok") == "ok"


def test_edit_table_keeps_spreadsheet_paste_and_remembers_columns_per_path(window, models):
    tab = window.open_path(models[0])
    tab.show_view("table")
    window.docs.select("/dutosProducao")
    QApplication.processEvents()
    table = tab.table
    assert table.model.layout.mode == "objects"
    tools = table.tools
    assert tools.copy_enabled is False  # copy/paste are the panel's (JSON aware, spreadsheet compatible)
    col = table.model.layout.columns.index("angulo")
    tools.set_hidden(col, True)
    assert tools.header.isSectionHidden(col)
    window.docs.select("/dutosServico")
    QApplication.processEvents()
    if "angulo" in table.model.layout.columns:
        assert not tools.header.isSectionHidden(table.model.layout.columns.index("angulo"))  # other path
    window.docs.select("/dutosProducao")
    QApplication.processEvents()
    assert tools.header.isSectionHidden(table.model.layout.columns.index("angulo"))
    tools.show_all()
    # Cells copied from a spreadsheet (TSV) still paste into the table.
    row = 0
    view = table.view
    view.setCurrentIndex(table.model.index(row, col))
    QApplication.clipboard().setText("0.5")
    table.paste()
    assert window.docs.value["dutosProducao"][0]["angulo"] == 0.5


def test_copy_and_paste_skip_the_hidden_columns(window, models, monkeypatch):
    """H8: they counted the model's columns, so a block went one column to the left of where it was seen."""
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtWidgets import QMessageBox

    tab = window.open_path(models[0])
    tab.show_view("table")
    window.docs.select("/dutosProducao")
    QApplication.processEvents()
    table, columns = tab.table, tab.table.model.layout.columns
    view, header = table.view, table.tools.header
    table.tools.show_all()
    ducts = window.docs.value["dutosProducao"]
    editable = [c for c, key in enumerate(columns) if isinstance(ducts[0].get(key), (int, float))
                and not isinstance(ducts[0][key], bool) and table.model.is_value_editable(0, c)]
    left, hidden, right = next(t for t in zip(editable, editable[1:], editable[2:]) if t[2] - t[0] == 2)
    header.moveSection(header.visualIndex(right), header.visualIndex(left))  # and in the order on the screen
    table.tools.set_hidden(hidden, True)
    view.selectionModel().clear()
    for c in (left, right):
        view.selectionModel().select(table.model.index(0, c), QItemSelectionModel.SelectionFlag.Select)
    table.copy()
    copied = QApplication.clipboard().text().split("\t")
    assert [float(v) for v in copied] == [ducts[0][columns[right]], ducts[0][columns[left]]]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    view.setCurrentIndex(table.model.index(0, right))
    kept = ducts[0][columns[hidden]]
    QApplication.clipboard().setText("0.25\t3")
    table.paste()
    duct = window.docs.value["dutosProducao"][0]
    assert (duct[columns[right]], duct[columns[left]], duct[columns[hidden]]) == (0.25, 3, kept)
    table.copy_row(0)
    assert len(QApplication.clipboard().text().split("\t")) == header.count() - header.hiddenSectionCount()
    table.tools.show_all()


def test_generator_header_menu_keeps_its_items_and_adds_the_table_ones(window):
    window.show_page("generator")  # built when first shown: its columns fit the header once laid out
    QApplication.processEvents()
    gen = window.generator.cases
    header = gen.grid.horizontalHeader()
    x = header.sectionViewportPosition(0) + header.sectionSize(0) // 2  # the first column, however wide its text
    menu = gen.grid_tools.build_menu(QPoint(x, header.rect().center().y()))
    texts = [a.text() for a in menu.actions()]
    assert main_window.tr("gen.menu.duplicate") in texts and main_window.tr("tables.fit") in texts
    assert main_window.tr("tables.copyTable") not in texts  # the grid keeps its own copy/paste


def test_header_titles_break_at_word_and_camel_case_boundaries(qapp):
    from PySide6.QtGui import QFont, QFontMetrics

    from marlim3_ui.ui.table_tools import wrap_lines

    font = QFont()
    fm = QFontMetrics(font)
    width = fm.horizontalAdvance("condicoes") + 4
    assert wrap_lines("condicoesIniciais", font, width, 3) == ["condicoes", "Iniciais"]
    assert wrap_lines("nCelulas_XY", font, fm.horizontalAdvance("nCelulas_") + 4, 3)[0] == "nCelulas_"
    long = wrap_lines("Vazao volumetrica standard de oleo morto mais agua", font, width, 3)
    assert len(long) == 3 and long[-1].endswith("…")
    assert wrap_lines("", font, width, 3) == [""]
    # a unit goes to the next line whole, never in two pieces after its slash
    assert wrap_lines("vazLiq (Sm3/d)", font, fm.horizontalAdvance("(Sm3/d)") + 4, 3) == ["vazLiq", "(Sm3/d)"]


def test_a_narrow_table_scrolls_rather_than_break_the_units_of_its_headers(window, qtbot):
    from PySide6.QtWidgets import QTableWidget

    from marlim3_ui.ui.table_tools import TableTools

    titles = ["indiceIPR", "presEstatica (kgf/cm2)", "IP ((Sm3/d)/(kgf/cm2))", "II ((Sm3/d)/(kgf/cm2))", "qMax (Sm3/d)"]
    table = QTableWidget(1, len(titles))
    qtbot.addWidget(table)
    table.setHorizontalHeaderLabels(titles)
    table.show()
    tools = TableTools(table, "units-test")
    for width in (320, 460, 560, 900):
        table.resize(width, 200)
        tools.apply()
        for c, title in enumerate(titles[1:], 1):
            assert tools.header.title_lines(c)[-1].endswith(title.partition(" ")[2]), (width, title)
        assert sum(tools.header.sectionSize(c) for c in range(len(titles))) >= table.viewport().width()
    assert sum(tools.header.sectionSize(c) for c in range(len(titles))) == table.viewport().width()  # wide: no scroll


# ---------------------------------------------------------------- round 3


def test_tramo_panels_menu_lists_the_panes_of_each_view(window, models):
    tab = window.open_path(models[0])
    assert tab.view_buttons["overview"].text() == main_window.tr("app.tab.overview") == "Tramo"
    assert not hasattr(tab, "explorer_btn") and not hasattr(tab, "inspector_btn")  # no toggle texts any more

    def titles():
        tab.view_bar.fill_panels()
        return [a.text() for a in tab.panels_menu.actions() if a.isCheckable()]

    timeline = tab.top.panes["timeline"].raw_title
    assert titles() == [timeline, tab.xy.xy.raw_title, tab.xy.ambient.raw_title, tab.tree.raw_title,
                        tab.table.raw_title, tab.inspector.raw_title]
    tab.view_bar.fill_panels()
    next(a for a in tab.panels_menu.actions() if a.text() == tab.xy.ambient.raw_title).trigger()
    assert tab.xy.split.is_collapsed("ambient")
    next(a for a in tab.panels_menu.actions() if a.text() == main_window.tr("panel.showAll")).trigger()
    assert not tab.xy.split.is_collapsed("ambient")
    tab.show_view("table")
    assert titles() == [timeline, tab.tree.raw_title, tab.table.raw_title, tab.inspector.raw_title]
    tab.show_view("text")
    assert titles() == [timeline, tab.text_tree.raw_title]
    tab.show_view("summary")
    assert titles() == [timeline] and tab.panels_btn.isVisibleTo(tab)


def test_text_view_has_its_own_tree(window, models):
    tab = window.open_path(models[0])
    tab.show_view("text")
    assert tab.view("text").isAncestorOf(tab.text_tree) and tab.view("text").isAncestorOf(tab.text)
    assert tab.text_tree is not tab.tree and tab.text_tree.model.root is not None
    idx = tab.text_tree.proxy.mapFromSource(tab.text_tree.model.index_for("/dutosProducao"))
    tab.text_tree.view.setCurrentIndex(idx)  # navigating the tree moves the text
    assert window.docs.selection == "/dutosProducao"
    assert '"dutosProducao"' in tab.text.edit.textCursor().block().text()


def test_typing_in_the_text_view_changes_only_that_in_a_crlf_file(window, models, monkeypatch):
    """H3, H4, H9, C7, M17: the Text view keeps line ends; a byte-order mark goes on open; Reload asks; saving
    invalid JSON asks; an edited AP / VFP file is not dropped on close; a file deleted outside counts."""
    from PySide6.QtGui import QTextCursor

    path = models[0]
    original = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    path.write_bytes(("\ufeff" + original).encode("utf-8"))
    tab = window.open_path(path)
    assert window.docs.doc.text == original and window.docs.doc.dirty  # M17: the engine refuses a BOM
    window.docs.save()
    tab.show_view("text")
    cursor = tab.text.edit.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.insertText(" ")
    tab.text.flush()
    assert window.docs.doc.text == original + " "
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    window.docs.reload()
    assert asked and window.docs.doc.dirty  # declined: the edit is kept
    tab.text.edit.setPlainText("{")
    tab.text._pending = True
    tab.text.flush()
    assert not window.docs.save() and len(asked) == 2  # not valid JSON: asked, declined
    ap_page = window.generator.ap
    ap_page.history.dirty = True
    monkeypatch.setattr(ap_page, "maybe_close", lambda: False)
    monkeypatch.setattr(tab, "maybe_close", lambda: True)
    assert not window._confirm_unsaved()
    ap_page.history.dirty = False


def test_unsaved_edits_are_drafted_and_offered_back_after_a_crash(window, models, tmp_path, monkeypatch):
    """M13: a draft per dirty tab; gone once saved; after a crash, opened again as unsaved edits."""
    from marlim3_ui.core.drafts import Drafts
    from marlim3_ui.ui import autosave

    drafts = Drafts(tmp_path / "drafts")
    saver = autosave.Autosave(window.workspace, drafts)
    tab = window.open_path(models[0])
    text = tab.docs.doc.text
    assert tab.docs.set_document_text(text + " ")
    saver.tick()
    assert [d.path for d in drafts.entries()] == [tab.docs.doc.path]
    saver.timer.stop()  # the crash: the draft stays
    tab.docs.set_document_text(text)
    assert not tab.docs.doc.dirty
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Open)
    after = Drafts(drafts.folder)
    saver = autosave.Autosave(window.workspace, after)
    assert autosave.recover(window, saver) == 1
    assert tab.docs.doc.text == text + " " and tab.docs.doc.dirty
    assert not after.left() and [d.text for d in after.entries()] == [text + " "]  # drafted again, at once
    tab.docs.set_document_text(text)
    saver.tick()  # clean again: its draft is removed
    assert not after.entries()


def test_no_draft_is_lost_or_keeps_the_interface_from_starting(window, models, tmp_path, monkeypatch):
    """A model that can't be read, one that doesn't open, a question closed without an answer."""
    from marlim3_ui.core.drafts import Drafts
    from marlim3_ui.ui import autosave

    crashed = Drafts(tmp_path / "drafts")
    gone, unreadable = tmp_path / "rede" / "poco.mr3", tmp_path / "pasta.mr3"
    unreadable.mkdir()  # reading it raises OSError
    crashed.write(gone, "{}")
    crashed.write(unreadable, "{}")
    asked = []
    answer = QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answer)
    drafts = Drafts(crashed.folder)
    saver = autosave.Autosave(window.workspace, drafts)
    saver.timer.stop()
    assert autosave.recover(window, saver) == 0 and not asked  # nothing to open now
    assert {d.path for d in drafts.left()} == {gone, unreadable}
    assert "poco.mr3" in window.banner.text.text() and "pasta.mr3" in window.banner.text.text()
    window.banner.extra.itemAt(0).widget().click()  # Descartar alterações: their models won't come back
    assert not drafts.left() and window.banner.isHidden()
    crashed.write(gone, "{}")
    crashed.write(unreadable, "{}")

    text = models[0].read_text(encoding="utf-8")
    crashed.write(models[0], text + " ")
    assert autosave.recover(window, saver) == 0 and len(asked) == 1 and str(gone) not in asked[0]
    assert len(drafts.left()) == 3  # Cancel, Escape and closing the question decide nothing
    answer = QMessageBox.StandardButton.Open
    monkeypatch.setattr(window, "open_path", lambda path: None)
    assert autosave.recover(window, saver) == 0 and len(drafts.left()) == 3  # it did not open
    monkeypatch.undo()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    assert autosave.recover(window, saver) == 0
    assert {d.path for d in drafts.left()} == {gone, unreadable}  # only what the question named
    monkeypatch.setattr("marlim3_ui.core.drafts.KEEP_DAYS", 0)
    autosave.recover(window, saver)
    assert not drafts.left()


def test_the_drafts_of_an_interface_still_running_are_its_own(tmp_path):
    import json
    import subprocess
    import sys

    from marlim3_ui.core.drafts import Drafts
    from marlim3_ui.core.jobs.process import process_start

    first, second = Drafts(tmp_path / "drafts"), Drafts(tmp_path / "drafts")
    model = tmp_path / "a.mr3"
    first.write(model, "first")
    second.write(model, "second")
    second.remove(model)
    assert [d.text for d in first.entries()] == ["first"]
    other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        file = first.entries()[0].file
        record = json.loads(file.read_text(encoding="utf-8"))
        record.update(pid=other.pid, processStart=process_start(other.pid))
        file.write_text(json.dumps(record), encoding="utf-8")
        assert not second.left()
    finally:
        other.communicate(b"\n")
    assert [d.text for d in second.left()] == ["first"]


def test_a_file_deleted_outside_counts_as_unsaved(window, models):
    tab = window.open_path(models[0])
    assert not tab.dirty
    models[0].unlink()
    assert tab.dirty and tab.is_dirty_now()


def test_finished_simulation_chip_has_a_menu(window, models, tmp_path, monkeypatch):
    from marlim3_ui.core.jobs import Job

    tab = window.open_path(models[0])
    bar = window.command_bar  # the status chip and its menu are in the command bar
    from marlim3_ui.ui.shell.run_menu import fill_result_menu

    out = tmp_path / "out"
    out.mkdir()
    for state in ("completed", "failed"):
        job = Job("jr", str(models[0]), str(out), {"id": "a", "name": "A"}, state=state,
                  startedAt="2026-11-30T10:00:00", error="boom" if state == "failed" else None)
        services().jobs.jobs[job.id] = job
        monkeypatch.setattr(tab.runs, "current_job", lambda job=job: job)
        tab.runs.state = state
        bar.update_state()
        assert not bar.result_btn.isHidden()  # the toolbar lays the chip out on the next event pass
        texts = _texts(fill_result_menu(bar.result_menu, window, tab.runs))
        assert texts[0] in (main_window.tr("bar.noResults"),) or texts[0].startswith(main_window.tr("bar.results"))
        for key in ("jobs.viewLog", "jobs.openResults", "jobs.openFolder", "bar.tplppl", "bar.copyResultsPath",
                    "jobs.copyCommand", "bar.runAgain"):
            assert main_window.tr(key) in texts
        assert (main_window.tr("bar.copyError") in texts) == (state == "failed")
    next(a for a in bar.result_menu.actions() if a.text() == main_window.tr("jobs.viewLog")).trigger()
    assert window.current_page() == "simulation"
    assert window.simulation.log_job.currentData() == "jr"
    tab.runs.state = "running"
    bar.update_state()
    assert bar.result_btn.isHidden()
    del services().jobs.jobs["jr"]


def test_generator_path_filter_works_for_every_column(window, models, qtbot):
    """User steps: column 1, pick a key through the filter; Chaves → 2; click a cell of column 2; type."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window.open_path(models[0])
    window.show()
    qtbot.waitExposed(window)
    window.show_page("generator")
    gen = window.generator.cases
    grid, edit = gen.grid, gen.path.lineEdit()
    for col in range(3):
        if col:
            gen.n_cols.setValue(col + 1)
            assert grid.currentColumn() == col  # a new key becomes the one being edited
        QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=grid.visualRect(grid.model().index(1, col)).center())
        assert gen.path.currentText() == "" and not gen.path.list.isVisible()
        QTest.mouseClick(edit, Qt.LeftButton)
        QTest.keyClicks(edit, "dutosProducao angulo")  # every word must match
        assert gen.path.list.isVisible()
        assert gen.path.matches() and all("angulo" in m and "dutosProducao" in m for m in gen.path.matches())
        QTest.keyClick(edit, Qt.Key_Down)
        QTest.keyClick(edit, Qt.Key_Return)
        assert not gen.path.list.isVisible()
        assert gen.columns[col]["path"] == gen.path.matches()[1] or gen.columns[col]["path"].endswith("angulo")
    gen.path.toggle.click()  # ▾ lists every path
    assert len(gen.path.matches()) == gen._suggest.rowCount() > 0
    gen._base_changed()  # a new suggestion list keeps the current key's path in the field
    assert gen.path.currentText() == gen.columns[2]["path"]


def test_demos_menu_and_engine_folder_scan(window, tmp_path, monkeypatch):
    demo = tmp_path / "demos" / "caso"
    demo.mkdir(parents=True)
    (demo / "caso.mr3").write_text('{"sistema": "MULTIFASICO"}')
    monkeypatch.setenv("MARLIM3_DEMOS_DIR", str(tmp_path / "demos"))
    fill_demos(window.demos_menu, window)
    sub = next(a.menu() for a in window.demos_menu.actions() if a.menu())
    assert sub.title() == "caso" and [a.text() for a in sub.actions()] == ["caso.mr3"]
    eng = tmp_path / "engine"
    eng.mkdir()
    exe = "Marlim3-v3.10.3.exe" if sys.platform.startswith("win") else "Marlim3-v3.10.3-linux-x64"
    (eng / exe).write_text("")
    monkeypatch.setenv("MARLIM3_ENGINE_DIR", str(eng))
    page = window.preferences.page
    before = len(page.rows)
    assert page.add_folder_engines() == 1 and len(page.rows) == before + 1
    assert page.rows[-1].name.text() == "3.10.3"
    assert page.add_folder_engines() == 0  # already listed
    assert page.confirm_replace.isChecked()  # on by default: the previous run's files go to the Recycle Bin
    page.discard()
    window.preferences.close()


def test_interface_font_size_preference(window, qapp):
    from marlim3_ui.ui import theme as theme_mod

    page = window.preferences.page
    combo = page.font_size
    assert combo.itemData(0) == 0 and f"{theme_mod.default_points():g} pt" in combo.itemText(0)  # default shown
    assert theme_mod.default_points() >= 11.5  # system size (≥ 9.5) + 2
    combo.setCurrentIndex(combo.findData(14.0))
    assert qapp.font().pointSizeF() == 14 and window.prefs.get(pref.FONT_SIZE) == 14
    assert f"font-size: {theme_mod.type_points('display', 14)}pt" in qapp.styleSheet()  # titles scale with it
    combo.setCurrentIndex(0)
    assert window.prefs.get(pref.FONT_SIZE) == 0
    assert qapp.font().pointSizeF() == theme_mod.default_points()


def test_theme_mode_and_density_from_the_menu_and_preferences(window, qapp):
    from marlim3_ui.ui import theme as theme_mod

    page = window.preferences.page
    modes = [theme_mod.SYSTEM, theme_mod.DARK, theme_mod.LIGHT]
    theme_actions = {m: window.commands.action(f"view.theme.{m}") for m in modes}
    assert [page.theme_mode.itemData(i) for i in range(page.theme_mode.count())] == modes
    theme_actions[theme_mod.LIGHT].trigger()
    assert window.prefs.get(pref.THEME) == theme_mod.LIGHT and theme_mod.tokens().name == theme_mod.LIGHT
    assert page.theme_mode.currentData() == theme_mod.LIGHT  # Preferências follows the menu
    page.theme_mode.setCurrentIndex(page.theme_mode.findData(theme_mod.SYSTEM))
    assert window.prefs.get(pref.THEME) == theme_mod.SYSTEM and theme_actions[theme_mod.SYSTEM].isChecked()
    assert theme_mod.tokens().name == theme_mod.DARK  # off-screen the system states no scheme
    page.density.setCurrentIndex(page.density.findData(theme_mod.COMPACT))
    assert window.prefs.get(pref.DENSITY) == theme_mod.COMPACT and theme_mod.metrics().density == theme_mod.COMPACT
    assert f"min-height: {theme_mod.metrics().row}px" in qapp.styleSheet()
    page.density.setCurrentIndex(page.density.findData(theme_mod.COMFORTABLE))
    assert theme_mod.metrics().density == theme_mod.COMFORTABLE


def test_empty_engines_are_removed_on_close_and_apply(window):
    page = window.preferences.page
    before = len(page.rows)
    page.add_engine()  # "+ Adicionar motor", never filled in
    page.add_engine()
    assert len(page.rows) == before + 2
    window.preferences.open_section("engines")
    window.preferences.close()
    assert len(page.rows) == before
    page.add_engine()
    assert page.remove_empty_engines() == 1 and len(page.rows) == before
    page.discard()


def test_edit_shows_reference_labels_and_edits_the_id(window, tmp_path):
    f = tmp_path / "ref.mr3"
    f.write_text('{"material": [{"id": 0, "rotulo": "Aço"}, {"id": 3, "rotulo": "Cimento"}],'
                 ' "secaoTransversal": [{"id": 0, "camadas": [{"idMaterial": 3}]}]}', encoding="utf-8")
    tab = window.open_path(f)
    window.docs.select("/secaoTransversal/0/camadas")
    model = tab.table.model
    col = model.layout.columns.index("idMaterial")
    idx = model.index(0, col)
    assert model.data(idx, Qt.DisplayRole) == "3 · Cimento"
    assert model.data(idx, Qt.EditRole) == "3"  # copy and edit keep the id
    assert "/material/1" in model.data(idx, Qt.ToolTipRole)
    editor = tab.table.delegate.createEditor(tab.table.view.viewport(), None, idx)
    assert [editor.itemText(i) for i in range(editor.count())] == ["0 · Aço", "3 · Cimento"]
    editor.setCurrentIndex(0)
    tab.table.delegate.setModelData(editor, model, idx)
    assert window.docs.value["secaoTransversal"][0]["camadas"][0]["idMaterial"] == 0
    editor.deleteLater()
    texts = _texts(tab.table.build_context_menu(tab.table.view.visualRect(model.index(0, col)).center()))
    assert any(t.startswith("Ir para /material/") for t in texts)  # Ir para /material/1 (Cimento)
    assert tab.tree.model.index_for("/secaoTransversal/0/camadas/0/idMaterial").siblingAtColumn(1).data() == "0 · Aço"


def test_plot_axis_units_change_per_chart_and_are_remembered(window):
    from marlim3_ui.ui.charts import MultiAxisPlot

    plot = MultiAxisPlot(units_key="test.units")
    try:
        plot.reset("Tempo", "s")
        plot.add_curve([0, 3600, 7200], [1.0, 2.0, 3.0], "kgf/cm2", "p", "#fff")
        plot.add_curve([0, 3600, 7200], [20.0, 30.0, 40.0], "C", "t", "#fff")
        plot.finish()
        left, bottom = plot.getPlotItem().getAxis("left"), plot.getPlotItem().getAxis("bottom")
        right = plot._axes[0]
        assert left.choices() and "bar" in left.choices() and "F" in right.choices() and "h" in bottom.choices()
        plot.set_axis_unit(bottom, "h")
        assert bottom.tickStrings([3600.0], 1.0, 3600.0) == ["1"]  # labels in hours, data still in seconds
        assert plot.getPlotItem().listDataItems()[0].xData[1] == 3600
        plot.set_axis_unit(right, "F")
        assert right.tickStrings([100.0], 1.0, 10.0) == ["212"]
        texts = _texts(plot.build_menu())
        assert main_window.tr("plot.units") in texts
        menu = plot.build_menu(left.sceneBoundingRect().center())  # right-click on the axis: its units first
        assert menu.actions()[0].text().startswith(main_window.tr("plot.axisUnit", axis="")[:5])
        plot.reset("Tempo", "s")  # a redraw keeps the chart's choice
        assert plot.getPlotItem().getAxis("bottom").shown_unit() == "h"
        other = MultiAxisPlot(units_key="test.other")
        other.reset("Tempo", "s")
        assert other.getPlotItem().getAxis("bottom").shown_unit() == "s"  # other charts are independent
        other.deleteLater()
        plot.set_axis_unit(plot.getPlotItem().getAxis("bottom"), None)
    finally:
        plot.deleteLater()


def test_xy_axes_show_the_unit_checked_in_the_menu(window, models):
    tab = window.open_path(models[0])
    plot = tab.xy.xy.plot
    bottom = plot.getPlotItem().getAxis("bottom")

    def shown():
        return bottom.label.toPlainText(), bottom.labelUnitPrefix, bottom.autoSIPrefixScale

    assert bottom.source_unit == "m" and shown() == ("X (m)", "", 1.0)  # the source unit, no automatic km
    for unit in ("m", "cm", "ft"):  # was "km" for m and "kcm" for cm: pyqtgraph added its prefix anyway
        plot.set_axis_unit(bottom, unit)
        assert shown() == (f"X ({unit})", "", 1.0), unit
    assert float(bottom.tickStrings([0.3048], 1.0, 0.3048)[0]) == 1.0
    plot.set_axis_unit(bottom, "km")
    assert shown()[0] == "X (km)" and float(bottom.tickStrings([1500.0], 1.0, 500.0)[0]) == 1.5
    plot.set_axis_unit(bottom, None)
    assert shown() == ("X (m)", "", 1.0)


def test_batch_keeps_files_that_differ_only_by_case(window, tmp_path):
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return  # case-insensitive file systems: the same file
    a, b = tmp_path / "Case.mr3", tmp_path / "case.mr3"
    a.write_text("{}")
    b.write_text("{}")
    assert services().add_to_batch([a, b]) == 2


# ---- unexpected errors and diagnostics (Phase 0)

@pytest.fixture
def reporter(window, tmp_path):
    """Hooks that log to ``tmp_path`` and report into an ``ErrorReporter``; removed afterwards."""
    from marlim3_ui import diagnostics
    from marlim3_ui.ui.errors import ErrorReporter

    diagnostics.setup_logging(tmp_path / "logs", level="DEBUG", console=False)
    r = ErrorReporter(window)
    diagnostics.install_hooks(r.report)
    yield r
    diagnostics.uninstall_hooks()
    diagnostics.stop_logging()
    if r.dialog is not None:
        r.dialog.close()
        r.dialog.deleteLater()


def _raise(message: str):
    raise ValueError(message)


@pytest.mark.qt_no_exception_capture
def test_exception_in_a_slot_opens_one_error_dialog(window, reporter, qtbot):
    from PySide6.QtCore import QTimer

    QTimer.singleShot(0, lambda: _raise("first"))
    qtbot.waitUntil(lambda: reporter.dialog is not None and reporter.dialog.isVisible(), timeout=3000)
    dialog = reporter.dialog
    assert dialog.summary.text() == "ValueError: first"
    assert not dialog.count.isVisible()
    QTimer.singleShot(0, lambda: _raise("second"))
    qtbot.waitUntil(lambda: len(dialog.errors) == 2, timeout=3000)
    assert reporter.dialog is dialog  # appended, not a second window
    assert dialog.summary.text() == "ValueError: second" and dialog.count.isVisible()
    assert "first" in dialog.details.toPlainText() and "second" in dialog.details.toPlainText()
    dialog.copy_details()
    copied = QApplication.clipboard().text()
    assert "Marlim 3 UI:" in copied and "PySide6:" in copied and "ValueError: second" in copied
    dialog.close()  # closing clears it: the next error starts a fresh list
    assert dialog.errors == [] and dialog.details.toPlainText() == ""


@pytest.mark.qt_no_exception_capture
def test_error_in_a_worker_thread_is_shown_on_the_gui_thread(window, reporter, qtbot):
    import threading

    t = threading.Thread(target=lambda: _raise("from a worker"), name="worker")
    t.start()
    t.join()
    qtbot.waitUntil(lambda: reporter.dialog is not None and reporter.dialog.isVisible(), timeout=3000)
    assert reporter.dialog.summary.text() == "ValueError: from a worker"
    assert reporter.dialog.thread() is QApplication.instance().thread()


@pytest.mark.qt_no_exception_capture
def test_background_task_without_error_handler_is_reported(window, reporter, qtbot):
    from marlim3_ui.ui import tasks

    tasks.run(lambda: 1 / 0)
    qtbot.waitUntil(lambda: reporter.dialog is not None and reporter.dialog.isVisible(), timeout=3000)
    assert reporter.dialog.summary.text().startswith("ZeroDivisionError")


def test_background_task_errors_reach_their_handler_and_the_log(window, reporter, qtbot, tmp_path):
    from marlim3_ui.ui import tasks

    seen = []
    tasks.run(lambda: _raise("handled"), on_error=seen.append)
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert str(seen[0]) == "handled" and reporter.dialog is None  # handled errors are not "unexpected"
    import logging

    for h in logging.getLogger("marlim3_ui").handlers:
        h.flush()
    assert "background task failed: handled" in (tmp_path / "logs" / "marlim3-ui.log").read_text(encoding="utf-8")


@pytest.mark.qt_no_exception_capture
def test_an_error_dialog_that_fails_is_logged_once_not_in_a_loop(window, reporter, qtbot, tmp_path, monkeypatch):
    import logging

    from marlim3_ui.ui import errors

    def broken(self, summary, details):
        raise RuntimeError("the dialog is broken")

    def text():
        for h in logging.getLogger("marlim3_ui").handlers:
            h.flush()
        return (tmp_path / "logs" / "marlim3-ui.log").read_text(encoding="utf-8")

    monkeypatch.setattr(errors.ErrorDialog, "add", broken)
    reporter.report("ValueError: original", "Traceback (most recent call last): ...")
    qtbot.waitUntil(lambda: "could not show the error dialog for: ValueError: original" in text(), timeout=3000)
    qtbot.wait(300)  # reported, the dialog's own error would come back to it again and again
    assert text().count("could not show the error dialog") == 1
    assert "the dialog is broken" in text() and "unhandled exception" not in text()


def test_help_menu_opens_logs_and_copies_diagnostics(window):
    help_menu = [a.menu() for a in window.menuBar().actions() if a.text() == main_window.tr("menu.help")][0]
    texts = [a.text() for a in help_menu.actions()]
    assert main_window.tr("menu.openLogs") in texts and main_window.tr("menu.copyDiagnostics") in texts
    window.copy_diagnostics()
    text = QApplication.clipboard().text()
    for name in ("Marlim 3 UI:", "Marlim 3 tools:", "Python:", "PySide6:", "Qt:", "Engines:"):
        assert name in text
    toast = main_window.Toast.for_window(window)
    assert toast.isVisible() and toast.text() == main_window.tr("notice.diagnosticsCopied")


#: Qt classes the stylesheet need not name: plain containers that draw nothing of their own,
#: and Qt's private helpers (styled through their owner's sub-control, e.g. ``QSplitter::handle``)
UNSTYLED_OK = {"QWidget", "QMainWindow", "QDialog", "QAbstractButton", "QSplitterHandle", "QRubberBand",
               "QFocusFrame", "QSizeGrip", "QAbstractScrollArea"}


GENERIC_BASES = {"QFrame", "QAbstractScrollArea", "QWidget"}


def _qt_classes(widget) -> list[str]:
    """The PySide6 classes of ``widget``, most derived first (``QTableWidget``, ``QTableView``, …)."""
    return [c.__name__ for c in type(widget).__mro__ if c.__module__.startswith("PySide6")]


def test_every_control_class_in_use_has_a_style_rule(window, models, qtbot):
    import re

    tab = window.open_path(models[0])
    for page in ("simulation", "results", "tools", "models"):
        window.show_page(page)
        qtbot.wait(10)
    for view in ("tramo", "table", "summary", "text", "sections", "fluids"):
        try:
            tab.show_view(view)
        except Exception:  # noqa: BLE001 - a view this model does not have
            continue
    window.preferences.show()
    qtbot.wait(10)
    sheet = QApplication.instance().styleSheet()
    named = {n for n in re.findall(r"(?<![\w#\-:])(Q[A-Za-z]+)", sheet)}
    missing = {}
    for w in QApplication.allWidgets():
        classes = _qt_classes(w)
        if not classes or classes[0] in UNSTYLED_OK:
            continue
        # Generic bases are named only with an object name (``QFrame#panel``): they style nothing else.
        cut = next((i for i, c in enumerate(classes) if c in GENERIC_BASES), len(classes))
        own = classes[:max(cut, 1)]
        if not named & set(own):
            missing[classes[0]] = missing.get(classes[0], 0) + 1
    window.preferences.hide()
    assert not missing, f"no stylesheet rule for: {missing}"


def test_fitting_columns_measures_a_sample_of_the_rows(window, qtbot):
    from PySide6.QtCore import QAbstractTableModel, QModelIndex
    from PySide6.QtWidgets import QTableView

    from marlim3_ui.ui.table_tools import SAMPLE_ROWS, TableTools

    class Rows(QAbstractTableModel):
        rows_read: set[int] = set()

        def rowCount(self, parent=QModelIndex()):  # noqa: N802 - Qt API
            return 0 if parent.isValid() else 5000

        def columnCount(self, parent=QModelIndex()):  # noqa: N802 - Qt API
            return 0 if parent.isValid() else 3

        def data(self, index, role=Qt.ItemDataRole.DisplayRole):
            if role == Qt.ItemDataRole.DisplayRole:
                self.rows_read.add(index.row())
                return f"value {index.row()}"
            return None

    view = QTableView()
    qtbot.addWidget(view)
    model = Rows()
    view.setModel(model)
    view.resize(600, 300)
    view.show()
    tools = TableTools(view, "sample-test")
    tools.apply()
    assert model.rows_read and len(model.rows_read) <= SAMPLE_ROWS + 40  # not all 5000 (Qt's default: 1000)
