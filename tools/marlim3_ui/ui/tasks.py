"""Run blocking work off the GUI thread: thin helpers over the application's ``TaskManager``.

``run(fn, on_done, on_error, owner=widget)`` and ``call_soon(fn)`` keep the call sites short;
the work, the thread pool and the exclusive locks belong to ``context().tasks``
(``app/tasks.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject

from ..app.context import context
from ..app.tasks import TaskHandle


def call_soon(fn: Callable[[], Any]) -> None:
    """Schedule ``fn`` on the GUI thread (safe from any thread)."""
    context().tasks.call_soon(fn)


def run(fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None, owner: QObject | None = None,
        **options: Any) -> TaskHandle:
    """``fn()`` on a worker thread; ``on_done(result)`` or ``on_error(exception)`` on the GUI thread.
    With ``owner``, nothing is delivered once that widget is gone."""
    return context().tasks.run(fn, on_done, on_error, owner=owner, **options)


def pending(root: QObject) -> bool:
    """A task owned by ``root`` or by one of its children is still running (refresh waits for it)."""
    for handle in list(context().tasks.active):
        if handle.done or handle.orphaned or handle.owner is None:
            continue
        obj: QObject | None = handle.owner
        try:
            while obj is not None and obj is not root:
                obj = obj.parent()
        except RuntimeError:  # deleted meanwhile
            continue
        if obj is root:
            return True
    return False
