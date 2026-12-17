"""Rules of a window as a whole: the session, closing and quitting, drops and app-wide messages.

``WindowRules`` is a mixin of ``MainWindow``:

* closing asks once for every unsaved tab of the window, and the last window also asks about
  running simulations and saves the session (Sair saves it once, before every window closes);
* models dropped on the window open as tabs, folders go to Resultados;
* messages from the services go to the active window: errors as a banner, notices as toasts.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication, QMessageBox

from ...app import preferences as pref
from ...core.i18n import tr
from .host import Window

log = logging.getLogger(__name__)

MODEL_SUFFIXES = (".mr3", ".json")


class WindowRules(Window):
    def _global(self, message: str, error: bool) -> None:
        """Application-wide messages go to the active window (or the only one)."""
        if not (self.isActiveWindow() or len(self.workspace.windows) <= 1 or QApplication.activeWindow() is None):
            return
        if error:
            log.warning("error shown: %s", message)
            self.banner.show_message("error", message)
        else:
            self.notify(message)
            if self.banner.isVisible() and self.banner.property("kind") == "info":
                self.banner.hide()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.drop_overlay.cover()

    def dragLeaveEvent(self, e) -> None:
        self.drop_overlay.hide()
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self.drop_overlay.hide()
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        models = [p for p in paths if p.suffix.lower() in MODEL_SUFFIXES and p.is_file()]
        folders = [p for p in paths if p.is_dir()]
        for p in models:
            self.open_path(p)
        if folders:
            self.show_results(folders)

    def restore_enabled(self) -> bool:
        return self.prefs.get(pref.RESTORE_SESSION)

    def save_session(self, paths: list[str] | None = None) -> None:
        if paths is None:
            paths = self.workspace.session_paths()
        self.prefs.set(pref.SESSION_FILES, paths)

    def restore_session(self, step: Callable[[int, int, str], None] | None = None) -> int:
        """Reopen the tabs of the previous session. Returns how many opened.

        ``step(n, total, name)`` is told before each model opens (the splash screen names it); the window
        is repainted between models, without taking input meanwhile."""
        if not self.restore_enabled():
            return 0
        paths = [p for p in self.prefs.get(pref.SESSION_FILES) if Path(p).is_file()]
        opened = 0
        for n, p in enumerate(paths, 1):
            if step is not None:
                step(n, len(paths), Path(p).name)
            if self.open_path(p, focus=False) is not None:
                opened += 1
            if step is not None:
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if opened:
            self.documents.setCurrentIndex(self.documents.count() - 1)
            self.show_page("models")
        return opened

    def quit_all(self) -> None:
        self.save_session()
        self.workspace.quitting = True
        try:
            QApplication.closeAllWindows()
        finally:
            self.workspace.quitting = False

    def _confirm_unsaved(self) -> bool:
        """One prompt for every unsaved tab of this window, and one for the AP / VFP file being edited.
        ``True`` when closing may go on."""
        if not self._confirm_unsaved_tabs():
            return False
        generator = getattr(self, "generator", None)
        ap_page = getattr(generator, "ap", None)
        return ap_page is None or ap_page.maybe_close()

    def _confirm_unsaved_tabs(self) -> bool:
        tabs = self.documents.all_tabs()
        for t in tabs:
            t.docs.flush()
        dirty = [t for t in tabs if t.is_dirty_now()]
        if not dirty:
            return True
        if len(dirty) == 1:
            self.focus_tab(dirty[0])
            return dirty[0].maybe_close()
        listing = "\n".join(f"• {t.title()}" for t in dirty)
        answer = QMessageBox.warning(self, tr("dialog.unsavedMany.title"),
                                     tr("dialog.unsavedMany.text", list=listing),
                                     QMessageBox.StandardButton.SaveAll | QMessageBox.StandardButton.Discard
                                     | QMessageBox.StandardButton.Cancel,
                                     QMessageBox.StandardButton.SaveAll)
        if answer == QMessageBox.StandardButton.SaveAll:
            return all(t.save() for t in dirty)
        return answer == QMessageBox.StandardButton.Discard

    def closeEvent(self, event) -> None:
        if not self._confirm_unsaved():
            event.ignore()
            return
        last = len(self.workspace.windows) == 1
        if last:
            active = [j for j in self.svc.jobs.jobs.values() if j.state in ("queued", "preparing", "running")]
            if active:
                answer = QMessageBox.question(self, tr("app.title"), tr("app.closeWithJobs", count=len(active)),
                                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                              QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
            if not self.workspace.quitting:
                self.save_session(self.workspace.session_paths([self]))
        if not self.workspace.layout_reset:  # Restaurar layout: the default position on the next start
            self.prefs.set(pref.WINDOW_GEOMETRY, self.saveGeometry())
        for t in self.documents.all_tabs():
            t.shutdown()
        self._idle_runs.shutdown()
        self.workspace.remove_window(self)
        if not self.workspace.windows:
            self.svc.shutdown()  # cancel operations and stop jobs when the last window closes
        event.accept()
