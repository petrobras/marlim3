"""The pages of a window, the ones most sessions never open built the first time they are used.

Modelos and Simulação are built with the window. Resultados, Parametrização/VFP, Biblioteca and Ferramentas
wait in the page stack as empty placeholders until ``show_page`` shows them or code reaches them
(``window.results``, ``window.generator``…), and Preferências until it is opened; their modules are imported
then too. They were four fifths of the window's build time. A page built late reads the open model, the
settings and the preferences as they are then, so it looks as it would have had it been built with the
window. Resultados builds its own parts as they are used too (``results_page.ResultsPage``).

``PageHost`` is a mixin of ``MainWindow``: ``_init_pages`` fills the stack, ``built_page`` looks at a page
without building it (closing asks the AP and VFP tabs only if they exist).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from PySide6.QtWidgets import QStackedWidget, QWidget

from ..widgets import swap_in
from .host import Window

if TYPE_CHECKING:
    from ..generator.ap_file import APFilePage
    from ..generator_window import GeneratorWindow
    from ..library_page import LibraryPage
    from ..results_page import ResultsPage
    from ..settings_page import PreferencesDialog, SettingsPage
    from ..tools_page import ToolsPage

LAZY = ("results", "generator", "library", "tools")  # in the order of the activity bar


class _Placeholder(QWidget):
    """Where a page goes in the stack until it is built."""


def _build(name: str, window: PageHost) -> QWidget:
    if name == "results":
        from ..results_page import ResultsPage

        return ResultsPage(window.docs, window)  # Caso atual; Múltiplos resultados and the views when used
    if name == "generator":
        from ..generator_window import GeneratorWindow

        return GeneratorWindow(window.docs, window)  # Gerador de casos, AP and VFP
    if name == "library":
        from ..library_page import LibraryPage

        return LibraryPage(window.docs, window)  # profiles applied to models (Temperatura, Velocidade)
    from ..tools_page import ToolsPage

    return ToolsPage(window.docs, window)


class PageHost(Window):
    def _init_pages(self, built: dict[str, QWidget]) -> QStackedWidget:
        """The page stack: ``built`` (Modelos, Simulação) and a placeholder for each page built later."""
        self._preferences: PreferencesDialog | None = None
        self._page_widgets = dict(built) | {name: _Placeholder() for name in LAZY}
        self.pages = QStackedWidget()
        for w in self._page_widgets.values():
            self.pages.addWidget(w)
        self.pages.currentChanged.connect(lambda _i: self._update_actions())
        return self.pages

    def page(self, name: str) -> QWidget:
        """The page ``name``, built now if this is its first use (in its placeholder's place, shown if that was)."""
        widget = self._page_widgets[name]
        if not isinstance(widget, _Placeholder):
            return widget
        page = self._page_widgets[name] = _build(name, self)
        swap_in(self.pages, self.pages.indexOf(widget), page)
        if name == "generator":  # another file, or another state of it, for the commands
            self.generator.editorChanged.connect(self._update_actions)
        if hasattr(page, "tabChanged"):  # its own tabs are places to go back to (``shell/places.py``)
            page.tabChanged.connect(self._moved)
        return page

    def built_page(self, name: str) -> QWidget | None:
        """The page if it was built; nothing is built to answer."""
        widget = self._page_widgets.get(name)
        return None if widget is None or isinstance(widget, _Placeholder) else widget

    def side_editors(self) -> list[APFilePage]:
        """The AP and VFP tabs, if they were built: each edits a file that isn't a model."""
        page = self.built_page("generator")
        return [] if page is None else [self.generator.ap, self.generator.vfp]

    def side_editor(self) -> APFilePage | None:
        """The AP or VFP tab when it is the one shown: Desfazer, Refazer and Salvar act on its file, not on the
        model behind it."""
        return next((e for e in self.side_editors() if e.isVisibleTo(self)), None)

    @property
    def results(self) -> ResultsPage:
        return cast("ResultsPage", self.page("results"))

    @property
    def generator(self) -> GeneratorWindow:
        return cast("GeneratorWindow", self.page("generator"))

    @property
    def library(self) -> LibraryPage:
        return cast("LibraryPage", self.page("library"))

    @property
    def tools(self) -> ToolsPage:
        return cast("ToolsPage", self.page("tools"))

    @property
    def preferences(self) -> PreferencesDialog:
        """Preferências (a dialog), built the first time it is opened or used."""
        if self._preferences is None:
            from ..settings_page import PreferencesDialog

            self._preferences = PreferencesDialog(self.docs, self)
        return self._preferences

    @property
    def settings_page(self) -> SettingsPage:
        return self.preferences.page

    def show_page(self, name: str) -> None:
        if name == "settings":
            self.open_preferences()
            return
        self.docs.flush()
        self.pages.setCurrentWidget(self.page(name))
        self.activity.buttons[name].setChecked(True)
        if hasattr(self, "case_strip"):
            self.case_strip.update_visible()

    def current_page(self) -> str:
        w = self.pages.currentWidget()
        return next(n for n, p in self._page_widgets.items() if p is w)
