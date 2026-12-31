"""What the commands run: the methods ``app/commands.py`` names, and ``state()`` they are enabled by.

``CommandTargets`` is a mixin of ``MainWindow``: every menu item, shortcut and toolbar button calls one of its methods.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox

from ...app import preferences as pref
from ...app.commands import AppState
from ...core import i18n
from ...core import results as results_mod
from ...core.i18n import tr
from .. import errors, live, theme
from ..busy import busy
from ..document_tab import DocumentTab
from ..live import broadcast_theme
from .create_targets import CreateTargets
from .host import Window as _Window
from .palette import CommandPalette


class FileTargets(_Window):
    """Open, save and the file of a tab."""

    def open_dialog(self) -> None:
        recent = self.recent_files()
        start = str(Path(recent[0]).parent) if recent else str(Path.home())
        paths, _ = QFileDialog.getOpenFileNames(self, tr("dialog.open.title"), start, tr("dialog.open.filter"))
        for p in paths:
            self.open_path(p)

    def open_path(self, path: str | Path, focus: bool = True) -> DocumentTab | None:
        """Open ``path`` in a new tab, or focus the tab (in any window) that already shows it."""
        p = Path(path).expanduser()
        p = p.resolve() if p.exists() else p
        found = self.workspace.find_tab(p)
        if found is not None:
            w, tab = found
            if focus:
                w.focus_tab(tab)
            return tab
        tab = self.load(p)
        if tab is None:
            return None
        self._remember(tab.path)
        self.add_tab(tab, focus=focus)
        tab.messages.check_unreconciled()
        return tab

    def load(self, path: Path) -> DocumentTab | None:
        """A tab with the model at ``path`` open, not in the window yet; ``None`` if it does not open (the
        banner says why)."""
        tab = DocumentTab(self.prefs, self.documents.tab_parent)  # built where it goes: added without moving
        errors: list[str] = []

        def collect(message: str) -> None:
            errors.append(message)

        about = f"open:{path}"  # told until this file opens
        tab.docs.error.connect(collect)
        if not tab.open(path):
            self.banner.show_message("error", "\n".join(errors) or str(path), about=about)
            tab.shutdown()
            tab.deleteLater()
            return None
        tab.docs.error.disconnect(collect)
        self.banner.settle(about)
        return tab

    def new_window(self, path: str | Path | None = None) -> QMainWindow:
        w = type(self)(self.prefs)
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.show()
        if path:
            w.open_path(path)
        return w

    def save(self) -> bool:
        shown = self.side_editor() or self.current_tab()
        return shown.save() if shown else False

    def save_as(self) -> bool:
        shown = self.side_editor() or self.current_tab()
        return shown.save_as() if shown else False

    def save_all(self) -> bool:
        for t in self.documents.all_tabs():
            if t.dirty and not t.save():
                return False
        return all(editor.save() for editor in self.side_editors() if editor.is_dirty_now())

    def save_tab(self, tab: DocumentTab) -> None:
        tab.save()

    def copy_tab_path(self, tab: DocumentTab) -> None:
        QApplication.clipboard().setText(str(tab.path))

    def reveal_tab(self, tab: DocumentTab) -> None:
        tab.files.reveal()

    def open_tab_external(self, tab: DocumentTab) -> None:
        tab.files.open_external()

    def open_current_external(self) -> None:
        if self.current_tab() is not None:
            self.current_tab().files.open_external()

    def reveal_current(self) -> None:
        if self.current_tab() is not None:
            self.current_tab().files.reveal()

    def reload_current(self) -> None:
        self.docs.reload()

    def undo(self) -> None:
        (self.side_editor() or self.docs).undo()

    def redo(self) -> None:
        (self.side_editor() or self.docs).redo()

    def sort_by_schema(self) -> None:
        self.docs.sort_by_schema()


class RunTargets(_Window):
    """Running, the batch, results and the engine."""

    def run_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            self.run_tab(tab)

    def run_tab(self, tab: DocumentTab) -> None:
        ok, why = tab.runs.can_run()
        if not ok:
            tab.messages.cannot_run(why)
            return
        tab.runs.run(tab)

    def stop_current(self) -> None:
        self.runs.stop()

    def stop_all(self) -> None:
        self.svc.jobs.stop_all()

    def export_tplppl_current(self) -> None:
        self.runs.export_tplppl(self)

    def add_tab_to_batch(self, tab: DocumentTab) -> None:
        if tab.path is None:
            return
        n = self.svc.add_to_batch([tab.path])
        self.svc.notice.emit(tr("batch.addedOne", path=tab.path) if n else tr("batch.already", path=tab.path))
        self.show_batch()

    def add_current_to_batch(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            self.add_tab_to_batch(tab)

    def show_batch(self) -> None:
        self.show_page("simulation")
        self.simulation.focus_batch()

    def open_current_results(self) -> None:
        """The open model's results: Resultados follows that case."""
        if self.runs.result_folder() is not None:
            self.show_page("results")

    def show_results(self, folders: list[Path]) -> None:
        """Folders of results (a run's, dropped ones…): added to Resultados › Múltiplos resultados, shown there."""
        self.show_page("results")
        self.results.show_folders(folders)

    def add_results_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("start.addResults"), str(Path.home()))
        if folder:
            self.show_results([Path(folder)])

    def configure_engine(self) -> None:
        self.open_preferences("engines")

    def set_engine(self, engine_id: str | None) -> None:
        self.engine_id = engine_id
        for t in self.documents.all_tabs():
            t.runs.set_engine(engine_id)
        self._idle_runs.set_engine(engine_id)
        self._update_toolbar()
        self._update_status_bar()


class AppTargets(_Window):
    """The state commands are enabled by, appearance, language and help."""

    def state(self, tab: DocumentTab | None = None) -> AppState:
        """What the commands' states depend on, for ``tab`` (default: the current one, or the AP or VFP file shown)."""
        side, tab = (self.side_editor(), self.current_tab()) if tab is None else (None, tab)
        doc = tab.docs.doc if tab is not None else None
        runs = tab.runs if tab is not None else self.runs
        job = runs.current_job() if tab is not None else None
        bottom = getattr(self, "bottom", None)
        edited = side.history if side is not None else doc
        return AppState(
            has_tab=tab is not None, has_doc=doc is not None, has_path=bool(tab is not None and tab.path),
            is_branch=bool(doc and doc.visual_ok and tab.docs.schema and not tab.kind.is_network),
            side_file=side is not None, can_go_back=bool(self._trail.past),
            dirty=side.is_dirty_now() if side is not None else bool(tab is not None and tab.is_dirty_now()),
            any_dirty=any(t.is_dirty_now() for t in [*self.documents.all_tabs(), *self.side_editors()]),
            can_undo=bool(edited and edited.can_undo), can_redo=bool(edited and edited.can_redo),
            can_sort=bool(doc and doc.visual_ok and tab.docs.schema), can_run=bool(runs.can_run()[0]),
            running=bool(job and results_mod.is_active(job.state) and job.state != "stopping"),
            has_results=bool(tab is not None and tab.runs.result_folder()), has_closed=bool(self.workspace.closed),
            tab_count=self.documents.count(), tab_index=self.documents.indexOf(tab) if tab is not None else -1,
            explorer=bool(tab is not None and tab.panel_visible("explorer")),
            inspector=bool(tab is not None and tab.panel_visible("inspector")),
            bottom=bool(bottom is not None and bottom.isVisibleTo(self)), theme=theme.mode(),
            language=i18n.language(), restore_session=self.restore_enabled(), full_screen=self.isFullScreen(),
            check_updates=bool(self.prefs.get(pref.UPDATE_CHECK)),
            high_contrast=bool(self.prefs.get(pref.HIGH_CONTRAST)))

    def set_restore_enabled(self, on: bool) -> None:
        self.prefs.set(pref.RESTORE_SESSION, bool(on))

    def set_update_check(self, on: bool) -> None:
        self.prefs.set(pref.UPDATE_CHECK, bool(on))

    def focus_region(self, step: int) -> None:
        """F6 / Shift+F6: the next or previous region of the window takes the focus."""
        from .regions import move

        move(self, step)

    def toggle_full_screen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def open_logs(self) -> None:
        errors.open_log_folder()

    def open_preferences(self, section: str | None = None) -> None:
        self.docs.flush()
        self.preferences.open_section(section)

    def language(self) -> str:
        return i18n.language()

    def set_theme(self, name: str) -> None:
        """Theme mode (``theme.SYSTEM``, ``DARK`` or ``LIGHT``), for every window, at once."""
        self.prefs.set(pref.THEME, name)
        self._reapply_theme()

    def set_high_contrast(self, on: bool) -> None:
        """Exibir › Alto contraste: the high-contrast colours even when the system does not ask."""
        self.prefs.set(pref.HIGH_CONTRAST, bool(on))
        self._reapply_theme()

    def set_font_size(self, points: float) -> None:
        """Interface font size in points (0 = system default), for every window, at once."""
        self.prefs.set(pref.FONT_SIZE, float(points or 0))
        self._reapply_theme()

    def set_density(self, density: str) -> None:
        """``theme.COMFORTABLE`` or ``theme.COMPACT``, for every window, at once."""
        self.prefs.set(pref.DENSITY, density)
        self._reapply_theme()

    def _reapply_theme(self) -> None:
        with busy(self, tr("notice.applyingLook")):  # restyling every widget takes seconds with cases open
            theme.apply(QApplication.instance(), self.prefs.get(pref.THEME), self.prefs.get(pref.FONT_SIZE),
                        self.prefs.get(pref.DENSITY), self.prefs.get(pref.HIGH_CONTRAST))
            broadcast_theme()  # every window and widget restyles itself

    def set_language(self, code: str) -> None:
        self.prefs.set(pref.LANGUAGE, code)
        with busy():
            live.set_language(code)  # every window and widget relabels itself, Qt's dialogs too

    def show_palette(self, query: str = "") -> None:
        if getattr(self, "command_palette", None) is None:
            self.command_palette = CommandPalette(self)
        self.command_palette.open(query)

    def copy_diagnostics(self) -> None:
        """Versions, platform, engines and the log file, for a bug report."""
        QApplication.clipboard().setText(errors.diagnostic_text())
        self.notify(tr("notice.diagnosticsCopied"), "success")

    def about(self) -> None:
        from ..splash import about_html

        QMessageBox.about(self, tr("menu.about"), about_html())  # the tools' version, not the configured engine's


class CommandTargets(CreateTargets, FileTargets, RunTargets, AppTargets):
    """Every method a command names."""
