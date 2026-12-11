"""The command bar: one row for the file, where you are in it, and the run.

::

    [open][save][undo][redo] [Transiente ▾][BlackOil ▾] | model.mr3 › dutosProducao › 0
        ……… [engine ▾] [▶ Rodar ▾] [■] [status ▾] [search]

The buttons are the commands' own actions (same icon, tooltip with shortcut and enabled state
as the menus). The breadcrumb shows the selected JSON path of the current model; a level
selects that node. The engine button chooses this window's engine; Rodar's arrow and the
status chip's menu hold what the Tramo bar used to show (see ``run_menu.py``).
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QHBoxLayout, QMenu, QSizePolicy, QToolBar, QToolButton, QWidget

from ...app.commands import TOOLBAR
from ...core import results as results_mod
from ...core.i18n import tr
from .. import icons
from ..components.breadcrumb import Breadcrumb
from ..components.buttons import SplitButton
from ..components.status_chip import StatusChip
from ..live import Retranslatable, Themed
from ..widgets import icon_button
from .model_mode import ModelMode
from .run_menu import RESULT_MENU_STATES, fill_result_menu, fill_run_menu, show_run

MAX_LEVELS = 4  # path levels shown after the file name; deeper ones fold into "…"


def unescape(segment: str) -> str:
    return segment.replace("~1", "/").replace("~0", "~")


def crumbs(name: str, pointer: str) -> tuple[list[str], list[str]]:
    """Labels and the pointer each label selects, for file ``name`` and JSON ``pointer``."""
    segments = [s for s in pointer.split("/")[1:]] if pointer else []
    labels, targets = [name], [""]
    start = max(0, len(segments) - MAX_LEVELS)
    if start:
        labels.append("…")
        targets.append("/" + "/".join(segments[:start]))
    for i in range(start, len(segments)):
        labels.append(unescape(segments[i]))
        targets.append("/" + "/".join(segments[:i + 1]))
    return labels, targets


class CommandBar(Retranslatable, Themed, QToolBar):
    def __init__(self, window):
        super().__init__(objectName="commandBar")
        self.window_ = window
        self.setMovable(False)
        self.setFloatable(False)
        self.setIconSize(QSize(18, 18))
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        window.commands.fill_toolbar(self, TOOLBAR)
        for command_id in TOOLBAR:  # icons only: the tooltips name them, with the shortcut
            button = self.widgetForAction(window.commands.action(command_id))
            if button is not None:
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.mode = ModelMode(window)  # regime and fluid of the open model, each with its menu
        self.mode.action = self.mode_action = self.addWidget(self.mode)
        self.mode.refresh()
        self.addSeparator()

        self.crumb = Breadcrumb()
        self.crumb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # never widens the window
        self.crumb.setMinimumWidth(120)
        self.crumb.activated.connect(self._crumb_clicked)
        self._targets: list[str] = []
        self.crumb_action = self.addWidget(self.crumb)

        self.engine_btn = QToolButton(objectName="engineButton")
        self.engine_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.engine_btn.setPopupMode(QToolButton.InstantPopup)
        self.engine_btn.setAutoRaise(True)
        self.engine_menu = QMenu(self.engine_btn)
        self.engine_menu.aboutToShow.connect(self._fill_engine_menu)
        self.engine_btn.setMenu(self.engine_menu)
        self.addWidget(self.engine_btn)

        self.run_btn = SplitButton(objectName="runButton")
        self.run_btn.clicked.connect(window.run_current)
        self.run_menu = self.run_btn.menu_
        self.run_menu.aboutToShow.connect(lambda: fill_run_menu(self.run_menu, window))
        self.addWidget(self.run_btn)
        self.stop_btn = QToolButton(objectName="stopButton")
        self.stop_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.stop_btn.clicked.connect(lambda: window.runs.stop())
        self.stop_action = self.addWidget(self.stop_btn)

        chip = QWidget()
        cl = QHBoxLayout(chip)
        cl.setContentsMargins(8, 0, 0, 0)
        cl.setSpacing(2)
        self.status_chip = StatusChip()
        self.status_chip.clicked.connect(self._chip_clicked)
        self.result_btn = icon_button("menu", tr("bar.resultMenu"))
        self.result_btn.setObjectName("statusMenu")
        self.result_btn.setPopupMode(QToolButton.InstantPopup)
        self.result_menu = QMenu(self.result_btn)
        self.result_menu.aboutToShow.connect(lambda: fill_result_menu(self.result_menu, window, window.runs))
        self.result_btn.setMenu(self.result_menu)
        cl.addWidget(self.status_chip)
        cl.addWidget(self.result_btn)
        self.chip_action = self.addWidget(chip)
        self.addSeparator()
        self.addAction(window.commands.action("go.anything"))  # the palette, icon only
        self.addAction(window.commands.action("model.openFolder"))  # the open model's folder, icon only
        for command_id in ("go.anything", "model.openFolder"):
            button = self.widgetForAction(window.commands.action(command_id))
            if button is not None:
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.retranslate()

    # ---- state

    def update_state(self) -> None:
        w = self.window_
        tab = w.current_tab()
        runs = w.runs
        ok, why = runs.can_run()
        self.run_btn.setEnabled(tab is not None and ok)  # A22: no engine, no run; the tooltip says why
        self.run_btn.setToolTip(why or (runs.engine.name if runs.engine else tr("bar.run")))
        job = runs.current_job() if tab else None
        running = bool(job and results_mod.is_active(job.state))
        self.stop_action.setVisible(running)
        self.stop_btn.setEnabled(running and job.state != "stopping")
        self.chip_action.setVisible(tab is not None)
        if tab is not None:
            self.status_chip.set_state(runs.state, runs.status_error)
            self.result_btn.setVisible(runs.state in RESULT_MENU_STATES or runs.result_folder() is not None)
        engine = runs.engine
        self.engine_btn.setText(engine.name if engine else tr("status.noEngine"))
        self.engine_btn.setToolTip(tr("toolbar.engine"))
        self.update_crumb()

    def update_crumb(self) -> None:
        tab = self.window_.current_tab()
        self.crumb_action.setVisible(tab is not None)
        if tab is None:
            return
        labels, self._targets = crumbs(tab.title(), tab.docs.selection)
        self.crumb.set_parts(labels)

    def _crumb_clicked(self, index: int) -> None:
        tab = self.window_.current_tab()
        if tab is not None and index < len(self._targets):
            tab.docs.select(self._targets[index])

    def _chip_clicked(self) -> None:
        """The case's status: its last run in Simulação, with the engine log (a failure explained there)."""
        job = self.window_.runs.current_job() if self.window_.current_tab() is not None else None
        if job is not None:
            show_run(self.window_, job.id)

    # ---- engine

    def _fill_engine_menu(self) -> None:
        w = self.window_
        menu = self.engine_menu
        menu.clear()
        group = QActionGroup(menu)
        default = w.svc.settings.default_engine()
        title = menu.addAction(tr("toolbar.engine"))
        title.setEnabled(False)
        a = menu.addAction(tr("toolbar.engine.default", name=default.name if default else "—"))
        a.setCheckable(True)
        a.setChecked(w.engine_id is None)
        a.triggered.connect(lambda: w.set_engine(None))
        group.addAction(a)
        for e in w.svc.settings.engines:
            if not e.enabled:
                continue
            a = menu.addAction(e.name)
            a.setCheckable(True)
            a.setChecked(w.engine_id == e.id)
            a.triggered.connect(lambda _c=False, i=e.id: w.set_engine(i))
            group.addAction(a)
        menu.addSeparator()
        menu.addAction(w.commands.action("simulation.engine"))

    # ---- language and theme

    def retranslate(self) -> None:
        self.run_btn.setText(tr("bar.run"))
        self.stop_btn.setText(tr("bar.stop"))
        self.result_btn.setToolTip(tr("bar.resultMenu"))
        self.result_btn.setAccessibleName(tr("bar.resultMenu"))
        self.crumb.setAccessibleName(tr("bar.path"))
        self.apply_theme()
        if hasattr(self.window_, "documents"):
            self.update_state()

    def apply_theme(self) -> None:
        self.run_btn.setIcon(icons.icon("run", "success", active="success"))
        self.stop_btn.setIcon(icons.icon("stop", "error", active="error"))
        self.engine_btn.setIcon(icons.icon("engine", "muted", active="text"))
