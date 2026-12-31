"""``AppContext``: the composition root. One per application, attached to the ``QApplication``.

It owns what every window shares: preferences and services (settings, jobs, batch,
clipboard), the ``TaskManager``, the ``Workspace`` (windows, closed tabs, open documents)
and the theme state. Nothing in ``ui/`` keeps mutable state at module level: code reaches
the shared objects through ``context()``.

``__main__`` builds the context with the real services; tests install a fresh one for each
test (``install(AppContext(...))``). Without an explicit one, ``context()`` makes a default
context on first use, so tools such as the gallery need no set-up.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QObject

from .tasks import TaskManager
from .workspace import Workspace

if TYPE_CHECKING:
    from .preferences import Preferences
    from .services import Services

_ATTRIBUTE = "_marlim3_context"


class AppContext(QObject):
    def __init__(self, services: Services | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.tasks = TaskManager(self)
        self.workspace = Workspace(self)
        self._services = services
        self.theme: Any = None  # ui.theme.ThemeState, made by the theme module on first use
        self.language: Any = None  # the QTranslator of Qt's own strings (ui/live.py), made on first use

    @property
    def services(self) -> Services:
        if self._services is None:
            from .services import Services

            self._services = Services(tasks=self.tasks)
        return self._services

    def set_services(self, services: Services | None) -> None:
        self._services = services

    @property
    def prefs(self) -> Preferences:
        return self.services.prefs

    def shutdown(self) -> None:
        """Stop background work and running engines (bounded waits)."""
        if self._services is not None:
            self._services.shutdown()
        self.tasks.shutdown()


def _application() -> QCoreApplication:
    app = QCoreApplication.instance()
    if app is None:
        raise RuntimeError("the application context needs a QApplication")
    return app


def has_context() -> bool:
    app = QCoreApplication.instance()
    return app is not None and getattr(app, _ATTRIBUTE, None) is not None


def context() -> AppContext:
    """The application's context (a default one is made on first use)."""
    app = _application()
    ctx = getattr(app, _ATTRIBUTE, None)
    if ctx is None:
        ctx = install(AppContext())
    return ctx


def install(ctx: AppContext) -> AppContext:
    """Make ``ctx`` the application's context; the theme state carries over (it mirrors the stylesheet)."""
    app = _application()
    old = getattr(app, _ATTRIBUTE, None)
    if old is not None and old is not ctx:
        if ctx.theme is None:
            ctx.theme = old.theme
        if ctx.language is None:
            ctx.language = old.language
    ctx.setParent(app)
    setattr(app, _ATTRIBUTE, ctx)
    return ctx
