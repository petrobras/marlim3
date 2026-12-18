"""The ``MainWindow`` its mixins see, for the type checker: at run time ``Window`` is ``object``.

The mixins (``CommandTargets`` and its parts,
``TabHost``, ``WindowRules``, ``PageHost``) use the window's widgets and services; declaring them
here lets mypy check the mixins without importing ``MainWindow`` (which imports them).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PySide6.QtWidgets import QMainWindow

if TYPE_CHECKING:
    class Window(QMainWindow):
        """What the mixins use of ``MainWindow``."""

        prefs: Any
        svc: Any
        docs: Any
        workspace: Any
        documents: Any
        runs: Any
        banner: Any
        simulation: Any
        recent_files: Any
        current_tab: Any
        add_tab: Any
        show_page: Any
        notify: Any
        open_preferences: Any
        restore_enabled: Any
        _remember: Any
        _idle_runs: Any
        _update_toolbar: Any
        _update_status_bar: Any
        _last_tab: Any
        # used by TabHost and WindowRules
        _connections: Any
        _update_actions: Any
        _update_all: Any
        _update_title: Any
        bottom: Any
        commands: Any
        engine_id: Any
        models: Any
        set_engine: Any
        state: Any
        status_items: Any
        drop_overlay: Any
        focus_tab: Any
        show_results: Any
        open_path: Any
        load: Any
        # built when first used (PageHost)
        built_page: Any
        activity: Any
        case_strip: Any

        @property
        def results(self) -> Any: ...

        @property
        def preferences(self) -> Any: ...
else:
    Window = object
