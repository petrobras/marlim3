"""Main window: activity bar, command bar, document tabs, pages and status bar.

Layout::

    ┌──┬──────────────────────────────────────────────────────────┐
    │  │ command bar: Abrir Salvar … │ model › path │ ▶ Rodar ▾ ⌕  │
    │▣ ├──────────────────────────────────────────────────────────┤
    │▶ │ caso1.mr3 ● × │ caso2.mr3 × │       Tramo Tabela … ▥ ⋯   │
    │📈│ page (Modelos · Simulação · Resultados · Ferramentas)     │
    │🛠│                                                          │
    │⚙ ├──────────────────────────────────────────────────────────┤
    │  │ status: problems · activity · Ln/Col · engine            │
    └──┴──────────────────────────────────────────────────────────┘

Several models stay open as tabs; a tab can move to a new window. The pages that serve the
whole window read the current tab through ``ActiveDocument``.

The window is assembled here; its behaviour lives in ``ui/shell/``: ``TabHost`` (tabs and
panels), ``CommandTargets`` (what the commands run), ``WindowRules`` (session, closing,
drops, app-wide messages), plus the widgets (command bar, status items, palette, start page,
activity bar). What spans windows (recent files, the session's paths, the tab that shows a
file) is ``app/workspace.py``.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from ..app import preferences as pref
from ..app.commands import DEMOS, RECENT
from ..app.context import context
from ..app.preferences import Preferences
from ..app.services import services
from ..core.i18n import tr
from ..resources import app_icon_path
from .active_document import ActiveDocument
from .bottom_panel import BottomPanel
from .busy import busy
from .command_actions import CommandActions
from .components.toast import Toast
from .document_tab import DocumentTab
from .document_tabs import DocumentTabWidget
from .live import Retranslatable, Themed
from . import unit_prefs
from .results_page import ResultsPage
from .run_controller import RunController
from .settings_page import PreferencesDialog
from .shell.activity_bar import ActivityBar
from .shell.command_bar import CommandBar
from .shell.command_targets import CommandTargets
from .shell.file_menus import fill_demos, fill_recent
from .shell.drop_overlay import DropOverlay
from .shell.start_page import StartPage
from .shell.status_bar import StatusItems
from .shell.tab_host import TabHost
from .shell.window_rules import WindowRules
from .simulation_page import SimulationPage
from .generator_window import GeneratorWindow
from .library_page import LibraryPage
from .shell.case_strip import CaseStrip
from .tools_page import ToolsPage
from .widgets import Banner, BannerSlot, connect_while

MIN_WIDTH, MIN_HEIGHT = 1024, 640
DEFAULT_SIZE = (1480, 900)


def windows() -> list[MainWindow]:
    """Every open window, in the order they opened (``context().workspace``)."""
    return context().workspace.windows


class MainWindow(Retranslatable, Themed, CommandTargets, TabHost, WindowRules, QMainWindow):
    def __init__(self, prefs: Preferences | QSettings | None = None):
        super().__init__()
        self.prefs = Preferences.of(prefs) if prefs is not None else services().prefs
        unit_prefs.load(self.prefs)  # the units shown, before any view reads them
        self.svc = services()
        self.workspace = context().workspace
        self.docs = ActiveDocument(self)
        self._idle_runs = RunController(self.docs, self)  # stands in when no tab is open
        self.engine_id: str | None = None  # this window's engine choice (None = default)
        self._connections: dict[DocumentTab, list] = {}
        self._last_tab: DocumentTab | None = None
        self.setWindowIcon(QIcon(str(app_icon_path())))
        self.setAcceptDrops(True)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)  # every page fits; panes scroll below their content
        self.resize(*DEFAULT_SIZE)

        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.activity = ActivityBar()
        row.addWidget(self.activity)
        right = QWidget(objectName="workspace")
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        row.addWidget(right, 1)
        self.banner = Banner()  # application-wide messages (documents have their own)
        col.addWidget(BannerSlot(self.banner, (12, 8, 12, 0)))
        col.addWidget(self._build_pages(), 1)
        self.setCentralWidget(central)
        self.drop_overlay = DropOverlay(central)  # shown while files are dragged over
        for name, b in self.activity.buttons.items():
            b.clicked.connect(lambda _c=False, n=name: self.show_page(n))

        self.commands = CommandActions(self)  # every action, its shortcut, icon and enabled state
        self.command_bar = self.toolbar = CommandBar(self)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.command_bar)
        self.status_items = StatusItems(self)
        self.problems_btn, self.sb_engine = self.status_items.problems, self.status_items.engine
        dynamic = self.commands.build_menu_bar(self.menuBar())  # relabelled in place on a language change
        self.recent_menu, self.demos_menu = dynamic[RECENT], dynamic[DEMOS]
        self.recent_menu.aboutToShow.connect(lambda: fill_recent(self.recent_menu, self))
        self.demos_menu.aboutToShow.connect(lambda: fill_demos(self.demos_menu, self))
        self._connect()
        if self.svc.settings_error:
            self.banner.show_message("error", tr("settings.invalidFile", error=self.svc.settings_error))
        geometry = self.prefs.get(pref.WINDOW_GEOMETRY)
        if geometry is None or not self.restoreGeometry(geometry):
            self._fit_to_screen()
        self.show_page("simulation")  # without a document the window opens on Simulação
        self._update_all()
        self.workspace.add_window(self)

    def _build_pages(self) -> QSplitter:
        """The pages (Modelos: start page or tabs; Simulação; Resultados; Ferramentas) over the bottom panel."""
        self.documents = DocumentTabWidget()
        self.start = StartPage(self)
        self.models = QStackedWidget()
        self.models.addWidget(self.start)
        self.models.addWidget(self.documents)
        self.simulation = SimulationPage(self.docs, self)
        self._results: ResultsPage | None = None  # Caso atual and Múltiplos resultados: built when first used
        self.generator = GeneratorWindow(self.docs, self)  # Casos and AP / VFP
        self.library = LibraryPage(self.docs, self)  # profiles applied to models (Temperatura, Velocidade)
        self.tools = ToolsPage(self.docs, self)
        self.preferences = PreferencesDialog(self.docs, self)
        self.settings_page = self.preferences.page
        self.pages = QStackedWidget()
        self._page_widgets = {"models": self.models, "simulation": self.simulation, "results": QWidget(),
                              "generator": self.generator, "library": self.library, "tools": self.tools}
        for w in self._page_widgets.values():
            self.pages.addWidget(w)
        self.bottom = BottomPanel(self)
        self.bottom.closed.connect(lambda: self.set_bottom_visible(False))
        self.bottom.setMinimumHeight(90)
        self.bottom.setVisible(self.prefs.get(pref.BOTTOM_VISIBLE))
        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.setHandleWidth(5)
        top = QWidget()  # the open models (Simulação, Resultados…) over the page
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        self.case_strip = CaseStrip(self)
        tl.addWidget(self.case_strip)
        tl.addWidget(self.pages, 1)
        self.vsplit.addWidget(top)
        self.vsplit.addWidget(self.bottom)
        self.vsplit.setStretchFactor(0, 1)
        sizes = self.prefs.get(pref.BOTTOM_SPLITTER)
        try:
            self.vsplit.setSizes([int(x) for x in sizes] if sizes else [700, 200])
        except (TypeError, ValueError):
            self.vsplit.setSizes([700, 200])
        self.vsplit.splitterMoved.connect(lambda *_: self.prefs.set(pref.BOTTOM_SPLITTER, self.vsplit.sizes()))
        return self.vsplit

    def _connect(self) -> None:
        self.docs.changed.connect(self._update_status_bar)  # after the Problemas list refreshed
        self.docs.selectionChanged.connect(lambda *_: self.command_bar.update_crumb())
        self.docs.pathChanged.connect(self.command_bar.update_crumb)
        self.documents.currentChanged.connect(self._current_changed)
        self.documents.bar.closeRequested.connect(lambda i: self.close_tab(self.documents.tab(i)))
        self.documents.bar.detachRequested.connect(self._detach_index)
        self.documents.bar.menuRequested.connect(self._tab_menu)
        self.workspace.recentChanged.connect(self.start.refresh)
        connect_while(self, self.svc.error, lambda m: self._global(m, True))
        connect_while(self, self.svc.notice, lambda m: self._global(m, False))
        connect_while(self, self.svc.progress, lambda _tool, m: self.statusBar().showMessage(m, 6000))
        connect_while(self, self.svc.jobsChanged, lambda *_: self._update_status_bar())
        self.svc.settingsChanged.connect(self._update_status_bar)
        self.svc.settingsChanged.connect(self._update_toolbar)

    def _fit_to_screen(self) -> None:
        """First run: the default size, shrunk to the work area (taskbar excluded) and centred."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        w = min(DEFAULT_SIZE[0], int(area.width() * 0.95))
        h = min(DEFAULT_SIZE[1], int(area.height() * 0.9))
        self.resize(w, h)
        self.move(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2)

    # ---- pages

    @property
    def results(self) -> ResultsPage:
        """Resultados, built the first time it is shown or used: its charts are most of the window's
        start-up time, and many sessions never open it."""
        if self._results is None:
            placeholder = self._page_widgets["results"]
            shown = self.pages.currentWidget() is placeholder
            with busy():
                self._results = ResultsPage(self.docs, self)
            self.pages.insertWidget(self.pages.indexOf(placeholder), self._results)
            self._page_widgets["results"] = self._results
            self.pages.removeWidget(placeholder)
            placeholder.deleteLater()
            if shown:
                self.pages.setCurrentWidget(self._results)
        return self._results

    def show_page(self, name: str) -> None:
        if name == "settings":
            self.open_preferences()
            return
        self.docs.flush()
        if name == "results":
            self.results  # noqa: B018 - built on first use
        self.pages.setCurrentWidget(self._page_widgets[name])
        self.activity.buttons[name].setChecked(True)
        if hasattr(self, "case_strip"):
            self.case_strip.update_visible()

    def current_page(self) -> str:
        w = self.pages.currentWidget()
        return next(n for n, p in self._page_widgets.items() if p is w)

    # ---- recent files (``Workspace`` keeps them; every window's start page follows)

    def recent_files(self) -> list[str]:
        return self.workspace.recent(self.prefs)

    def _remember(self, path: Path) -> None:
        self.workspace.remember(self.prefs, path)

    def forget_recent(self, path: str) -> None:
        self.workspace.forget(self.prefs, path)

    # ---- state shown in the chrome

    def _update_all(self) -> None:
        self._update_title()
        self._update_actions()
        self._update_toolbar()
        self._update_status_bar()

    def _update_title(self) -> None:
        tab = self.current_tab()
        if tab is None:
            self.setWindowTitle(tr("app.title"))
        else:
            mark = "• " if tab.is_dirty_now() else ""
            self.setWindowTitle(f"{mark}{tab.title()} — {tr('app.title')}")

    def _update_actions(self) -> None:
        if hasattr(self, "commands") and hasattr(self, "command_bar"):
            self.commands.update(self.state())

    def _update_toolbar(self) -> None:
        if hasattr(self, "command_bar"):
            self.command_bar.update_state()
            self._update_actions()

    def _update_status_bar(self) -> None:
        if hasattr(self, "status_items"):
            self.status_items.refresh()

    def notify(self, message: str, kind: str = "info") -> None:
        """A notice that needs no action, as a toast over the window (errors use the banner instead)."""
        Toast.for_window(self).show_message(message, kind)

    # ---- language and theme

    def apply_theme(self) -> None:
        self._update_actions()  # the theme choice in the menu
        self.settings_page.appearance.fill()  # the menu and Preferências show the same choice
        self.bottom.problems.refresh()
        self._update_toolbar()

    def retranslate(self) -> None:
        self.commands.retranslate()  # menus and actions relabel in place
        self._update_all()
