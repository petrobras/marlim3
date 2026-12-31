"""What is wrong in the window's models: Problemas, *Verificar erros* and the runs that did not start.

``Checks`` is a mixin of ``MainWindow``. The bars tell a problem until it is put right: most changes are
noticed (an edit, a save, new settings, a run); what happens outside the program, such as a missing file
copied to its place, is looked for when the user comes back to it, or asks.
"""

from __future__ import annotations

from ...app.blocked_runs import RUN
from ..document_tab import DocumentTab
from .host import Window


class Checks(Window):
    def check_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            self.check_tab(tab)

    def check_tab(self, tab: DocumentTab) -> None:
        """Verificar erros: the model is checked again, the files it names included; the tab's bar and Problemas
        say what is wrong, and so does the window's bar about cases that did not start."""
        tab.messages.check()
        self.recheck_files()
        if self.svc.blocked.cases:
            self.svc.blocked.check()

    def check_runs(self) -> None:
        """Verificar erros in the window's bar, for the cases the last run left out."""
        self.docs.flush()
        self.svc.blocked.check(asked=True)

    def recheck_files(self) -> None:
        """The files the current model names are looked for again, for Problemas and the tab's bar: they come
        and go without the model changing."""
        self.bottom.refresh_problems()
        self._update_status_bar()
        tab = self.current_tab()
        if tab is not None:
            tab.messages.check_shown()

    def _came_back(self) -> None:
        """Back from another program, where a missing file may have been put in its place."""
        if self.bottom.problems.missing_files:
            self.recheck_files()

    def _dismissed(self, about: str) -> None:
        if about == RUN:
            self.svc.blocked.clear()  # not told again when they are checked

    # ---- Problemas

    def show_problems(self) -> None:
        self.set_bottom_visible(True)
        self.bottom.show_problems()

    def toggle_problems(self) -> None:
        showing = self.bottom.isVisible() and self.bottom.tabs.currentWidget() is self.bottom.problems
        if showing:
            self.set_bottom_visible(False)
        else:
            self.show_problems()
