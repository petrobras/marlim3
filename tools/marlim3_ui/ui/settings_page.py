"""Preferências: the settings form in sections of cards, with a shared, persisted draft.

The rules (default engine, ids, the executable check) are in ``app/viewmodels/preferences.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSpinBox,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from .live import Retranslatable, say
from ..app import preferences as pref
from ..core import engines_local
from ..core import jobs as jobs_mod
from ..core import settings as settings_mod
from ..core.i18n import tr
from ..core.settings import Engine, Settings
from ..resources import engine_tree_dir
from . import association, icons, tasks, theme
from .chart_prefs import ChartsCard
from .components.icon_label import IconLabel
from ..app.services import FILE, SETTINGS, services
from ..app.viewmodels import preferences as prefs_vm
from ..app.viewmodels.preferences import SECTION_ICONS, SECTIONS
from .saved_data_card import SavedDataCard
from .unit_prefs import UnitsCard
from .widgets import FlowLayout, icon_button


def bundled_engine() -> Path | None:
    """Engine shipped with the interface: ``<UI folder>/engine`` first, then the tools tree."""
    local = engines_local.find_local_engine()
    if local is not None:
        return local
    name = "Marlim3.exe" if sys.platform.startswith("win") else "Marlim3"
    dirs = [engine_tree_dir()]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.insert(0, Path(meipass) / "marlim3")
    for d in dirs:
        p = d / name
        if p.is_file():
            return p
    return None


def card(parent_layout: QVBoxLayout, objectName: str = "settingsCard") -> tuple[QFrame, QVBoxLayout, QLabel]:
    """A card (title and content) appended to ``parent_layout``."""
    frame = QFrame(objectName=objectName)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(8)
    title = QLabel(objectName="cardTitle")
    lay.addWidget(title)
    parent_layout.addWidget(frame)
    return frame, lay, title


def with_browse(edit: QLineEdit, parent: QWidget) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(edit, 1)
    b = say(QPushButton(), setText="common.browse")

    def browse() -> None:
        path, _ = QFileDialog.getOpenFileName(parent, "", edit.text() or str(Path.home()))
        if path:
            edit.setText(path)

    b.clicked.connect(browse)
    h.addWidget(b)
    return w


class EngineRow(Retranslatable, QFrame):
    """One engine as a card: name and executable, then WSL, enabled, default, Testar motor and remove.

    The executable is checked as it is typed (``engine_hint``); Testar motor runs it.
    """

    def __init__(self, page: SettingsPage, engine: Engine):
        super().__init__(objectName="engineCard")
        self.page = page
        self.engine = engine
        self.name = say(QLineEdit(engine.name), setPlaceholderText="settings.engine.name")
        self.exe = say(QLineEdit(engine.executable), setPlaceholderText="settings.engine.exe")
        self.browse = say(QPushButton(clicked=self._browse), setText="common.browse")
        self.wsl = QCheckBox("WSL", checked=engine.kind == "wsl")
        self.dist = say(QLineEdit(engine.distribution or "", maximumWidth=140),
                        setPlaceholderText="settings.engine.dist")
        self.enabled = say(QCheckBox(checked=engine.enabled), setText="settings.engine.enabled")
        self.default = say(QRadioButton(checked=engine.default), setText="settings.engine.default")
        page.default_group.addButton(self.default)
        self.verify = say(QPushButton(icons.icon("check"), "", clicked=self._verify), setText="settings.engine.test")
        self.remove = say(icon_button("remove"), setToolTip="settings.engine.remove")
        self.remove.clicked.connect(lambda: page.remove_engine(self))
        self.result = IconLabel(objectName="muted", wrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(self.name, 2)
        top.addWidget(self.exe, 5)
        top.addWidget(self.browse)
        top.addWidget(self.remove)
        bottom = QHBoxLayout()
        for w in (self.wsl, self.dist, self.enabled, self.default):
            bottom.addWidget(w)
        bottom.addStretch(1)
        bottom.addWidget(self.verify)
        lay.addLayout(top)
        lay.addLayout(bottom)
        lay.addWidget(self.result)
        self.dist.setVisible(self.wsl.isChecked())
        for w in (self.name, self.exe, self.dist):
            w.textChanged.connect(page.changed)
        for w in (self.wsl, self.enabled, self.default):
            w.toggled.connect(page.changed)
        self.wsl.toggled.connect(self.dist.setVisible)
        # The name follows the executable's version until the user types another one.
        current = engines_local.suggest_engine_name(engine.executable, engine.kind == "wsl")
        self._suggested = engine.name if engine.name and engine.name == current else None
        for signal in (self.exe.textChanged, self.wsl.toggled):
            signal.connect(self.suggest_name)
            signal.connect(self.check)
        self.retranslate()

    def retranslate(self) -> None:
        self.remove.setAccessibleName(f"{tr('settings.engine.remove')} {self.engine.name}")
        self.check()  # its warning; what a test of the engine said goes: it is of the other language

    def suggest_name(self, *_a) -> None:
        name = self.name.text().strip()
        if name and name != self._suggested:
            return  # typed by the user: kept
        new = engines_local.suggest_engine_name(self.exe.text(), self.wsl.isChecked())
        if not new:
            return
        new = engines_local.unique_name(new, [r.name.text() for r in self.page.rows if r is not self])
        self._suggested = new
        self.name.setText(new)

    def check(self, *_a) -> None:
        """The executable as typed: a warning at once, before anything runs."""
        hint = prefs_vm.engine_hint(self.exe.text(), self.wsl.isChecked())
        if hint:
            self.result.set_message("warning", hint)
        else:
            self.result.setText("")
        self.exe.setProperty("invalid", bool(hint))
        self.exe.style().polish(self.exe)

    def _browse(self) -> None:
        start = self.exe.text() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self.page, tr("settings.engine.exe"), start)
        if path:
            self.exe.setText(path)

    def value(self) -> Engine:
        e = self.engine
        return Engine(e.id, self.name.text().strip(), self.exe.text().strip(),
                      "wsl" if self.wsl.isChecked() else "native", self.enabled.isChecked(),
                      self.default.isChecked(), self.dist.text().strip() or None)

    def _verify(self) -> None:
        engine = self.value()
        self.result.set_message("info", tr("engine.verifying"))

        def done(check: jobs_mod.EngineCheck) -> None:
            if check.ok:
                self.result.set_message("success", tr("engine.verified", version=check.version))
            else:
                self.result.set_message("error", check.message)

        tasks.run(lambda: jobs_mod.check_engine(engine), done, lambda e: self.result.set_message("error", str(e)))

    def dispose(self) -> None:
        self.page.default_group.removeButton(self.default)
        self.setParent(None)
        self.deleteLater()


class Appearance(QObject):
    """Font size, theme and density: window preferences (not in the settings JSON), applied at once."""

    def __init__(self, window, parent: QObject):
        super().__init__(parent)
        self.window_ = window
        self.font_size = QComboBox()  # first item: the default (its size shown); then fixed sizes
        self.theme_mode, self.density = QComboBox(), QComboBox()
        self.font_size_label, self.theme_label, self.density_label = QLabel(), QLabel(), QLabel()
        self.fill()
        saved = window.prefs.get(pref.FONT_SIZE) if hasattr(window, "prefs") else 0
        i = self.font_size.findData(saved) if saved else 0
        if saved and i < 0:  # a size saved by hand outside the list
            self.font_size.addItem(f"{saved:g} pt", saved)
            i = self.font_size.count() - 1
        self.font_size.setCurrentIndex(max(0, i))
        self.font_size.currentIndexChanged.connect(
            lambda _i: self._call("set_font_size", float(self.font_size.currentData() or 0)))
        self.theme_mode.currentIndexChanged.connect(lambda _i: self._call("set_theme", self.theme_mode.currentData()))
        self.density.currentIndexChanged.connect(lambda _i: self._call("set_density", self.density.currentData()))

    def _call(self, name: str, value) -> None:
        if hasattr(self.window_, name):
            getattr(self.window_, name)(value)

    def rows(self, form: QFormLayout) -> None:
        for label, combo in ((self.font_size_label, self.font_size), (self.theme_label, self.theme_mode),
                             (self.density_label, self.density)):
            form.addRow(label, combo)

    def fill(self) -> None:
        """The choices in the current language, with the current values selected."""
        sizes = [(tr("settings.fontSize.default", size=f"{theme.default_points():g}"), 0.0)]
        sizes += [(f"{pt} pt", float(pt)) for pt in theme.FONT_SIZES]
        for combo, items, current in (
            (self.font_size, sizes, self.font_size.currentData()),
            (self.theme_mode, [(tr("menu.theme." + k), v) for v, k in ((theme.SYSTEM, "system"),
                               (theme.DARK, "dark"), (theme.LIGHT, "light"))], theme.mode()),
            (self.density, [(tr("settings.density." + k), v) for v, k in ((theme.COMFORTABLE, "comfortable"),
                            (theme.COMPACT, "compact"))], theme.metrics().density),
        ):
            combo.blockSignals(True)
            combo.clear()
            for text, value in items:
                combo.addItem(text, value)
            combo.setCurrentIndex(max(0, combo.findData(current)) if current is not None else 0)
            combo.blockSignals(False)
        self.density.setToolTip(tr("settings.density.note"))
        self.font_size_label.setText(tr("settings.fontSize"))
        self.theme_label.setText(tr("settings.theme"))
        self.density_label.setText(tr("settings.density"))


class SettingsPage(Retranslatable, QWidget):
    """The settings form: sections (side list with icons) of cards; the draft is shared by every window.

    The footer has only Cancelar (drops the draft), Aplicar and OK; JSON export/import are in its ⋯ menu.
    """

    closeRequested = Signal()

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs = docs
        self.window_ = window
        self.svc = services()
        self._loading = False
        self.rows: list[EngineRow] = []
        self.cards: dict[str, QLabel] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self.title = QLabel(tr("settings.title"), self, objectName="panelTitle")
        self.title.hide()  # the dialog title says it
        body = QHBoxLayout()
        body.setSpacing(12)
        self.sections = QListWidget(objectName="toolsNav")
        self.sections.setFixedWidth(224)
        self.sections.setIconSize(icons.icon_size(16))
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pages = QStackedWidget()
        self.sections.currentRowChanged.connect(self.pages.setCurrentIndex)
        body.addWidget(self.sections)
        body.addWidget(self.pages, 1)
        outer.addLayout(body, 1)
        self.section_layouts = {}
        for name in SECTIONS:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(4, 0, 4, 0)
            lay.setSpacing(12)
            scroll = QScrollArea(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # the cards wrap instead
            scroll.setWidget(page)
            self.pages.addWidget(scroll)
            self.sections.addItem(QListWidgetItem(icons.icon(SECTION_ICONS[name], "muted", active="text"), ""))
            self.section_layouts[name] = lay
        self._build_sections()
        self._build_engines()
        for lay in self.section_layouts.values():
            lay.addStretch(1)

        self.problems = IconLabel(wrap=True)
        self.draft_note = QLabel(objectName="muted")
        outer.addWidget(self.problems)
        outer.addWidget(self.draft_note)
        footer = QHBoxLayout()
        self.json_menu = QMenu(self)
        self.export_action = self.json_menu.addAction("", self.export)
        self.import_action = self.json_menu.addAction("", self.import_)
        self.more_btn = icon_button("more")
        self.more_btn.setMenu(self.json_menu)
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.cancel_btn = QPushButton(clicked=lambda: (self.discard(), self.closeRequested.emit()))
        self.apply_btn = QPushButton(clicked=self.apply)
        self.ok_btn = QPushButton(clicked=lambda: self.apply() and self.closeRequested.emit())
        self.ok_btn.setProperty("role", "primary")
        self.ok_btn.setDefault(True)
        footer.addWidget(self.more_btn)
        footer.addStretch(1)
        for b in (self.cancel_btn, self.apply_btn, self.ok_btn):
            footer.addWidget(b)
        outer.addLayout(footer)
        self.sections.setCurrentRow(0)

        for w in (self.output, self.python, self.mr2):
            w.textChanged.connect(self.changed)
        self.language.currentIndexChanged.connect(self.changed)
        self.parallelism.valueChanged.connect(self.changed)
        self.confirm_replace.toggled.connect(self.changed)
        self.confirm_save.toggled.connect(self.changed)
        self.svc.draftChanged.connect(self._external_draft)
        self.svc.settingsChanged.connect(self._external_draft)
        self.load(self.svc.draft())
        self.retranslate()

    def _build_sections(self) -> None:
        """Geral, Execução, Python and Marlim2: forms in cards."""
        lay = self.section_layouts
        _f, general, self.cards["general.interface"] = card(lay["general"])
        form = QFormLayout()
        self.language = QComboBox()
        self.language.addItem("Português (Brasil)", "pt-BR")
        self.language.addItem("English", "en")
        self.language_label = QLabel()
        form.addRow(self.language_label, self.language)
        self.appearance = Appearance(self.window_, self)
        self.appearance.rows(form)
        self.font_size, self.theme_mode, self.density = (self.appearance.font_size, self.appearance.theme_mode,
                                                         self.appearance.density)
        general.addLayout(form)
        self.interface_note = IconLabel(objectName="muted", wrap=True)  # language, theme, size: a few seconds
        general.addWidget(self.interface_note)
        frame, assoc, self.cards["general.files"] = card(lay["general"])
        self.assoc_btn = QPushButton(clicked=lambda: association.apply(self))
        self.assoc_note = QLabel(objectName="muted", wordWrap=True)
        assoc.addWidget(self.assoc_btn, 0, Qt.AlignmentFlag.AlignLeft)
        assoc.addWidget(self.assoc_note)
        self.assoc_warning = IconLabel(objectName="muted", wrap=True)
        assoc.addWidget(self.assoc_warning)
        frame.setVisible(sys.platform.startswith(("win", "linux")))  # Windows and Linux desktops only

        _f, ex, self.cards["execution.runs"] = card(lay["execution"])
        form = QFormLayout()
        self.output = say(QLineEdit(), setPlaceholderText="engine.outputHint")
        self.parallelism = QSpinBox(minimum=1, maximum=256)
        self.output_label, self.parallelism_label = QLabel(), QLabel()
        form.addRow(self.output_label, self.output)
        form.addRow(self.parallelism_label, self.parallelism)
        ex.addLayout(form)
        self.parallelism_note = QLabel(objectName="muted", wordWrap=True)
        self.confirm_replace = QCheckBox()
        self.confirm_replace_note = QLabel(objectName="muted", wordWrap=True)
        self.confirm_save = QCheckBox()
        self.confirm_save_note = QLabel(objectName="muted", wordWrap=True)
        for w in (self.parallelism_note, self.confirm_save, self.confirm_save_note, self.confirm_replace,
                  self.confirm_replace_note):
            ex.addWidget(w)

        for name, attr in (("python", "python"), ("mr2", "mr2")):
            _f, box, self.cards[name] = card(lay[name])
            edit = QLineEdit(placeholderText="python" if name == "python" else "")
            setattr(self, attr, edit)
            setattr(self, attr + "_label", QLabel())
            form = QFormLayout()
            form.addRow(getattr(self, attr + "_label"), with_browse(edit, self))
            box.addLayout(form)
            note = QLabel(objectName="muted", wordWrap=True)
            setattr(self, attr + "_note", note)
            box.addWidget(note)
        self.python_note.setTextFormat(Qt.TextFormat.RichText)

        _f, charts_box, self.cards["charts"] = card(lay["charts"])
        self.charts = ChartsCard(getattr(self.window_, "prefs", None))
        charts_box.addWidget(self.charts)

        _f, unit_box, self.cards["units"] = card(lay["units"])
        self.units = UnitsCard(getattr(self.window_, "prefs", None))
        unit_box.addWidget(self.units)

        _f, data, self.cards["data"] = card(lay["data"])
        self.saved_data = SavedDataCard()
        data.addWidget(self.saved_data)

    def _build_engines(self) -> None:
        lay = self.section_layouts["engines"]
        self.engines_guide = QLabel(objectName="muted", wordWrap=True)  # shown once, above the list
        lay.addWidget(self.engines_guide)
        self.engine_box = QWidget()
        self.engine_list = QVBoxLayout(self.engine_box)
        self.engine_list.setContentsMargins(0, 0, 0, 0)
        self.engine_list.setSpacing(8)
        self.default_group = QButtonGroup(self)
        self.default_group.setExclusive(True)
        lay.addWidget(self.engine_box)
        erow = FlowLayout()
        self.add_btn = QPushButton(icons.icon("add"), "", clicked=lambda: self.add_engine())
        self.bundled_btn = QPushButton(visible=bundled_engine() is not None,
                                       clicked=lambda: bundled_engine() and self.add_engine("", str(bundled_engine())))
        self.scan_btn = QPushButton(clicked=self.add_folder_engines)
        self.releases_btn = QPushButton(icons.icon("external"), "", toolTip=settings_mod.RELEASES_URL,
                                        clicked=lambda: QDesktopServices.openUrl(QUrl(settings_mod.RELEASES_URL)))
        for b in (self.add_btn, self.bundled_btn, self.scan_btn):
            erow.addWidget(b)
        erow.add_trailing(self.releases_btn)
        lay.addLayout(erow)

    # ---- draft <-> form

    def load(self, s: Settings) -> None:
        self._loading = True
        try:
            self.language.setCurrentIndex(max(0, self.language.findData(s.language)))
            self.output.setText(s.outputDirectory)
            self.parallelism.setValue(max(1, s.parallelism))
            self.python.setText(s.python)
            self.mr2.setText(s.mr2Executable)
            self.confirm_replace.setChecked(s.confirmReplace)
            self.confirm_save.setChecked(s.confirmSave)
            self._hide_panel_on_focus = s.hidePanelOnFocus  # kept in the JSON, not shown
            self._set_engines(s.engines)
        finally:
            self._loading = False
        self._validate()

    def _set_engines(self, engines: list[Engine]) -> None:
        for r in self.rows:
            r.dispose()
        self.rows = []
        for e in engines:
            self.rows.append(EngineRow(self, e))
            self.engine_list.addWidget(self.rows[-1])
        self.add_btn.setEnabled(len(self.rows) < settings_mod.MAX_ENGINES)

    def value(self) -> Settings:
        return prefs_vm.normalized(Settings(
            self.language.currentData(), [r.value() for r in self.rows], self.output.text().strip(),
            self.parallelism.value(), self.python.text().strip() or "python", self.mr2.text().strip(),
            getattr(self, "_hide_panel_on_focus", True), self.confirm_replace.isChecked(),
            self.confirm_save.isChecked()))

    def changed(self, *_a) -> None:
        if self._loading:
            return
        self._loading = True  # our own draft signal must not reload the form
        try:
            self.svc.save_draft(self.value())
        finally:
            self._loading = False
        self._validate()

    def _external_draft(self) -> None:
        if not self._loading:
            self.load(self.svc.draft())

    def _validate(self) -> list[str]:
        problems = settings_mod.validate(self.value())
        self.problems.set_message("warning", "\n".join(problems))
        self.draft_note.setText(tr("settings.draftPending") if self.svc.has_draft else "")
        return problems

    # ---- engines

    def add_engine(self, name: str = "", exe: str = "") -> None:
        if len(self.rows) >= settings_mod.MAX_ENGINES:
            return
        self.rows.append(EngineRow(self, prefs_vm.new_engine(name, exe, [r.value() for r in self.rows])))
        self.engine_list.addWidget(self.rows[-1])
        self.add_btn.setEnabled(len(self.rows) < settings_mod.MAX_ENGINES)
        if exe and not name:
            self.rows[-1].suggest_name()
        self.changed()

    def add_folder_engines(self) -> int:
        """Add every engine of ``<UI folder>/engine`` that is not configured yet; returns how many."""
        found, folder = prefs_vm.folder_engines([r.value().executable for r in self.rows])
        found = found[:max(0, settings_mod.MAX_ENGINES - len(self.rows))]
        for p in found:
            self.add_engine("", str(p))
        self.svc.notice.emit(tr("settings.engines.scan.added", count=len(found)) if found
                             else tr("settings.engines.scan.none", folder=str(folder or "engine")))
        return len(found)

    def remove_engine(self, row: EngineRow) -> None:
        self._loading = True
        self._set_engines([r.value() for r in self.rows if r is not row])
        self._loading = False
        self.changed()

    def remove_empty_engines(self) -> int:
        """Drop engine rows with neither name nor executable (on apply and when Preferências closes)."""
        empty = [r for r in self.rows if settings_mod.is_empty_engine(r.value())]
        if empty:
            self._loading = True
            self._set_engines(settings_mod.without_empty_engines(self.value()).engines)
            self._loading = False
            self.changed()
        return len(empty)

    # ---- actions

    def apply(self) -> bool:
        self.remove_empty_engines()
        s = prefs_vm.with_ids(self.value(), {e.id for e in self.svc.settings.engines})
        problems = settings_mod.validate(s)
        if problems:
            self.svc.problem.emit(SETTINGS, "\n".join(problems))
            return False
        try:
            self.svc.apply_settings(s)
        except (settings_mod.SettingsError, OSError) as e:
            self.svc.problem.emit(SETTINGS, str(e))
            return False
        if s.language != self.window_.language():
            self.window_.set_language(s.language)
        self.svc.notice.emit(tr("settings.applied", path=self.svc.settings_path))
        return True

    def discard(self) -> None:
        self.svc.discard_draft()
        self.load(self.svc.draft())

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("settings.export"), "marlim3-settings.json", "JSON (*.json)")
        if not path:
            return
        protected = [c.doc.path for c in _open_docs() if c.doc is not None]
        try:
            self.svc.export_settings(self.value(), Path(path), protected)
        except (settings_mod.SettingsError, OSError) as e:
            self.svc.problem.emit(FILE, str(e))
            return
        self.svc.settled.emit(FILE, "")
        self.svc.notice.emit(tr("settings.exported", path=path))

    def import_(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("settings.import"), str(Path.home()), "JSON (*.json)")
        if not path:
            return  # cancelling keeps the current state
        try:
            s = self.svc.import_settings(Path(path))
        except (settings_mod.SettingsError, OSError) as e:
            QMessageBox.warning(self, tr("settings.import"), tr("settings.importFailed", error=e))
            return
        self.load(s)
        self.svc.notice.emit(tr("settings.imported", path=path))

    def show_section(self, name: str) -> None:
        self.sections.setCurrentRow(SECTIONS.index(name))

    def current_section(self) -> str:
        return SECTIONS[self.sections.currentRow()]

    def retranslate(self) -> None:
        self.interface_note.set_message("warning", tr("prefs.interface.note"))
        self.assoc_warning.set_message("warning", tr("settings.associate.warning"))
        self.title.setText(tr("settings.title"))
        for i, name in enumerate(SECTIONS):
            self.sections.item(i).setText(tr("prefs.section." + name))
        for key, label in self.cards.items():
            label.setText(tr("prefs.card." + key))
        texts = {
            self.language_label: "settings.language", self.assoc_btn: "menu.associate",
            self.assoc_note: "settings.associate.note", self.output_label: "engine.output",
            self.parallelism_label: "settings.parallelism", self.parallelism_note: "settings.parallelism.note",
            self.confirm_replace: "settings.confirmReplace", self.confirm_replace_note: "settings.confirmReplace.note",
            self.confirm_save: "settings.confirmSave", self.confirm_save_note: "settings.confirmSave.note",
            self.python_label: "settings.python", self.python_note: "settings.python.note",
            self.mr2_label: "settings.mr2", self.mr2_note: "settings.mr2.note",
            self.engines_guide: "settings.engines.guide", self.add_btn: "settings.engine.add",
            self.bundled_btn: "engine.bundled", self.scan_btn: "settings.engines.scan",
            self.releases_btn: "settings.releases", self.cancel_btn: "common.cancel",
            self.apply_btn: "settings.apply", self.ok_btn: "common.ok",
            self.export_action: "settings.export", self.import_action: "settings.import"}
        for widget, key in texts.items():
            widget.setText(tr(key))
        self.parallelism.setToolTip(tr("settings.parallelism.note"))
        self.scan_btn.setToolTip(tr("settings.engines.scan.tip", folder=str(engines_local.engine_folder() or "engine")))
        self.more_btn.setToolTip(tr("settings.json"))
        self.more_btn.setAccessibleName(tr("settings.json"))
        self.appearance.fill()


class PreferencesDialog(Retranslatable, QDialog):
    """Preferências (Ctrl+,): the settings form in a window of its own."""

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent or window)
        self.setObjectName("preferences")
        self.page = SettingsPage(docs, window, self)
        self.page.closeRequested.connect(self.close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.addWidget(self.page, 1)
        self.resize(900, 600)
        self.retranslate()

    def done(self, result: int) -> None:  # Esc and the window's close button keep the draft
        self.page.remove_empty_engines()
        super().done(result)

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.page.remove_empty_engines()
        super().closeEvent(e)

    def open_section(self, name: str | None = None) -> None:
        if name:
            self.page.show_section(name)
        self.show()
        self.raise_()
        self.activateWindow()

    def retranslate(self) -> None:
        self.setWindowTitle(tr("prefs.title"))


def _open_docs():
    from ..app.context import context

    return list(context().workspace.controllers)
