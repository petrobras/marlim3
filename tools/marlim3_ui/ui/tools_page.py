"""Ferramentas: converters (Marlim2, FLOWedit, TPL/PPL single and multiple); Gerador de casos has its own page.

The page opens on a landing with one card per tool; the list on the left
switches between them. A converter reads top to bottom: input → options →
output → run, and its run button is enabled only when the paths are valid.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal, SignalInstance
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QSizePolicy,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea, QStackedWidget, QToolButton,
    QTreeView, QVBoxLayout, QWidget,
)

from .live import Retranslatable, say
from ..core import converters
from ..core import results as results_mod
from ..core.i18n import tr
from ..core.jsondoc import parse
from ..core.schema import for_language
from . import icons, tasks
from .components.icon_label import IconView
from .run_controller import export_tplppl
from .widgets import alive, plain
from ..app.services import INPUT, TOOL, services


def _file_row(edit: QLineEdit, pick) -> QHBoxLayout:
    row = QHBoxLayout()
    btn = say(QPushButton(), setText="common.browse")
    btn.clicked.connect(pick)
    row.addWidget(edit, 1)
    row.addWidget(btn)
    return row


def _label(key: str) -> QLabel:
    """A form's label (a text given to ``addRow`` would keep its first language)."""
    return say(QLabel(), setText=key)


class ConverterBox(Retranslatable, QGroupBox):
    """Common flow for MR2/FLOWedit: run in the configured Python, validate, publish, open."""

    tool = "conversion"

    def __init__(self, title: str, page: ToolsPage):  # ``title``: its key
        super().__init__()
        say(self, setTitle=title)
        self.page = page
        self.svc = services()
        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        self.input_form, self.options_form, self.output_form = QFormLayout(), QFormLayout(), QFormLayout()
        for key, form in (("input", self.input_form), ("options", self.options_form),
                          ("output", self.output_form)):
            lay.addWidget(say(QLabel(objectName="sectionTitle"), setText="gen.section." + key))
            lay.addLayout(form)
        self.form = self.input_form  # subclasses add their inputs, then their options
        self.source = QLineEdit()
        self.dest = QLineEdit()
        self.input_form.addRow(_label("conv.source"), _file_row(self.source, self._pick_source))
        self.output_form.addRow(_label("conv.dest"), _file_row(self.dest, self._pick_dest))
        self.problem = plain(QLabel(objectName="fieldError"))  # what keeps the run button disabled
        self.problem.setWordWrap(True)
        self.output_form.addRow("", self.problem)
        self.buttons = QHBoxLayout()
        self.run_btn = say(QPushButton(icons.icon("run"), ""), setText="conv.run")
        self.run_btn.setProperty("role", "primary")
        self.run_btn.clicked.connect(self.run)
        self.cancel_btn = say(QPushButton(), setText="common.cancel")
        self.cancel_btn.clicked.connect(lambda: self.svc.cancel_tool(self.tool))
        self.cancel_btn.hide()
        self.status = plain(QLabel(objectName="muted"))
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.bar = QProgressBar(textVisible=False, maximumWidth=160, minimum=0, maximum=0)  # busy, no steps
        self.bar.hide()
        self.buttons.addWidget(self.run_btn)
        self.buttons.addWidget(self.bar)
        self.buttons.addWidget(self.cancel_btn)
        self.buttons.addWidget(self.status, 1)
        lay.addSpacing(4)
        lay.addLayout(self.buttons)
        for edit in (self.source, self.dest):
            edit.textChanged.connect(self._tool_state)
        self.svc.toolStateChanged.connect(self._tool_state)

    def finish_form(self, *changed: SignalInstance) -> None:
        """The form is whole; ``changed`` are the signals of the fields a subclass added."""
        for signal in (self.source.textChanged, self.dest.textChanged, *changed):
            signal.connect(lambda _v: self.svc.settled.emit(INPUT, ""))  # what was missing may be this
        if not self.options_form.rowCount():
            self.options_form.addRow(say(QLabel(objectName="muted"), setText="conv.noOptions"))
        self._tool_state()

    def retranslate(self) -> None:
        self._tool_state()  # its complaint; the last conversion's own message stays as it was told

    def problem_text(self) -> str:
        """Why the conversion cannot run yet, or ""."""
        src, dest = self.source.text().strip(), self.dest.text().strip()
        if src and not Path(src).is_file():
            return tr("conv.err.source", path=src)
        if not src or not dest:
            return tr("conv.err.paths")
        return ""

    source_filter = ""

    def _pick_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("conv.source"), self.source.text() or str(Path.home()),
                                              self.source_filter)
        if path:
            self.source.setText(path)
            if not self.dest.text():
                self.dest.setText(str(Path(path).with_suffix(".mr3")))

    def _pick_dest(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("conv.dest"), self.dest.text() or str(Path.home()),
                                              "Marlim3 (*.mr3)")
        if path:
            self.dest.setText(path if path.lower().endswith(".mr3") else path + ".mr3")

    def _tool_state(self, *_a) -> None:
        busy = self.svc.tool_busy(self.tool)
        problem = self.problem_text()
        self.run_btn.setEnabled(not busy and not problem)
        typed = bool(self.source.text().strip() or self.dest.text().strip())
        self.problem.setText(problem if typed else "")  # no complaint before anything is typed
        self.problem.setVisible(bool(problem) and typed)
        self.source.setProperty("invalid", bool(problem) and bool(self.source.text().strip())
                                and not Path(self.source.text().strip()).is_file())
        self.source.style().polish(self.source)
        self.cancel_btn.setVisible(busy)
        self.bar.setVisible(busy)

    def request(self) -> dict | None:  # overridden
        return None

    def run(self) -> None:
        req = self.request()
        if req is None:
            return
        source, dest = Path(self.source.text().strip()), Path(self.dest.text().strip())
        try:
            cancel = self.svc.begin_tool(self.tool)
        except RuntimeError as e:
            self.svc.problem.emit(TOOL, str(e))
            return
        python = self.svc.settings.python
        self.status.setText(tr("conv.running"))
        self.svc.progress.emit(self.tool, tr("conv.running"))

        def done(result: converters.ConversionResult) -> None:
            self.svc.end_tool(self.tool)
            if alive(self):  # its window may have closed meanwhile
                self._publish(result, source, dest)

        def failed(e: BaseException) -> None:
            self.svc.end_tool(self.tool)
            if not alive(self):
                return
            if isinstance(e, converters.ConversionCancelled):
                self.status.setText(tr("conv.cancelled"))
                self.svc.notice.emit(tr("conv.cancelled"))
            else:
                self.status.setText(tr("conv.failed", error=str(e).splitlines()[0] if str(e) else e))
                self.svc.problem.emit(TOOL, tr("conv.failed", error=e))

        tasks.run(lambda: converters.run(req, python, cancel), done, failed)

    def _publish(self, result: converters.ConversionResult, source: Path, dest: Path) -> None:
        notes = converters.rebase(result.document, source.parent, dest)
        try:
            text = converters.document_text(result.document)
        except converters.ConversionError as e:
            self.svc.problem.emit(TOOL, str(e))
            return
        schema = for_language("pt")
        warnings = list(result.warnings) + notes
        if schema is not None:
            warnings += [f"{i.pointer or '/'}: {i.message}" for i in schema.validate(parse(text).root.to_python())][:50]
        overwrite = False
        if dest.exists():
            answer = QMessageBox.warning(self, self.title(), tr("conv.overwrite", path=dest),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                         QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                self.status.setText(tr("conv.notPublished"))
                return
            overwrite = True
        try:
            converters.publish(text, dest, source, overwrite)
        except (OSError, converters.ConversionError) as e:
            self.svc.problem.emit(TOOL, tr("conv.failed", error=e))
            return
        msg = tr("conv.done", path=dest)
        if warnings:
            msg += " " + tr("conv.warnings", count=len(warnings))
        self.status.setText(msg + ("\n" + "\n".join(warnings[:8]) if warnings else ""))
        self.svc.notice.emit(msg)
        self.page.window_.open_path(dest)


class Mr2Box(ConverterBox):
    source_filter = "Marlim2 (*.mr2)"

    def __init__(self, page):
        super().__init__("conv.mr2.title", page)
        self.pvt = QLineEdit()
        self.allow = say(QCheckBox(), setText="conv.mr2.allowRun", setToolTip="conv.mr2.allowRun.tip")
        self.input_form.addRow(_label("conv.pvt"), _file_row(self.pvt, self._pick_pvt))
        self.options_form.addRow("", self.allow)
        self.finish_form(self.pvt.textChanged, self.allow.toggled)

    def _pick_pvt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("conv.pvt"), self.pvt.text() or self.source.text(),
                                              "PVT (*.tab *.ctm);;*")
        if path:
            self.pvt.setText(path)

    def request(self) -> dict | None:
        src = self.source.text().strip()
        if not src or not Path(src).is_file() or not self.dest.text().strip():
            self.svc.problem.emit(INPUT, tr("conv.err.paths"))
            return None
        exe = self.svc.settings.mr2Executable.strip()
        if self.allow.isChecked() and not exe:
            self.svc.problem.emit(INPUT, tr("conv.mr2.noExe"))
            return None
        return {"kind": "mr2", "source": src, "pvt": self.pvt.text().strip() or None,
                "allowMr2Run": self.allow.isChecked(), "mr2Executable": exe if self.allow.isChecked() else None}


FLUIDS = ("blackoil", "tab", "compositional")


class FloweditBox(ConverterBox):
    source_filter = "FLOWedit (*.xlsx *.xlsm *.xls)"

    def retranslate(self) -> None:
        for i, key in enumerate(FLUIDS):
            self.model.setItemText(i, tr("conv.fluid." + key))
        super().retranslate()

    def __init__(self, page):
        super().__init__("conv.flowedit.title", page)
        self.model = QComboBox()
        for key in FLUIDS:
            self.model.addItem(tr("conv.fluid." + key), key)
        self.pvt = QLineEdit()
        self.keep_xy = say(QCheckBox(checked=True), setText="conv.flowedit.keepXY")
        self.template = say(QCheckBox(), setText="conv.flowedit.template", setToolTip="conv.flowedit.template.tip")
        self.input_form.addRow(_label("conv.pvt"), _file_row(self.pvt, self._pick_pvt))
        self.options_form.addRow(_label("conv.fluid"), self.model)
        self.options_form.addRow("", self.keep_xy)
        self.options_form.addRow("", self.template)
        self.finish_form(self.pvt.textChanged, self.model.currentIndexChanged, self.template.toggled)

    def _pick_pvt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("conv.pvt"), self.pvt.text() or self.source.text(),
                                              "PVT/CTM (*.tab *.ctm);;*")
        if path:
            self.pvt.setText(path)

    def request(self) -> dict | None:
        src = self.source.text().strip()
        if not src or not Path(src).is_file() or not self.dest.text().strip():
            self.svc.problem.emit(INPUT, tr("conv.err.paths"))
            return None
        model = self.model.currentData()
        pvt = self.pvt.text().strip()
        if model in ("tab", "compositional") and not pvt:
            self.svc.problem.emit(INPUT, tr("conv.flowedit.needsPvt"))
            return None
        template = None
        if self.template.isChecked():
            docs = self.page.docs
            if not docs.has_document or not docs.doc.visual_ok or not isinstance(docs.value, dict):
                self.svc.problem.emit(INPUT, tr("conv.flowedit.noTemplate"))
                return None
            docs.flush()
            template = docs.doc.value  # a fresh copy: the conversion may change it
        return {"kind": "flowedit", "source": src, "fluidModel": model, "pvt": pvt or None,
                "keepXY": self.keep_xy.isChecked(), "template": template}


class TplPplBox(Retranslatable, QGroupBox):
    def __init__(self, page: ToolsPage):
        super().__init__()
        say(self, setTitle="tplppl.title")
        self.page = page
        self.svc = services()
        lay = QVBoxLayout(self)
        single = QFormLayout()
        self.folder = QLineEdit()
        self.folder.textChanged.connect(lambda _text: self.svc.settled.emit(INPUT, ""))
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        self.pick_btn = say(QPushButton(), setText="results.pick")
        self.pick_btn.clicked.connect(self._pick)
        self.convert_btn = say(QPushButton(icons.icon("run"), ""), setText="tplppl.convert")
        self.convert_btn.setProperty("role", "primary")
        self.convert_btn.clicked.connect(self._convert)
        row.addWidget(self.pick_btn)
        row.addWidget(self.convert_btn)
        single.addRow(_label("tplppl.folder"), row)
        lay.addLayout(single)
        lay.addWidget(say(QLabel(objectName="panelTitle"), setText="tplppl.multi"))
        mrow = QHBoxLayout()
        self.add_btn = say(QPushButton(), setText="tplppl.addFolders")
        self.add_btn.clicked.connect(self._add_folders)
        self.batch_btn = say(QPushButton(icons.icon("run"), ""), setText="tplppl.convertAll")
        self.batch_btn.clicked.connect(self._convert_all)
        self.cancel_btn = say(QPushButton(), setText="bar.tplpplCancel")
        self.cancel_btn.clicked.connect(self.svc.cancel_tplppl)
        mrow.addWidget(self.add_btn)
        mrow.addStretch(1)
        mrow.addWidget(self.batch_btn)
        mrow.addWidget(self.cancel_btn)
        lay.addLayout(mrow)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(120)
        lay.addWidget(self.list)
        self.summary = plain(QLabel(objectName="muted"))
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.summary)
        self.folders: list[str] = []
        self.svc.toolStateChanged.connect(self._state)
        page.docs.pathChanged.connect(self.prefill)
        self.prefill()
        self._state()

    def retranslate(self) -> None:
        self._render()

    def prefill(self) -> None:
        """Last result of the model, else the output setting, else the sibling folder."""
        doc = self.page.docs.doc
        if doc is None or doc.path is None:
            return
        engine = self.svc.settings.default_engine()
        job = self.svc.jobs.latest_for(doc.path, engine.id if engine else None)
        folder = Path(job.output) if job else results_mod.output_base(doc.path, self.svc.settings.outputDirectory)
        self.folder.setText(str(folder))

    def _pick(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("results.pick"), self.folder.text() or str(Path.home()))
        if folder:
            self.folder.setText(folder)

    def _convert(self) -> None:
        text = self.folder.text().strip()
        if not text or not Path(text).is_dir():
            self.svc.problem.emit(INPUT, tr("results.missingFolder", path=text))
            return
        export_tplppl(self.page.window_, [Path(text)])  # uses the displayed path directly

    def _add_folders(self) -> None:
        dlg = QFileDialog(self, tr("tplppl.addFolders"), self.folder.text() or str(Path.home()))
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        # one type per call: PySide6 6.11 no longer takes a tuple of types (TypeError on Windows)
        for kind in (QListView, QTreeView):
            for view in dlg.findChildren(kind):
                view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        if dlg.exec():
            keys = {f.casefold() for f in self.folders}
            for f in dlg.selectedFiles():
                if f.casefold() not in keys:
                    self.folders.append(f)
                    keys.add(f.casefold())
            self._render()

    def _render(self) -> None:
        self.list.clear()
        busy = self.svc.tplppl_busy
        for f in self.folders:
            item = QListWidgetItem()
            self.list.addItem(item)
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(8, 4, 8, 4)
            label = plain(QLabel(f))
            label.setWordWrap(True)
            rm = QToolButton()
            rm.setIcon(icons.icon("remove", "muted", active="text"))
            rm.setAccessibleName(tr("batch.remove"))
            rm.setEnabled(not busy)
            rm.setToolTip(tr("batch.remove"))
            rm.clicked.connect(lambda _c=False, p=f: self._remove(p))
            h.addWidget(label, 1)
            h.addWidget(rm)
            item.setSizeHint(row.sizeHint())
            self.list.setItemWidget(item, row)

    def _remove(self, folder: str) -> None:
        self.folders = [f for f in self.folders if f != folder]
        self._render()

    def _convert_all(self) -> None:
        if not self.folders:
            return
        self.summary.setText("")

        def done(rows) -> None:
            self.summary.setText("\n".join(f"{f}: {tr('tplppl.batch.' + o)} {d}".rstrip() for f, o, d in rows))

        export_tplppl(self.page.window_, [Path(f) for f in self.folders], on_done=done)

    def _state(self) -> None:
        busy = self.svc.tplppl_busy
        for w in (self.convert_btn, self.batch_btn, self.add_btn, self.pick_btn):
            w.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self._render()


LANDING = "home"  # the page with one card per tool
TOOLS = (("mr2", "conv.mr2.title"), ("flowedit", "conv.flowedit.title"), ("tplppl", "tplppl.title"))


TOOL_ICONS = {"mr2": "file", "flowedit": "table", "tplppl": "tplppl"}


class ToolCard(QToolButton):
    """A landing card: icon, the tool's name and what it does (labels laid out inside the button)."""

    def __init__(self, name: str):
        super().__init__(objectName="toolCard")
        self.name = name
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        self.icon_view = IconView(icons.icon(TOOL_ICONS[name], "accent"), 24)
        self.title = QLabel(objectName="cardTitle")
        self.hint = QLabel(objectName="muted", wordWrap=True)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.title)
        text.addWidget(self.hint)
        text.addStretch(1)
        lay.addWidget(self.icon_view, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(text, 1)
        for w in (self.icon_view, self.title, self.hint):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.layout().minimumSize()

    def set_texts(self, key: str) -> None:
        title, hint = tr(key), tr("tools.desc." + self.name)
        self.title.setText(title)
        self.hint.setText(hint)
        self.setAccessibleName(title)
        self.setAccessibleDescription(hint)


class ToolsPage(Retranslatable, QWidget):
    """Master-detail: the tool list on the left; on the right a landing with one card per tool, or the tool."""

    tabChanged = Signal()

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.window_ = window
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(12)
        side = QVBoxLayout()
        self.home_btn = QPushButton(icons.icon("home"), "", objectName="linkButton", clicked=self.show_landing)
        self.nav = QListWidget(objectName="toolsNav")
        self.nav.setFixedWidth(230)
        side.addWidget(self.home_btn, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(self.nav, 1)
        self.stack = QStackedWidget()
        self.landing = QWidget()
        ll = QVBoxLayout(self.landing)
        ll.setContentsMargins(0, 0, 0, 0)
        self.landing_title = QLabel(objectName="emptyTitle")
        ll.addWidget(self.landing_title)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {name: ToolCard(name) for name, _k in TOOLS}
        for i, card in enumerate(self.cards.values()):
            card.clicked.connect(lambda _c=False, n=card.name: self.show_tool(n))
            grid.addWidget(card, i // 2, i % 2)
        ll.addLayout(grid)
        ll.addStretch(1)
        self.stack.addWidget(self.landing)
        self.mr2 = Mr2Box(self)
        self.flowedit = FloweditBox(self)
        self.tplppl = TplPplBox(self)
        self.notes: list[QLabel] = []
        for name, _key in TOOLS:
            widget = getattr(self, name)
            self.stack.addWidget(self._detail(widget, python_note=name in ("mr2", "flowedit")))
            self.nav.addItem(QListWidgetItem())
        self.nav.currentRowChanged.connect(lambda row: self.stack.setCurrentIndex(row + 1))
        self.stack.currentChanged.connect(lambda _i: self.tabChanged.emit())
        lay.addLayout(side)
        lay.addWidget(self.stack, 1)
        self.retranslate_nav()
        self.show_landing()

    def _detail(self, box: QWidget, python_note: bool) -> QScrollArea:
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        if python_note:
            note = QLabel(tr("conv.pythonNote"), objectName="muted")
            note.setWordWrap(True)
            self.notes.append(note)
            pl.addWidget(note)
        pl.addWidget(box)
        pl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def show_landing(self) -> None:
        self.nav.setCurrentRow(-1)
        self.stack.setCurrentIndex(0)
        self.home_btn.setEnabled(False)

    def show_tool(self, name: str) -> None:
        self.nav.setCurrentRow([n for n, _k in TOOLS].index(name))
        self.home_btn.setEnabled(True)

    def current_tool(self) -> str:
        """The tool shown, or "" on the landing."""
        row = self.nav.currentRow()
        return TOOLS[row][0] if row >= 0 else ""

    def current_tab(self) -> str:
        return self.current_tool() or LANDING

    def show_tab(self, name: str) -> None:
        self.show_landing() if name == LANDING else self.show_tool(name)

    def tab_title(self, name: str) -> str:
        return "" if name == LANDING else tr(dict(TOOLS)[name])

    def retranslate_nav(self) -> None:
        for i, (name, key) in enumerate(TOOLS):
            self.nav.item(i).setText(tr(key))
            self.cards[name].set_texts(key)
        for note in self.notes:
            note.setText(tr("conv.pythonNote"))
        self.home_btn.setText(tr("tools.all"))
        self.landing_title.setText(tr("app.tab.tools"))

    def retranslate(self) -> None:
        self.retranslate_nav()
