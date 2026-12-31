"""The start of the program, runs whose tab closes, checks of large models, repeated errors and crashes.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_runs_and_start.py``
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import types
import uuid
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QWidget  # noqa: E402

from marlim3_ui import diagnostics  # noqa: E402
from marlim3_ui.core import settings as settings_mod  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_ap import window  # noqa: E402,F401  (fixture)
from marlim3_ui.ui import problems, single_instance  # noqa: E402

TOOLS = Path(__file__).resolve().parents[2]


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "model.mr3"
    path.write_text(json.dumps({"sistema": "MULTIFASICO"}))
    return path


# ---------------------------------------------------------------- one program


def test_files_opened_together_reach_one_program(tmp_path):
    """Three launches at the same time: one listens, the others hand their files to it."""
    name = f"marlim3-test-{uuid.uuid4().hex[:8]}"
    code = f"""
import sys, time
from PySide6.QtCore import QCoreApplication, QTimer
from marlim3_ui.ui import single_instance as si
app = QCoreApplication([])
handed, server = si.handle_launch([sys.argv[1]], [], {name!r})
if handed or server is None:
    print("handed" if handed else "alone"); sys.exit()
got = []
QTimer.singleShot(1000, lambda: setattr(server, "on_request", lambda o, b: got.extend(o)))
QTimer.singleShot(5000, app.quit)
app.exec(); server.close()
print("server", len(got))
"""
    env = {**os.environ, "PYTHONPATH": str(TOOLS)}
    runs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / f"{i}.mr3")], env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(3)]
    said = sorted(p.communicate(timeout=60)[0].strip() for p in runs)
    assert said == ["handed", "handed", "server 2"]


def test_what_arrives_before_the_window_is_ready_waits_for_it(qapp):
    server = single_instance.InstanceServer(None, "unused")
    server._handle(b'{"open": ["a.mr3"], "batch": []}')
    got = []
    server.on_request = lambda models, batch: got.append((models, batch))
    server._handle(b'{"open": [], "batch": ["b.mr3"]}')
    assert got == [(["a.mr3"], []), ([], ["b.mr3"])]


# ---------------------------------------------------------------- crashes and errors


def test_a_native_crash_is_told_at_the_next_start(tmp_path):
    crash = "import sys, faulthandler; from pathlib import Path; from marlim3_ui import diagnostics as d; " \
            "print(d.watch_crashes(Path(sys.argv[1])), flush=True); faulthandler._sigsegv()"
    done = subprocess.run([sys.executable, "-c", crash, str(tmp_path)], env={**os.environ, "PYTHONPATH": str(TOOLS)},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode != 0 and done.stdout.strip() == "[]"
    found = diagnostics.crash_traces(tmp_path)
    assert len(found) == 1 and found[0].name.startswith(diagnostics.CRASH)
    assert "Segmentation fault" in found[0].read_text() or "access violation" in found[0].read_text()
    assert diagnostics.crash_traces(tmp_path) == []  # told once


def test_a_normal_end_leaves_no_crash_file(tmp_path):
    import faulthandler

    was = faulthandler.is_enabled()
    try:
        assert diagnostics.watch_crashes(tmp_path) == []
        assert diagnostics.crash_traces(tmp_path) == []  # this program still runs
        assert len(list(tmp_path.iterdir())) == 1
        diagnostics.end_crash_watch()
        assert not list(tmp_path.iterdir())
        for n in range(8):
            (tmp_path / f"{diagnostics.CRASH}2026010{n}.txt").write_text("x")
        diagnostics.crash_traces(tmp_path)
        assert len(list(tmp_path.iterdir())) == diagnostics.MAX_CRASHES
    finally:
        if was:
            faulthandler.enable()


def test_equal_errors_are_counted_not_repeated(window):  # noqa: F811
    from marlim3_ui.ui.errors import MAX_ERRORS, ErrorReporter

    reporter = ErrorReporter(window)
    for _ in range(2000):
        reporter._show("ValueError: x", "Traceback: x")
    dialog = reporter.dialog
    assert len(dialog.errors) == 1 and dialog.count.text() == tr("error.count", count=2000)
    assert dialog.details.toPlainText() == "Traceback: x" and "2000 × ValueError: x" in dialog.report_text()
    dialog.close()
    reporter._show("ValueError: x", "Traceback: x")
    assert not dialog.isVisible()  # closed by the user: the same error does not open it again
    for n in range(MAX_ERRORS + 10):
        reporter._show(f"ValueError: {n}", f"Traceback: {n}")
    assert dialog.isVisible() and len(dialog.errors) == MAX_ERRORS
    assert dialog.count.text() == tr("error.count", count=MAX_ERRORS + 10)
    dialog.close()


# ---------------------------------------------------------------- runs, status and closing


def test_nothing_is_told_or_read_when_nothing_changes(window, model, tmp_path, qtbot):  # noqa: F811
    other = tmp_path / "other.mr3"
    other.write_text("{}")
    hidden, shown = window.open_path(model), window.open_path(other)
    qtbot.wait(300)
    told, read = [], []
    for tab in (hidden, shown):
        tab.runs.statusChanged.connect(lambda: told.append(1))
        tab.runs._when_shown.fn = lambda t=tab: (read.append(t), t.runs.refresh_status())
        tab.runs._look_again()
    qtbot.wait(300)
    assert read == [shown] and told == []
    window.documents.setCurrentWidget(hidden)  # it looks again at once
    assert read == [shown, hidden]


def test_a_tab_closed_while_its_run_is_planned_starts_nothing(window, model, qtbot, monkeypatch):  # noqa: F811
    from marlim3_ui.core import jobs as jobs_mod
    from marlim3_ui.ui import launcher

    tab = window.open_path(model)
    engine = settings_mod.Engine("e", "E", sys.executable, "native", True, True)
    window.svc.settings = settings_mod.Settings(engines=[engine])
    go, planned, started = threading.Event(), threading.Event(), []

    def plan(*_a, **_k):
        go.wait(10)
        planned.set()
        return type("Plan", (), {"ok": True, "needs_confirmation": False, "warnings": [], "errors": []})()

    monkeypatch.setattr(launcher.jobs_mod, "check_engine", lambda e: None)
    monkeypatch.setattr(jobs_mod.JobService, "plan", plan)
    monkeypatch.setattr(jobs_mod.JobService, "start", lambda self, p, **k: started.append(p))
    tab.runs.run(window)
    window.close_tab(tab)
    go.set()
    qtbot.waitUntil(planned.is_set, timeout=5000)
    qtbot.wait(300)
    assert not started


def test_closing_during_a_generation_asks_first(window, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda _p, _t, text, *_a: asked.append(text) or QMessageBox.StandardButton.Cancel))
    window.svc.begin_tool("study")
    try:
        window.close()
        assert window.isVisible() and tr("tools.tab.generator") in asked[0]
    finally:
        window.svc.end_tool("study")


def test_a_converter_that_ends_after_its_window_releases_the_tool(window, qtbot, monkeypatch, tmp_path):  # noqa: F811
    from marlim3_ui.core import converters

    window.show_page("tools")
    box = next(w for w in QApplication.allWidgets() if type(w).__name__ == "Mr2Box")
    source = tmp_path / "a.mr2"
    source.write_text("x")
    box.source.setText(str(source))
    box.dest.setText(str(tmp_path / "a.mr3"))
    go = threading.Event()
    monkeypatch.setattr(converters, "run", lambda *_a: go.wait(10))
    monkeypatch.setattr(type(box), "request", lambda self: {})
    published = []
    monkeypatch.setattr(type(box), "_publish", lambda self, *_a: published.append(1))
    tool, svc = box.tool, window.svc
    box.run()
    assert svc.tool_busy(tool)
    import shiboken6

    shiboken6.delete(box)
    go.set()
    qtbot.waitUntil(lambda: not svc.tool_busy(tool), timeout=5000)
    assert not published


def test_the_first_start_goes_on_without_saving_the_settings(window, monkeypatch, tmp_path):  # noqa: F811
    from marlim3_ui.app import services as services_mod

    exe = tmp_path / "Marlim3"
    exe.write_text("")

    def refused(*_a):
        raise PermissionError("read-only")

    svc = window.svc
    svc.settings = settings_mod.Settings()
    monkeypatch.setattr(services_mod.engines_local, "find_local_engine", lambda: exe)
    monkeypatch.setattr(settings_mod, "save", refused)
    assert svc.ensure_local_engine().executable == str(exe) and svc.settings.engines


def test_a_generation_that_ends_after_its_window(window, model, qtbot, monkeypatch):  # noqa: F811
    """Finished, refused or failed: the study ends without an error about the window that is gone."""
    import shiboken6

    from marlim3_ui.core import study as st
    from marlim3_ui.ui.generator import run as run_mod

    page = types.SimpleNamespace(svc=window.svc, docs=window.open_path(model).docs, build_config=st.StudyConfig,
                                 save_config=lambda: None, open_config=lambda: None, set_busy=lambda _on: None)
    monkeypatch.setattr(st, "plan", lambda *_a: type("Plan", (), {"total": 1}))
    said, errors, svc = [], [], window.svc
    svc.problem.connect(lambda _about, text: said.append(text))
    svc.notice.connect(said.append)
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e))
    folder = model.parent / "s"
    for end in (st.GenerationResult("completed", [], folder, folder / "m.json"), st.StudyExists(folder, 2, True),
                OSError("disk full")):
        go = threading.Event()

        def generate(*args, end=end, go=go):
            go.wait(10)
            args[6](1, 1, "case")  # progress
            if isinstance(end, Exception):
                raise end
            return end

        monkeypatch.setattr(st, "generate", generate)
        row = run_mod.RunRow(page)
        row.generate()
        assert svc.tool_busy("study")
        shiboken6.delete(row)
        go.set()
        qtbot.waitUntil(lambda: not svc.tool_busy("study"), timeout=5000)
        qtbot.wait(20)
    assert len(said) == 3 and "disk full" in said[2] and not errors


def test_a_run_of_an_earlier_session_is_followed(window, model, qtbot):  # noqa: F811
    """Its output doesn't come here: whoever shows how far it is reads its log at each look."""
    from marlim3_ui.core.jobs import Job

    runs = window.open_path(model).runs
    qtbot.wait(100)
    told = []
    runs.statusChanged.connect(lambda: told.append(1))
    runs._tell()
    assert not told
    job = Job(id="old", input=str(model), engine={}, output=str(model.parent / "model"), state="running")
    job.unreconciled = True
    runs.current_job = lambda: job
    runs._tell()
    runs._tell()
    assert len(told) == 2


# ---------------------------------------------------------------- large models


def test_the_check_of_a_large_model_leaves_what_is_being_typed(window, tmp_path, qtbot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(problems, "LARGE", 10)
    path = tmp_path / "large.mr3"
    path.write_text(json.dumps({"sistema": "MULTIFASICO", "configuracaoInicial": {"pvtsimArq": 5},
                                "fluidosProducao": [{"id": 0, "api": 20.0}]}))
    tab = window.open_path(path)
    tab.show_view("fluids")
    view = next(w for w in tab.findChildren(QWidget) if type(w).__name__ == "FluidsView")
    qtbot.waitUntil(lambda: problems.known(tab.docs, "issues") is not None, timeout=5000)
    assert view.form.labels["pvtsimArq"].font().bold()  # the marks come with the check
    assert tab.docs.set_values([("/configuracaoInicial/pvtsimArq", "a.tab")])
    column = view.table.FIXED + view.table.keys.index("api")
    view.table.setCurrentCell(0, column)
    view.table.editItem(view.table.item(0, column))
    editor = view.table.viewport().findChild(QLineEdit)
    editor.setText("35")
    with qtbot.waitSignal(tab.docs.checked, timeout=5000):
        pass
    assert view.table.viewport().findChild(QLineEdit) is editor and editor.text() == "35"
    assert not view.form.labels["pvtsimArq"].font().bold()


def test_a_large_model_is_checked_after_the_edit(window, tmp_path, qtbot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(problems, "LARGE", 10)
    path = tmp_path / "large.mr3"
    path.write_text(json.dumps({"sistema": "MULTIFASICO", "dutosProducao": [{"id": 1}, {"id": 1}]}))
    calls = []
    find = problems._find_in_model

    def spy(*args):
        calls.append(threading.current_thread() is threading.main_thread())
        return find(*args)

    monkeypatch.setattr(problems, "_find_in_model", spy)
    tab = window.open_path(path)
    listed = window.bottom.problems
    assert not calls and listed.topLevelItem(0).text(3) == tr("problems.checking")
    qtbot.waitUntil(lambda: listed.count > 0, timeout=5000)
    assert calls == [False]  # on a worker, once
    before = listed.count
    assert tab.docs.edit_text("/dutosProducao/1/id", "2")
    assert listed.count == before  # the list stays until the check ends
    assert tab.docs.set_document_text(tab.docs.doc.text.replace("MULTIFASICO", "OUTRO"))
    qtbot.waitUntil(lambda: listed.count != before or len(calls) > 1, timeout=5000)
    qtbot.wait(200)
    assert calls == [False, False]  # two edits, one check
    known = {(i.pointer, i.message) for i in problems.problems(tab.docs)}
    assert listed.count == len(problems.problems(tab.docs)) and known
    assert "/sistema" in problems.schema_problems(tab.docs)
    tab.docs.undo()
    tab.docs.undo()
