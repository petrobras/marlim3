"""Parts of a ``DocumentTab`` that need no state of their own beyond the tab's:

* ``ViewBar``: the view switcher, ▥ (panes of the current view) and ⋯ (sort, file items);
* ``LayoutMemory``: splitter sizes and collapsed panes, saved and restored through the preferences;
* ``TabMessages``: the banner (parse problems, a run to recover) and the dialogs about the file;
* ``FileActions``: open in the system application, show in the folder, copy the path.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QMenu, QMessageBox, QPushButton, QToolButton, QWidget,
)

from ..app import preferences as pref
from ..core.i18n import tr
from .overview.responsive import NARROW
from .widgets import PaneSplitter, PanesButton, icon_button

VIEWS = ("overview", "steady", "ducts", "table", "summary", "text", "sections", "fluids", "output", "transients")
VIEW_KEYS = {"overview": "app.tab.overview", "steady": "edit.tab.steady", "ducts": "edit.tab.ducts",
             "table": "edit.tab.table",
             "summary": "edit.tab.summary", "text": "edit.tab.text", "sections": "edit.tab.sections",
             "fluids": "edit.tab.fluids", "output": "edit.tab.output", "transients": "edit.tab.transients"}
PANEL_KEYS = {"explorer": ("work_top", "tree"), "inspector": ("work", "help")}  # toggle name -> splitter, pane
DEFAULT_SIZES = {"top": [36, 900], "overview": [620, 820], "xy": [520, 320], "work": [560, 260], "work_top": [300, 480],
                 "steady": [620, 820], "ducts": [860, 560], "text": [280, 900], "output": [600, 700], "transients": [300, 900],
                 "fluids_main": [420, 260], "fluids_split": [900, 380]}
# Panes the ▥ button offers per view: (splitter attribute, pane key); the timeline is above every view
TIMELINE = ("top", "timeline")
VIEW_PANES = {
    "overview": (TIMELINE, ("xy_split", "xy"), ("xy_split", "ambient"), ("work_top", "tree"), ("work_top", "table"),
                 ("work", "help")),
    "steady": (TIMELINE, ("xy_split", "xy"), ("xy_split", "ambient")),
    "ducts": (TIMELINE, ("xy_split", "xy"), ("xy_split", "ambient")),
    "table": (TIMELINE, ("work_top", "tree"), ("work_top", "table"), ("work", "help")),
    "summary": (TIMELINE,),
    "text": (TIMELINE, ("text_split", "tree")),
    "sections": (TIMELINE,),
    "fluids": (TIMELINE, ("fluids_main", "fluids"), ("fluids_split", "options"), ("fluids_main", "usage")),
    "output": (TIMELINE, ("output_split", "profiles"), ("output_split", "trends")),
    "transients": (TIMELINE, ("transients_split", "nav"), ("transients_split", "charts")),
}


def reveal_in_folder(path: Path) -> None:
    """Open the folder that holds ``path`` in the system file manager."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


class ViewBar(QWidget):
    """Tramo · Permanente · Dutos · Tabela · Resumo · Texto · Seções…, ▥ and ⋯; shown in the window's tab strip."""

    def __init__(self, tab):
        super().__init__(tab, objectName="viewBar")
        self.tab = tab
        bl = QHBoxLayout(self)
        bl.setContentsMargins(12, 2, 8, 2)
        bl.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        for i, name in enumerate(VIEWS):
            b = QToolButton(objectName="segment", checkable=True)
            b.setProperty("position", "first" if i == 0 else ("last" if i == len(VIEWS) - 1 else "middle"))
            self.group.addButton(b, i)
            self.buttons[name] = b
            bl.addWidget(b)
        # views that do not fit beside the tabs fold into this menu (the window still fits 1280 px)
        self.overflow_btn = icon_button("menu", tr("doc.moreViews"))
        self.overflow_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.overflow_menu = QMenu(self.overflow_btn)
        self.overflow_menu.aboutToShow.connect(self.fill_overflow)
        self.overflow_btn.setMenu(self.overflow_menu)
        self.overflow_btn.hide()
        bl.addWidget(self.overflow_btn)
        self.folded: list[str] = []
        self.fit_width = 0  # the width last given by the tab strip (0: everything shown)
        bl.addSpacing(8)
        self.panels_btn = PanesButton(self.panes, before_hide=lambda: self.tab.docs.flush())  # drafts first
        self.panels_menu = self.panels_btn.menu_
        bl.addWidget(self.panels_btn)
        bl.addSpacing(4)
        self.more_btn = icon_button("more", tr("doc.more"))
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        self.more_menu = QMenu(self.more_btn)
        self.more_menu.aboutToShow.connect(self.fill_more)
        self.more_btn.setMenu(self.more_menu)
        bl.addWidget(self.more_btn)

    def fit(self, width: int) -> None:
        """Show the views from the first while the bar stays within ``width``; the rest go to the menu.
        The current view is always shown."""
        self.fit_width = width
        current = self.tab.current_view() if hasattr(self.tab, "views") else None
        widths = {n: b.sizeHint().width() for n, b in self.buttons.items()}
        fixed = sum(w.sizeHint().width() for w in (self.panels_btn, self.more_btn)) + 40
        room = width - fixed - self.overflow_btn.sizeHint().width()
        folded: list[str] = []
        used = widths.get(current, 0) if current else 0
        for name in VIEWS:
            if name == current:
                continue
            if used + widths[name] <= room:
                used += widths[name]
            else:
                folded.append(name)
        if sum(widths.values()) + fixed <= width:
            folded = []
        self.folded = folded
        for name, b in self.buttons.items():
            b.setVisible(name not in folded)
        self.overflow_btn.setVisible(bool(folded))

    def refit(self) -> None:
        """After a view change: the current view must be among the buttons shown."""
        if self.fit_width:
            self.fit(self.fit_width)

    def fill_overflow(self) -> None:
        self.overflow_menu.clear()
        for name in self.folded:
            self.overflow_menu.addAction(tr(VIEW_KEYS[name]), lambda n=name: self.tab.show_view(n))

    def minimumSizeHint(self):  # noqa: N802 - Qt API
        hint = super().minimumSizeHint()
        first = self.buttons[VIEWS[0]].sizeHint().width()
        small = first + sum(w.sizeHint().width() for w in (self.overflow_btn, self.panels_btn, self.more_btn)) + 40
        hint.setWidth(min(hint.width(), small))
        return hint

    def panes(self, view: str | None = None) -> list[tuple[PaneSplitter, str]]:
        """The (splitter, pane key) pairs ▥ offers in ``view`` (the current one by default)."""
        return [(getattr(self.tab, sp), key) for sp, key in VIEW_PANES.get(view or self.tab.current_view(), ())]

    def fill_panels(self) -> None:
        self.panels_btn.fill()

    def show_all_panes(self) -> None:
        self.panels_btn.show_all()

    def fill_more(self) -> None:
        self.more_menu.clear()
        docs = self.tab.docs
        doc = docs.doc
        self.more_menu.addAction(tr("edit.sort"), docs.sort_by_schema).setEnabled(
            bool(doc and doc.visual_ok and docs.schema))
        self.more_menu.addSeparator()
        self.tab.files.menu(self.more_menu)

    def set_texts(self) -> None:
        for name, b in self.buttons.items():
            b.setText(tr(VIEW_KEYS[name]))
        self.panels_btn.retranslate()
        self.overflow_btn.setToolTip(tr("doc.moreViews"))
        self.overflow_btn.setAccessibleName(tr("doc.moreViews"))
        self.more_btn.setToolTip(tr("doc.more"))
        self.more_btn.setAccessibleName(tr("doc.more"))


class LayoutMemory(QObject):
    """Sizes and collapsed panes of the tab's splitters, kept in the preferences.

    Collapsed panes are restored at once; sizes when the tab is first shown (they need its real size).
    The XY/workbench split is remembered per width class (``overview/responsive.py``).
    """

    def __init__(self, tab, splitters: dict):
        super().__init__(tab)
        self.tab, self.prefs = tab, tab.prefs
        self.splitters: dict = {}
        self.pending: dict = {}
        self.restoring = True
        for name, sp in splitters.items():
            self._watch(name, sp)

    def _watch(self, name: str, sp) -> None:
        self.splitters[name] = sp
        sp.splitterMoved.connect(self.save)
        if isinstance(sp, PaneSplitter):
            sp.collapsedChanged.connect(lambda key, on, name=name: self.collapsed(key, on, name))

    def add(self, name: str, sp) -> None:
        """A splitter of a view built after the tab (its first showing): its remembered state at once."""
        self._watch(name, sp)
        self.restore([name])
        if self.tab.isVisible():
            self.apply_sizes()

    def restore(self, names=None) -> None:
        p = self.prefs
        if names is None:
            self.pending = {}
        for name in names if names is not None else list(self.splitters):
            sp = self.splitters[name]
            sizes = p.get(pref.PANE_SIZES.of(name)) if p is not None else None
            collapsed = list(p.get(pref.PANE_COLLAPSED.of(name)) if p is not None else [])
            if isinstance(sp, PaneSplitter):
                for panel_name, (s_name, key) in PANEL_KEYS.items():  # the View menu toggles win
                    if s_name == name:
                        visible = p.get(pref.PANEL_VISIBLE.of(panel_name)) if p is not None else True
                        collapsed = [k for k in collapsed if k != key] + ([] if visible else [key])
            self.pending[name] = (sizes or DEFAULT_SIZES[name], collapsed)
            self.restoring = True
            if isinstance(sp, PaneSplitter):
                for key in sp.panes:
                    sp.set_collapsed(key, key in collapsed)
            self.restoring = False

    def apply_sizes(self) -> None:
        """The sizes put aside by ``restore``: called when the tab is shown."""
        if not self.pending:
            return
        pending, self.pending = self.pending, {}
        self.restoring = True
        for name, (sizes, collapsed) in pending.items():
            sp = self.splitters[name]
            if isinstance(sp, PaneSplitter):
                if not sp.restore(sizes, collapsed):  # saved with another set of panes: the defaults
                    sp.restore(DEFAULT_SIZES[name], collapsed)
                continue
            try:
                sizes = [int(v) for v in sizes]
            except (TypeError, ValueError):
                sizes = DEFAULT_SIZES[name]
            if len(sizes) == sp.count():
                sp.setSizes(sizes)
        self.restoring = False

    def _tramo(self):
        return getattr(self.tab, "tramo", None)

    def save(self, *_a) -> None:
        tramo = self._tramo()
        if self.prefs is None or self.restoring or self.pending or (tramo is not None and tramo.applying):
            return
        for name, sp in self.splitters.items():
            if isinstance(sp, PaneSplitter):
                state = sp.state()
                self.prefs.set(pref.PANE_SIZES.of(name), state["sizes"])
                self.prefs.set(pref.PANE_COLLAPSED.of(name), state["collapsed"])
            elif name == "overview" and tramo is not None and tramo.mode == NARROW:
                continue  # one column shown: nothing to remember
            else:
                self.prefs.set(pref.PANE_SIZES.of(self.size_key(name)), sp.sizes())

    def size_key(self, name: str, mode: str | None = None) -> str:
        """Where a splitter's sizes are kept: one entry per splitter (Tramo has a single two-column class)."""
        return name

    def layout_changed(self, old: str, new: str) -> None:
        """Tramo changed width class: the split takes the sizes remembered for the new one."""
        if self.prefs is None or new == NARROW:
            return
        try:  # read back from an ini file (Windows too) the sizes are strings: "900", not 900
            sizes = [int(x) for x in self.prefs.get(pref.PANE_SIZES.of(self.size_key("overview", new))) or []]
        except (TypeError, ValueError):
            return
        if len(sizes) == 2 and sum(sizes) > 0:
            self.tab.overview.split.setSizes(sizes)

    def collapsed(self, key: str, collapsed: bool, splitter: str = "") -> None:
        name = next((n for n, (sp, k) in PANEL_KEYS.items() if k == key and sp == splitter), None)
        if collapsed and key == "table":
            self.tab.docs.flush()
        if name is not None:
            if self.prefs is not None and not self.splitters[splitter].is_detached(key):  # a drawer: not saved
                self.prefs.set(pref.PANEL_VISIBLE.of(name), not collapsed)
            self.tab.panelToggled.emit(name, not collapsed)
        self.save()


class FileActions(QObject):
    """What can be done with the file itself (⋯ menu, tab menu, parse-error banner)."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab

    def open_external(self) -> None:
        """Open the saved file in the system's default application for it."""
        path = self.tab.path
        if path is None:
            return
        if self.tab.dirty:
            self.tab.docs.notice.emit(tr("doc.openExternal.unsaved"))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def reveal(self) -> None:
        if self.tab.path is not None:
            reveal_in_folder(self.tab.path)

    def copy_path(self) -> None:
        if self.tab.path is not None:
            QApplication.clipboard().setText(str(self.tab.path))

    def menu(self, menu: QMenu) -> QMenu:
        has = self.tab.path is not None
        menu.addAction(tr("doc.openExternal"), self.open_external).setEnabled(has)
        menu.addAction(tr("doc.reveal"), self.reveal).setEnabled(has)
        menu.addAction(tr("doc.copyPath"), self.copy_path).setEnabled(has)
        return menu


class TabMessages(QObject):
    """The tab's banner and its questions: parse problems, a run to recover, a file changed on disk."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab, self.docs, self.banner = tab, tab.docs, tab.banner
        self.docs.confirm = self.confirm
        self.docs.changed.connect(self.changed)
        self.docs.error.connect(self.error)
        self.docs.notice.connect(self.notice)
        self.docs.externalChange.connect(self.external_change)
        tab.runs.jobsChanged.connect(self.check_unreconciled)
        tab.runs.runFailed.connect(self.run_failed)
        tab.runs.jobsChanged.connect(self.run_moved_on)
        self.run_error = False  # the banner shows a failed run of this case

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self.tab, title, text) == QMessageBox.StandardButton.Yes

    def error(self, message: str) -> None:
        self.banner.show_message("error", message)
        self.run_error = False

    def run_failed(self, message: str) -> None:
        job = self.tab.runs.current_job()
        actions = []
        win = self.tab.window()
        if job is not None and hasattr(win, "simulation"):
            from .shell.run_menu import show_run

            see = QPushButton(tr("run.showLog"))
            see.clicked.connect(lambda _c=False, job_id=job.id: show_run(win, job_id))
            actions.append(see)
        self.banner.show_message("error", message, actions)  # the run and its simulacao.log, a click away
        self.run_error = True

    def run_moved_on(self) -> None:
        """A failed run's message goes once the case runs again or completes (it is no longer the state)."""
        job = self.tab.runs.current_job()
        if self.run_error and job is not None and job.state != "failed":
            self.run_error = False
            self.banner.hide()

    def changed(self) -> None:
        self.tab.titleChanged.emit()
        doc = self.docs.doc
        if doc is not None and not doc.visual_ok and doc.parsed.issues:
            self.show_parse_issues()

    def notice(self, message: str) -> None:
        win = self.tab.window()
        if hasattr(win, "notify"):
            win.notify(message)  # a toast: the status bar holds state, not messages
        if self.banner.isVisible() and self.banner.property("kind") == "info":
            self.banner.hide()

    def open_text(self) -> None:
        """Texto at the first parse problem."""
        doc = self.docs.doc
        issue = doc.parsed.issues[0] if doc and doc.parsed.issues else None
        self.tab.goto_issue(issue.pointer if issue else "", issue.offset if issue else None)

    def show_parse_issues(self) -> None:
        doc = self.docs.doc
        lines = []
        for issue in doc.parsed.issues[:5]:
            where = ""
            if issue.offset is not None:
                line = doc.text.count("\n", 0, issue.offset) + 1
                col = issue.offset - (doc.text.rfind("\n", 0, issue.offset) + 1) + 1
                where = f" ({line}:{col})"
            lines.append(f"{issue.pointer or '/'}{where}: {issue.message}")
        text_btn = QPushButton(tr("doc.gotoText"))
        text_btn.clicked.connect(self.open_text)
        more = icon_button("more", tr("doc.more"))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(self.tab.files.menu(QMenu(more)))
        self.banner.show_message("error", tr("table.invalidDoc") + "\n" + "\n".join(lines), [text_btn, more])

    def check_unreconciled(self) -> None:
        runs = self.tab.runs
        job = runs.current_job()
        if job is None or not job.unreconciled:
            return
        btn = QPushButton(tr("run.recover.button"))

        def confirm() -> None:
            answer = QMessageBox.warning(self.tab, tr("run.recover.button"),
                                         tr("run.recover.confirm", input=job.input, output=job.output),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                         QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Yes:
                runs.recover(job)
                self.banner.hide()

        btn.clicked.connect(confirm)
        self.banner.show_message("warning", tr("run.recover.text", input=job.input, output=job.output), [btn])

    def external_change(self) -> None:
        box = QMessageBox(self.tab)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("dialog.external.title"))
        box.setText(tr("dialog.external.text", name=self.tab.title()))
        reload_btn = box.addButton(tr("dialog.external.reload"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("dialog.external.keep"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is reload_btn:
            self.docs.reload()
