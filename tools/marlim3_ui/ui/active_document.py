"""The document of the window's current tab, seen through one stable object.

Pages that serve the whole window (Simulação, Resultados, Ferramentas,
Configurações) read ``docs.doc``, ``docs.value``, ``docs.schema`` and listen
to ``docs.pathChanged``. ``ActiveDocument`` gives them that interface for
whichever tab is current: attributes and methods are forwarded to the
current tab's ``DocumentController`` (an empty one when no tab is open) and
its signals are re-emitted. Switching tabs emits ``pathChanged`` and
``changed``, as if a new file had been opened.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .controller import DocumentController

FORWARDED = ("changed", "pathChanged", "selectionChanged", "helpChanged", "error", "notice", "checked")


class ActiveDocument(QObject):
    changed = Signal()
    pathChanged = Signal()
    selectionChanged = Signal(str, bool)
    helpChanged = Signal(str)
    error = Signal(str)
    notice = Signal(str)
    checked = Signal()
    activeChanged = Signal()  # the current tab changed (or closed)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._empty = DocumentController(self)
        self._ctl: DocumentController = self._empty

    @property
    def controller(self) -> DocumentController:
        return self._ctl

    def set_controller(self, ctl: DocumentController | None) -> None:
        ctl = ctl or self._empty
        if ctl is self._ctl:
            return
        self._disconnect()
        self._ctl = ctl
        for name in FORWARDED:
            getattr(ctl, name).connect(getattr(self, name))
        self.activeChanged.emit()
        self.pathChanged.emit()
        self.changed.emit()
        self.selectionChanged.emit(ctl.selection, False)
        self.helpChanged.emit(ctl.help_pointer)

    def _disconnect(self) -> None:
        if self._ctl is self._empty:
            return
        for name in FORWARDED:
            try:
                getattr(self._ctl, name).disconnect(getattr(self, name))
            except (RuntimeError, TypeError):  # already destroyed or never connected
                pass

    def __getattr__(self, name: str):
        # Only reached for names this object does not define: forward to the controller.
        if name.startswith("__") or name in ("_ctl", "_empty"):
            raise AttributeError(name)
        return getattr(self._ctl, name)
