"""``TaskManager`` (``app/tasks.py``) and ``AppContext`` (``app/context.py``).

Run: ``uv run pytest tests/test_ui_tasks.py``
"""

from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QObject  # noqa: E402

from marlim3_ui.app.context import AppContext, context, install  # noqa: E402
from marlim3_ui.app.tasks import TaskBusy, TaskManager  # noqa: E402


@pytest.fixture
def manager(qapp):
    m = TaskManager()
    yield m
    m.shutdown()
    m.deleteLater()


def test_results_arrive_on_the_gui_thread(manager, qtbot, qapp):
    seen = []
    manager.run(lambda: threading.current_thread().name,
                lambda name: seen.append((name, threading.current_thread() is threading.main_thread())))
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen[0][0].startswith("marlim3-ui") and seen[0][1]
    qtbot.waitUntil(lambda: not manager.active, timeout=3000)


def test_errors_go_to_the_handler(manager, qtbot):
    seen = []
    manager.run(lambda: 1 / 0, on_error=seen.append)
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert isinstance(seen[0], ZeroDivisionError)


def test_progress_and_cancel_through_the_handle(manager, qtbot):
    progress, started, results = [], threading.Event(), []

    def work(handle):
        handle.report(50, "half")
        started.set()
        while not handle.cancelled:
            threading.Event().wait(0.01)
        return "stopped"

    h = manager.submit(work, title="long", cancellable=True, pass_handle=True)
    h.progress.connect(lambda p, m: progress.append((p, m)))
    h.finished.connect(results.append)
    assert started.wait(3)
    h.cancel()
    qtbot.waitUntil(lambda: bool(results), timeout=3000)
    assert progress == [(50, "half")] and results == ["stopped"]


def test_an_exclusive_name_refuses_a_second_task(manager, qtbot):
    release, ended = threading.Event(), []
    manager.taskEnded.connect(ended.append)
    changes = []
    manager.locksChanged.connect(lambda: changes.append(manager.busy("study")))
    manager.submit(lambda: release.wait(3), exclusive="study")
    assert manager.busy("study")
    with pytest.raises(TaskBusy):
        manager.submit(lambda: None, exclusive="study")
    manager.cancel("study")  # the lock's event is the handle's cancel flag
    assert manager.active[0].cancelled
    release.set()
    qtbot.waitUntil(lambda: bool(ended), timeout=3000)
    assert not manager.busy("study") and changes == [True, False]


def test_results_for_a_destroyed_owner_are_dropped(manager, qtbot):
    owner, go, seen, ended = QObject(), threading.Event(), [], []
    manager.taskEnded.connect(ended.append)
    manager.run(lambda: go.wait(3), seen.append, owner=owner)
    owner.deleteLater()
    qtbot.waitUntil(lambda: not _alive(owner), timeout=3000)
    go.set()
    qtbot.waitUntil(lambda: bool(ended), timeout=3000)
    assert seen == []


def _alive(obj) -> bool:
    import shiboken6

    return shiboken6.isValid(obj)


def test_named_locks_span_several_tasks(manager):
    ev = manager.acquire("tplppl")
    with pytest.raises(TaskBusy):
        manager.acquire("tplppl")
    manager.cancel("tplppl")
    assert ev.is_set()
    manager.release("tplppl")
    assert not manager.busy("tplppl")


def test_install_replaces_the_context_and_keeps_the_theme(qapp):
    from marlim3_ui.ui import theme

    before = theme.state()
    ctx = install(AppContext())
    try:
        assert context() is ctx and ctx.theme is before  # the stylesheet is the application's
        assert ctx.workspace.windows == [] and ctx.services.tasks is ctx.tasks
    finally:
        ctx.tasks.shutdown()
        install(AppContext())


def test_workspace_remembers_recently_closed_tabs(qapp):
    from marlim3_ui.app.workspace import MAX_CLOSED, Workspace

    w = Workspace()
    for i in range(MAX_CLOSED + 5):
        w.remember_closed(f"/m/{i}.mr3")
    w.remember_closed("/m/10.mr3")  # reopened and closed again: moves to the end
    assert len(w.closed) == MAX_CLOSED and w.closed[-1] == "/m/10.mr3"
    assert w.pop_closed() == "/m/10.mr3" and "/m/10.mr3" not in w.closed
