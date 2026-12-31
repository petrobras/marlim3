"""Parts of a ``DocumentTab`` that need no state of their own beyond the tab's:

* ``ViewBar``: the view switcher, ▥ (panes of the current view) and ⋯ (sort, file items);
* ``DocumentKind``: whether the document is a network, and the views it has;
* ``LayoutMemory``: splitter sizes and collapsed panes, saved and restored through the preferences;
* ``TabMessages``: the banner (parse problems, a run that failed, *Verificar erros*) and the dialogs about the file;
* ``FileActions``: open in the system application, show in the folder, copy the path.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QMenu, QMessageBox, QPushButton, QToolButton, QWidget,
)

from ..app import preferences as pref
from ..core import jsonpointer as jp
from ..core.i18n import tr
from ..core.jsondoc import Issue
from ..core.network import is_network
from ..core.results_service import file_stamp
from .overview.responsive import NARROW
from .problems import problems, ready
from .widgets import PaneSplitter, PanesButton, icon_button

VIEWS = ("overview", "steady", "ducts", "sections", "fluids", "transients", "output", "summary", "network", "table",
         "text")
NETWORK_VIEWS = ("network", "table", "text")  # what a network's document shows; a branch's shows the others
MODEL_VIEWS = tuple(v for v in VIEWS if v != "network")
VIEW_KEYS = {"overview": "app.tab.overview", "steady": "edit.tab.steady", "ducts": "edit.tab.ducts",
             "table": "edit.tab.table",
             "summary": "edit.tab.summary", "text": "edit.tab.text", "sections": "edit.tab.sections",
             "fluids": "edit.tab.fluids", "output": "edit.tab.output", "transients": "edit.tab.transients",
             "network": "edit.tab.network"}
PANEL_KEYS = {"explorer": ("work_top", "tree"), "inspector": ("work", "help")}  # toggle name -> splitter, pane
DEFAULT_SIZES = {"top": [36, 900], "overview": [620, 820], "xy": [520, 320], "work": [560, 260], "work_top": [300, 480],
                 "steady": [620, 820], "ducts": [860, 560], "text": [280, 900], "output": [600, 700], "transients": [300, 900],
                 "fluids_main": [420, 260], "fluids_split": [900, 380], "network": [960, 400], "network_left": [520, 220],
                 "network_right": [460, 300]}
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
    "network": (("network_left", "diagram"), ("network_left", "branches"), ("network_right", "branch"),
                ("network_right", "settings")),
    "transients": (TIMELINE, ("transients_split", "nav"), ("transients_split", "charts")),
}


# What the banner's message is about (``Banner.settle``): the text does not parse, an edit was refused, the file
# could not be written, the case cannot run now, its run failed, a run to recover, errors *Verificar erros* found
TEXT, EDIT, FILE, START, RUN, RECOVER, CHECK = "text", "edit", "file", "start", "run", "recover", "check"
MAX_SHOWN = 5  # problems named in the banner; Problemas has them all


def reveal_in_folder(path: Path) -> None:
    """Open the folder that holds ``path`` in the system file manager."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


class ViewBar(QWidget):
    """Tramo · Permanente · Dutos · Seções… (``VIEWS``); at the end of the row, ▥ and ⋯."""

    def __init__(self, tab):
        super().__init__(tab, objectName="viewBar")
        self.tab = tab
        bl = QHBoxLayout(self)
        bl.setContentsMargins(12, 6, 12, 6)
        bl.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        for i, name in enumerate(VIEWS):
            b = QToolButton(objectName="segment", checkable=True)
            self.group.addButton(b, i)
            self.buttons[name] = b
            bl.addWidget(b)
        # views that do not fit in the row fold into this menu (the window still fits 1280 px)
        self.overflow_btn = icon_button("menu", tr("doc.moreViews"))
        self.overflow_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.overflow_menu = QMenu(self.overflow_btn)
        self.overflow_menu.aboutToShow.connect(self.fill_overflow)
        self.overflow_btn.setMenu(self.overflow_menu)
        self.overflow_btn.hide()
        bl.addWidget(self.overflow_btn)
        self.folded: list[str] = []
        bl.addStretch(1)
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

    def event(self, e: QEvent) -> bool:
        """The row fitted again with another width, or wider or narrower names (language, font size)."""
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self.refit()
        return super().event(e)

    def fit(self, width: int) -> None:
        """Show the views from the first while the bar stays within ``width``; the rest go to the menu.
        The current view is always shown."""
        current = self.tab.current_view() if hasattr(self.tab, "views") else None
        widths = {n: b.sizeHint().width() for n, b in self.buttons.items()}
        fixed = sum(w.sizeHint().width() for w in (self.panels_btn, self.more_btn)) + 40
        room = width - fixed - self.overflow_btn.sizeHint().width()
        folded: list[str] = []
        used = widths.get(current, 0) if current else 0
        shown = self.tab.kind.views
        for name in shown:
            if name == current:
                continue
            if used + widths[name] <= room:
                used += widths[name]
            else:
                folded.append(name)
        if sum(widths[n] for n in shown) + fixed <= width:
            folded = []
        self.folded = folded
        for name, b in self.buttons.items():
            b.setVisible(name in shown and name not in folded)
        self.overflow_btn.setVisible(bool(folded))

    def refit(self) -> None:
        """The views that fit the row now; after a view change, the current one among them."""
        self.fit(self.width())

    def fill_overflow(self) -> None:
        self.overflow_menu.clear()
        for name in self.folded:
            self.overflow_menu.addAction(tr(VIEW_KEYS[name]), lambda n=name: self.tab.show_view(n))

    def minimumSizeHint(self):  # noqa: N802 - Qt API
        hint = super().minimumSizeHint()
        first = self.buttons[self.tab.kind.views[0]].sizeHint().width()
        small = first + sum(w.sizeHint().width() for w in (self.overflow_btn, self.panels_btn, self.more_btn)) + 40
        hint.setWidth(min(hint.width(), small))
        return hint

    def panes(self, view: str | None = None) -> list[tuple[PaneSplitter, str]]:
        """The (splitter, pane key) pairs ▥ offers in ``view`` (the current one by default)."""
        panes = VIEW_PANES.get(view or self.tab.current_view(), ())
        return [(getattr(self.tab, sp), key) for sp, key in panes if (sp, key) != TIMELINE or not self.tab.kind.is_network]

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

    def set_ends(self) -> None:
        """The first and the last of the views the document has: they round the corners of the row."""
        names = self.tab.kind.views
        for name, b in self.buttons.items():
            b.setProperty("position", {names[0]: "first", names[-1]: "last"}.get(name, "middle"))
            b.style().unpolish(b)
            b.style().polish(b)

    def set_texts(self) -> None:
        for name, b in self.buttons.items():
            b.setText(tr(VIEW_KEYS[name]))
        self.panels_btn.retranslate()
        self.overflow_btn.setToolTip(tr("doc.moreViews"))
        self.overflow_btn.setAccessibleName(tr("doc.moreViews"))
        self.more_btn.setToolTip(tr("doc.more"))
        self.more_btn.setAccessibleName(tr("doc.more"))


class DocumentKind(QObject):
    """What the document is, a branch model or a network of them, and the views it has for that."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self.is_network = False

    @property
    def views(self) -> tuple[str, ...]:
        return NETWORK_VIEWS if self.is_network else MODEL_VIEWS

    def look(self) -> None:
        """The document changed: when it became the other kind, that kind's views, from the first one. While the
        text does not parse, they stay as they are."""
        tab, doc = self.tab, self.tab.docs.doc
        if doc is None or not doc.visual_ok or is_network(tab.docs.value) == self.is_network:
            return
        self.is_network = not self.is_network
        self._show_timeline(not self.is_network)
        tab.view_bar.set_ends()
        if tab.current_view() != "text":
            tab.show_view(self.views[0])
        tab.view_bar.refit()

    def _show_timeline(self, on: bool) -> None:
        """The pane of the timeline, which a network does not have: its branches do."""
        if on:
            self.tab.top.attach("timeline")
        else:
            pane = self.tab.top.detach("timeline")
            pane.setParent(self.tab)  # out of sight, and deleted with the tab
            pane.hide()

    def open_branch(self, path: Path) -> None:
        """A branch of the network, in a tab of its own."""
        win = self.tab.window()
        if hasattr(win, "open_path"):
            win.open_path(path)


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
    """The tab's banner and its questions: parse problems, a refused edit, a failed run, a run to recover, a
    file changed on disk.

    A message goes once what it tells is put right: the text parses again, an edit is accepted, the file is
    saved, the case can run or runs again. A failed run's also goes when the model is changed and saved, or
    when *Verificar erros* finds nothing wrong; what that finds is told until each error is corrected."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab, self.docs, self.banner = tab, tab.docs, tab.banner
        self.docs.confirm = self.confirm
        self.docs.changed.connect(self.changed)
        self.docs.checked.connect(self.check_shown)
        self.docs.error.connect(self.error)
        self.docs.fileError.connect(self.file_error)
        self.docs.notice.connect(self.notice)
        self.docs.externalChange.connect(self.external_change)
        tab.runs.jobsChanged.connect(self.check_unreconciled)
        tab.runs.runFailed.connect(self.run_failed)
        tab.runs.jobsChanged.connect(self.run_moved_on)
        tab.runs.statusChanged.connect(self.run_moved_on)
        self._ran: str | None = None  # the text of the model whose run failed
        self._asking = False  # the question about a file changed on disk is open

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self.tab, title, text) == QMessageBox.StandardButton.Yes

    def error(self, message: str) -> None:
        self.banner.show_message("error", message, about=EDIT)

    def file_error(self, message: str) -> None:
        self.banner.show_message("error", message, about=FILE)

    def cannot_run(self, why: str) -> None:
        self.banner.show_message("error", why, about=START)

    def run_failed(self, message: str) -> None:
        job = self.tab.runs.current_job()
        actions = []
        win = self.tab.window()
        if job is not None and hasattr(win, "simulation"):
            from .shell.run_menu import show_run

            see = QPushButton(tr("run.showLog"))  # the run and its simulacao.log, a click away
            see.clicked.connect(lambda _c=False, job_id=job.id: show_run(win, job_id))
            actions.append(see)
        self.banner.show_message("error", message, actions + [self._check_button()], RUN)
        doc = self.docs.doc
        self._ran = doc.text if doc is not None and not doc.dirty else None  # None: changed while it ran

    def run_moved_on(self) -> None:
        """A failed run's message goes once the case runs again or completes (it is no longer the state); why it
        could not run, once it can."""
        job = self.tab.runs.current_job()
        if job is not None and job.state != "failed":
            self.banner.settle(RUN)
        if self.banner.tells(START) and self.tab.runs.can_run()[0]:
            self.banner.settle(START)

    def changed(self) -> None:
        self.tab.titleChanged.emit()
        doc = self.docs.doc
        if doc is None:
            return
        if not doc.visual_ok and doc.parsed.issues:
            self.show_parse_issues()
            return
        self.banner.settle(TEXT)
        self.banner.settle(EDIT)
        if not doc.dirty:
            self.banner.settle(FILE)
            if self.banner.tells(RUN) and doc.text != self._ran:  # corrected and saved since that run
                self.banner.settle(RUN)
        self.check_shown()

    def check_shown(self) -> None:
        """The errors *Verificar erros* found are checked again: the message says the ones left."""
        if self.banner.tells(CHECK) and ready(self.docs):  # a large model: once checked
            self.show_errors(self.errors())

    # ---- Verificar erros

    def errors(self) -> list[Issue]:
        """What the interface finds wrong with the model, warnings apart."""
        return [i for i in problems(self.docs) if i.severity == "error"]

    def check(self) -> None:
        """Every check of the model again. What it finds takes the place of the message shown; when there is
        nothing, that message goes and a notice says so."""
        self.docs.flush()
        doc = self.docs.doc
        if doc is None or (self.banner.tells(EDIT) and self.banner.just_told):  # the cell being edited is refused
            return
        if not doc.visual_ok:
            self.show_parse_issues()
            return
        failed = self.banner.tells(RUN)
        errors = self.errors()
        if errors:
            self.show_errors(errors)
            return
        for about in (EDIT, RUN, CHECK):
            self.banner.settle(about)
        warnings = len(problems(self.docs))
        text = tr("check.none", name=self.tab.title())
        if warnings:
            text += " " + tr("check.warnings", count=warnings)
        self.docs.notice.emit(text + (" " + tr("check.runAgain") if failed else ""))

    def show_errors(self, errors: list[Issue]) -> None:
        """The errors a check found, until none is left."""
        if not errors:
            self.banner.settle(CHECK)
            return
        lines = [tr("check.found", count=len(errors), name=self.tab.title())]
        for i in errors[:MAX_SHOWN]:
            path = jp.display(i.pointer)
            lines.append("• " + (i.message if path in i.message else f"{path}: {i.message}"))
        if len(errors) > MAX_SHOWN:
            lines.append(tr("check.more", count=len(errors) - MAX_SHOWN))
        text = "\n".join(lines)
        if self.banner.tells(CHECK):
            self.banner.settle(CHECK, text)
            return
        see = QPushButton(tr("check.see"), clicked=self._show_problems)
        self.banner.show_message("error", text, [see, self._check_button()], CHECK)

    def _check_button(self) -> QPushButton:
        return QPushButton(tr("menu.check"), clicked=self._check_again)

    def _check_again(self) -> None:
        win = self.tab.window()
        if hasattr(win, "check_tab"):
            win.check_tab(self.tab)
        else:
            self.check()

    def _show_problems(self) -> None:
        win = self.tab.window()
        if hasattr(win, "show_problems"):
            win.show_problems()

    # ---- the file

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
        for issue in doc.parsed.issues[:MAX_SHOWN]:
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
        self.banner.show_message("error", tr("table.invalidDoc") + "\n" + "\n".join(lines), [text_btn, more], TEXT)

    def check_unreconciled(self) -> None:
        runs = self.tab.runs
        job = runs.current_job()
        if job is None or not job.unreconciled:
            self.banner.settle(RECOVER)  # recovered, here or in Simulação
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
        self.banner.show_message("warning", tr("run.recover.text", input=job.input, output=job.output), [btn], RECOVER)

    def external_change(self) -> None:
        """Ask what to do with a file changed elsewhere, one question at a time: a change made while it is open
        is asked about once it closes."""
        if self._asking:
            return
        self._asking = True
        try:
            while self.docs.doc is not None and self.docs.doc.disk_changed():
                seen = file_stamp(self.docs.doc.path)
                self._ask_reload()
                if self.docs.doc is None or file_stamp(self.docs.doc.path) == seen:
                    return
        finally:
            self._asking = False

    def _ask_reload(self) -> None:
        box = QMessageBox(self.tab)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("dialog.external.title"))
        box.setText(tr("dialog.external.text", name=self.tab.title()))
        reload_btn = box.addButton(tr("dialog.external.reload"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("dialog.external.keep"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is reload_btn:
            self.docs.reload()
