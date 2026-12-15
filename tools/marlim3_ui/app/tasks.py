"""Background work: ``TaskManager`` runs blocking calls off the GUI thread and reports back on it.

``submit(fn, title=…, cancellable=…, exclusive=…)`` returns a ``TaskHandle`` (a QObject):
``progress(int, str)``, ``finished(object)`` and ``failed(object)`` arrive on the GUI thread.
``fn`` takes the handle when ``pass_handle`` is set, so it can report progress and check
``handle.cancelled``.

* **Owner.** With ``owner=widget`` the handle's results are dropped once the widget is gone,
  so a late answer never reaches a closed view (this replaces checks like ``alive(self)``).
* **Exclusive work.** ``exclusive="study"`` refuses a second task of that name while one runs
  (``TaskBusy``). Work that spans several tasks (TPL/PPL converts folder after folder) holds
  the name with ``acquire`` / ``release``. ``locksChanged`` fires when a name is taken or freed.
* **Unhandled errors.** A failure nobody listens to goes to ``sys.excepthook``: logged and shown.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QMetaMethod, QObject, Qt, Signal, Slot

log = logging.getLogger(__name__)
WORKERS = 4


class TaskBusy(RuntimeError):
    """Another task already holds this exclusive name."""


class TaskHandle(QObject):
    progress = Signal(int, str)  # percent (-1: unknown), message
    finished = Signal(object)  # the function's result
    failed = Signal(object)  # the exception

    def __init__(self, title: str = "", cancellable: bool = False, exclusive: str | None = None,
                 owner: QObject | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.title, self.cancellable, self.exclusive = title, cancellable, exclusive
        self.cancel_event = threading.Event()
        self.future: Future[Any] | None = None
        self.done = False
        self._orphan = False
        self.owner = owner
        if owner is not None:
            owner.destroyed.connect(self._owner_gone)

    def _owner_gone(self, *_a: object) -> None:
        self._orphan = True

    @property
    def orphaned(self) -> bool:
        """The owner was destroyed: results are dropped."""
        return self._orphan

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        """Ask the work to stop (it checks ``cancelled``); work not yet started never starts."""
        self.cancel_event.set()
        if self.future is not None:
            self.future.cancel()

    def report(self, percent: int, message: str = "") -> None:
        """From the worker thread: show progress on the GUI thread."""
        manager = self.parent()
        if isinstance(manager, TaskManager):
            manager.call_soon(lambda: None if self._orphan else self.progress.emit(percent, message))


class TaskManager(QObject):
    """One per application (``AppContext.tasks``)."""

    taskStarted = Signal(object)  # TaskHandle
    taskEnded = Signal(object)  # TaskHandle
    locksChanged = Signal()
    _deliver = Signal(object)

    def __init__(self, parent: QObject | None = None, workers: int = WORKERS):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="marlim3-ui")
        self._deliver.connect(self._invoke, Qt.ConnectionType.QueuedConnection)
        self._locks: dict[str, threading.Event] = {}
        self.active: list[TaskHandle] = []

    @Slot(object)
    def _invoke(self, fn: Callable[[], Any]) -> None:
        fn()

    def call_soon(self, fn: Callable[[], Any]) -> None:
        """Run ``fn`` on the GUI thread (safe from any thread)."""
        self._deliver.emit(fn)

    # ---- named locks

    def busy(self, name: str) -> bool:
        return name in self._locks

    def locks(self) -> list[str]:
        """The names held right now, in the order they were taken."""
        return list(self._locks)

    def acquire(self, name: str) -> threading.Event:
        """Hold ``name`` (raises ``TaskBusy``); returns the event that ``cancel(name)`` sets."""
        if name in self._locks:
            raise TaskBusy(name)
        ev = self._locks[name] = threading.Event()
        self.locksChanged.emit()
        return ev

    def release(self, name: str) -> None:
        if self._locks.pop(name, None) is not None:
            self.locksChanged.emit()

    def cancel(self, name: str) -> None:
        ev = self._locks.get(name)
        if ev is not None:
            ev.set()

    # ---- tasks

    def submit(self, fn: Callable[..., Any], *, title: str = "", cancellable: bool = False,
               exclusive: str | None = None, owner: QObject | None = None,
               pass_handle: bool = False) -> TaskHandle:
        """Run ``fn()`` (or ``fn(handle)``) on a worker thread; see the module docstring."""
        handle = TaskHandle(title, cancellable, exclusive, owner, parent=self)
        if exclusive is not None:
            handle.cancel_event = self.acquire(exclusive)  # cancel(name) and handle.cancel() agree
        self.active.append(handle)
        self.taskStarted.emit(handle)

        def finished(fut: Future[Any]) -> None:
            try:
                result = fut.result()
            except CancelledError:
                self.call_soon(lambda: self._end_and_delete(handle))
                return
            except BaseException as e:  # noqa: BLE001 - errors are reported, never swallowed
                err = e
                self.call_soon(lambda: self._fail(handle, err))
                return
            self.call_soon(lambda: self._finish(handle, result))

        handle.future = self._pool.submit(fn, handle) if pass_handle else self._pool.submit(fn)
        handle.future.add_done_callback(finished)
        return handle

    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
            on_error: Callable[[BaseException], None] | None = None, owner: QObject | None = None,
            **options: Any) -> TaskHandle:
        """``submit`` with callbacks: ``on_done(result)`` or ``on_error(exception)`` on the GUI thread."""
        handle = self.submit(fn, owner=owner, **options)
        if on_done is not None:
            handle.finished.connect(on_done)
        if on_error is not None:
            handle.failed.connect(on_error)
        return handle

    def _end(self, handle: TaskHandle) -> None:
        handle.done = True
        if handle in self.active:
            self.active.remove(handle)
        if handle.exclusive is not None:
            self.release(handle.exclusive)
        self.taskEnded.emit(handle)

    def _end_and_delete(self, handle: TaskHandle) -> None:
        self._end(handle)
        handle.deleteLater()

    def _finish(self, handle: TaskHandle, result: Any) -> None:
        self._end(handle)
        if not handle.orphaned:
            handle.finished.emit(result)
        handle.deleteLater()

    def _fail(self, handle: TaskHandle, err: BaseException) -> None:
        self._end(handle)
        if handle.orphaned:
            log.info("background task %r failed after its view closed: %s", handle.title, err)
        elif handle.isSignalConnected(QMetaMethod.fromSignal(handle.failed)):  # someone handles it
            log.warning("background task failed: %s%s", err, f" ({handle.title})" if handle.title else "",
                        exc_info=err)
            handle.failed.emit(err)
        else:  # nobody handles it: the unhandled-error hook logs and shows it
            sys.excepthook(type(err), err, err.__traceback__)
        handle.deleteLater()

    def shutdown(self) -> None:
        for ev in self._locks.values():
            ev.set()
        for handle in list(self.active):
            handle.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)
        _do_not_wait_at_exit(self._pool)


def _do_not_wait_at_exit(pool: ThreadPoolExecutor) -> None:
    """Python joins every pool thread at exit, so the process lingered (8-14 s) until a large read or a
    stuck update check ended. Their results are no longer wanted: the exit does not wait for them."""
    try:
        from concurrent.futures import thread as _cft

        for t in list(getattr(pool, "_threads", ())):
            _cft._threads_queues.pop(t, None)  # type: ignore[attr-defined]
    except (ImportError, AttributeError):
        pass
