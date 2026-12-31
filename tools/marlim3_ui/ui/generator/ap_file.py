"""What the AP and VFP tabs share: a parametric analysis file (``leituraAP.json``) open for editing.

Each tab has a file of its own, a model one: the file ``configuracaoInicial.arquivoAP`` names. It opens by
itself in the tab for what it does: **VFP** when it builds VFP tables (``tipoAP`` 1), **AP** otherwise; the
other tab says where it is, with a button that goes there. The bar loads the model's file, opens or saves
another, undoes and redoes, and *Usar no modelo* turns ``AP`` on in the model and points ``arquivoAP`` to
the file. Both run in steady state only: the page says so, and warns while the open model is transient (with
a button that switches it to Permanente).

``APFilePage`` is the page without its panes: a subclass makes them, then calls ``start``.
Rules in ``core/ap_input.py``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ...core import ap_input as ap
from ...core import run_mode as rm
from ...core.i18n import tr
from ...core.jsondoc import write_atomic
from ...resources import schema_file
from ..live import Retranslatable, UnitAware
from ...app.services import FILE, VALUE, services
from ..widgets import Banner, PaneSplitter, Panel, PanesButton, WhenShown, icon_button
from .ap_tables import ChecksPanel, SweepTable

FILTER = "JSON (*.json)"


def _schema() -> dict[str, Any]:
    path = schema_file(ap.SCHEMA_NAME)
    try:
        return ap.load(path) if path is not None else {}
    except (OSError, ValueError):
        return {}


def _stamp(path: Path | None) -> tuple[int, int] | None:
    """What tells that a file changed: its time and size; None when it is not there."""
    try:
        st = path.stat() if path is not None else None
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size) if st is not None else None


class _FileCommands(QWidget):
    """The file commands of the page: new, open, save, and the questions about unsaved changes."""

    VFP = False
    history: ap.History
    path: Path | None = None
    _loaded: tuple[int, int] | None = None  # the file as it was when read or written here
    _asked: tuple[Path, tuple[int, int] | None, bool] | None = None  # the last answer of ``elsewhere``
    model: Callable[[], Any]
    model_path: Callable[[], Path | None]
    refresh: Callable[[], None]

    def model_file(self) -> Path | None:
        """The AP file the open model names, there or not."""
        return ap.model_file(self.model(), self.model_path())

    def maybe_close(self, closing: bool = True) -> bool:
        """True when the edits may go: none, saved, or discarded by the user. ``closing``: the window closes
        (Save offered); else another file replaces this one (discard or cancel)."""
        if not self.history.dirty:
            return True
        buttons = QMessageBox.StandardButton
        if not closing:
            answer = QMessageBox.question(self, tr("vfp.tab" if self.VFP else "ap.tab"), tr("ap.discard"),
                                          buttons.Discard | buttons.Cancel)
            return answer == buttons.Discard
        answer = QMessageBox.question(self, tr("dialog.unsaved.title"),
                                      tr("ap.unsavedClose", name=self.path.name if self.path else self._default()),
                                      buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
        if answer == buttons.Save:
            return self.save()
        return answer == buttons.Discard

    def is_dirty_now(self) -> bool:
        return self.history.dirty

    def flush(self) -> None:
        """A value still being typed in a cell goes to the file: its editor closes as the focus leaves it."""
        cell = QApplication.focusWidget()
        if cell is not None and cell is not self and self.isAncestorOf(cell):
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            if cell.isVisible():
                cell.setFocus(Qt.FocusReason.OtherFocusReason)

    def undo(self) -> None:
        self._step(self.history.undo)

    def redo(self) -> None:
        self._step(self.history.redo)

    def _step(self, move: Callable[[], bool]) -> None:
        if move():
            self.refresh()

    def load(self, path: Path) -> bool:
        try:
            data = ap.load(path)
        except (OSError, ValueError) as e:
            services().problem.emit(FILE, tr("ap.loadError", path=str(path), error=str(e)))
            return False
        services().settled.emit(FILE, "")
        self.history = ap.History(data)
        self.path = Path(path)
        self._loaded = _stamp(self.path)
        if self.VFP and (not ap.is_vfp(data) or data.get("combinacao") is False):
            self.history = ap.History(ap.as_vfp(data))  # this tab builds VFP tables: tipoAP 1, whatever the file had
            self.history.dirty = True
            services().notice.emit(tr("vfp.converted", name=self.path.name))
        self.refresh()
        return True

    def load_model_file(self) -> None:
        target = self.model_file()
        if target is not None and target.is_file() and self.maybe_close(closing=False):
            self.load(target)

    def new_file(self) -> None:
        if self.maybe_close(closing=False):
            self.history, self.path, self._loaded = ap.History(ap.new(self.VFP)), None, None
            self.refresh()

    def open_file(self) -> None:
        if not self.maybe_close(closing=False):
            return
        model_path = self.model_path()
        start = self.path.parent if self.path else (model_path.parent if model_path is not None else Path.home())
        path, _ = QFileDialog.getOpenFileName(self, tr("ap.open"), str(start), FILTER)
        if path:
            self.load(Path(path))

    def write(self, path: Path) -> bool:
        try:
            write_atomic(Path(path), ap.dumps(self.history.data).encode("utf-8"))
        except OSError as e:
            services().problem.emit(FILE, tr("ap.saveError", path=str(path), error=str(e)))
            return False
        services().settled.emit(FILE, "")
        self.path = Path(path)
        self._loaded = _stamp(self.path)
        self.history.dirty = False
        self.refresh()
        services().notice.emit(tr("ap.saved", path=str(path)))
        return True

    def save(self) -> bool:
        self.flush()
        if self.path is None:
            return self.save_as()
        now = _stamp(self.path)
        if now is not None and now != self._loaded:  # written by another program meanwhile
            answer = QMessageBox.question(self, tr("dialog.external.title"),
                                          tr("dialog.overwriteDisk.text", name=self.path.name))
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return self.write(self.path)

    def _default(self) -> str:
        return ap.DEFAULT_VFP if self.VFP else ap.DEFAULT_FILE

    def suggested_path(self) -> Path:
        """Where *Salvar como* starts: this file, else the model's, or one beside it when that is the other tab's."""
        target = self.model_file()
        if self.path is not None or target is None:
            return self.path or Path.home() / self._default()
        return target.with_name(self._default()) if self.elsewhere(target) else target

    def elsewhere(self, target: Path | None) -> bool:
        """The file ``target`` is one for the other tab: it builds VFP tables and this is AP, or the opposite."""
        now = _stamp(target)
        if target is None or now is None:
            return False
        if self._asked is None or self._asked[:2] != (target, now):  # read once, until it changes
            try:
                other = ap.is_vfp(ap.load(target)) != self.VFP
            except (OSError, ValueError):
                other = False  # opening it says what is wrong with it
            self._asked = (target, now, other)
        return self._asked[2]

    def save_as(self) -> bool:
        self.flush()
        path, _ = QFileDialog.getSaveFileName(self, tr("ap.saveAs"), str(self.suggested_path()), FILTER)
        return self.write(Path(path)) if path else False


class APFilePage(UnitAware, Retranslatable, _FileCommands):
    """The AP and VFP tabs of Parametrização, but for their panes (``show_data`` fills them)."""

    TABLE: type[SweepTable] = SweepTable
    edited = Signal()  # the file, or its unsaved, undo and redo states

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        self.schema = _schema()
        self.sections = ap.sections(self.schema)
        self.history = ap.History(ap.new(self.VFP))
        lay = self.lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 4)
        bar = QHBoxLayout()
        self.file_label = QLabel(objectName="sectionTitle")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar.addWidget(self.file_label, 1)
        self.buttons: dict[str, QPushButton] = {}
        for key, fn in (("fromModel", self.load_model_file), ("new", self.new_file), ("open", self.open_file),
                        ("save", self.save), ("saveAs", self.save_as), ("useInModel", self.use_in_model)):
            b = QPushButton()
            b.clicked.connect(fn)
            self.buttons[key] = b
            bar.addWidget(b)
        self.undo_btn = icon_button("undo")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = icon_button("redo")
        self.redo_btn.clicked.connect(self.redo)
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.redo_btn)
        self.panels_btn = PanesButton(self.panes)
        bar.addWidget(self.panels_btn)
        lay.addLayout(bar)
        self.note = QLabel(objectName="muted", wordWrap=True)  # steady state only
        lay.addWidget(self.note)
        self.banner = Banner()  # the open model is transient, or its file is in the other tab
        lay.addWidget(self.banner)
        self._banner_for: tuple[str, ...] | None = None  # what the banner says, or was closed for
        self.sweeps, self.checks = self.TABLE(self, "vfp.table" if self.VFP else "ap.table"), ChecksPanel()
        self.table_panel, self.checks_panel = Panel(""), Panel("")
        self.table_panel.body_layout.addWidget(self.sweeps)
        self.checks_panel.body_layout.addWidget(self.checks)

    def start(self, body: QWidget) -> None:
        """The panes are made: put them in the page, follow the model and show the file."""
        self.lay.addWidget(body, 1)
        self.docs.changed.connect(WhenShown(self, self.refresh))  # hidden: on the next show (switching stays fast)
        model_later = WhenShown(self, self._model_changed)
        self.docs.activeChanged.connect(model_later)
        self.retranslate()
        if self.docs.has_document:  # built after the model opened: its AP file on show
            model_later()

    # ---- the page's own panes

    def panes(self) -> list[tuple[PaneSplitter, str]]:  # pragma: no cover - overridden
        raise NotImplementedError

    def show_data(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    # ---- the model

    def model(self) -> Any:
        docs = self.docs
        return docs.model if docs.has_document and docs.doc.visual_ok else None

    def model_path(self) -> Path | None:
        docs = self.docs
        return docs.doc.path if docs.has_document and docs.doc.path is not None else None

    def _model_changed(self) -> None:
        target = self.model_file()
        if (not self.history.dirty and target is not None and target.is_file() and self.path != target
                and not self.elsewhere(target)):
            self.load(target)
        self.refresh()

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        """The file was written elsewhere (the other tab, an editor) and has no edits here: read again."""
        super().showEvent(e)
        now = _stamp(self.path)
        if self.path is None or now is None or now == self._loaded or self.history.dirty:
            return
        self._loaded = now
        if self.VFP and self.elsewhere(self.path):  # it builds no VFP table any more: the AP tab has it
            self.new_file()
        else:
            self.load(self.path)

    # ---- editing

    def change(self, fn: Callable[[dict[str, Any]], None]) -> None:
        services().settled.emit(VALUE, "")  # a value refused before was typed again, or given up
        self.history.change(fn)
        self.refresh()

    def refresh(self) -> None:
        data = self.history.data
        self.show_data()
        self.sweeps.fill(data)
        self.checks.fill(data, ap.count(data, self.sections),
                         ap.check(data, self.schema, self.sections, self.model()))
        self._update_bar()
        self._update_banner()
        self.edited.emit()

    def _update_bar(self) -> None:
        name = str(self.path) if self.path is not None else tr("vfp.unsaved" if self.VFP else "ap.unsaved")
        self.file_label.setText(("• " if self.history.dirty else "") + name)
        self.undo_btn.setEnabled(self.history.can_undo)
        self.redo_btn.setEnabled(self.history.can_redo)
        target = self.model_file()
        self.buttons["fromModel"].setEnabled(target is not None and target.is_file())
        self.buttons["fromModel"].setToolTip(str(target) if target is not None else tr("ap.noModel"))
        self.buttons["useInModel"].setEnabled(self.model() is not None and self.path is not None)

    def _update_banner(self) -> None:
        """A warning while the open model is transient (steady state only), or where its AP file is open, with
        a way out of each."""
        model, target = self.model(), self.model_file()
        state = rm.regime(model) if model is not None else None
        other = target if target != self.path and self.elsewhere(target) else None
        key = (str(self.model_path() or ""), state or "", str(other or ""))
        if key == self._banner_for:
            return  # shown already, or closed by the user for this model and state
        self._banner_for = key
        if state == "transient":
            steady = QPushButton(tr("ap.makeSteady"))
            steady.clicked.connect(self.make_steady)
            self.banner.show_message("warning", tr("ap.transientBanner"), [steady])
        elif other is not None:
            go = QPushButton(tr("ap.goToAP" if self.VFP else "ap.goToVFP"))
            go.clicked.connect(lambda: self.window_.generator.show_tab("ap" if self.VFP else "vfp"))
            self.banner.show_message("info", tr("ap.modelFileIsAP" if self.VFP else "ap.modelFileIsVFP",
                                                name=other.name), [go])
        else:
            self.banner.hide()

    def make_steady(self) -> bool:
        """configuracaoInicial.transiente = false in the open model (one undo step)."""
        tab, model = self.window_.current_tab(), self.model()
        if tab is None or model is None:
            return False
        return bool(tab.docs.set_values(rm.regime_changes(model, "steady")))

    def use_in_model(self) -> bool:
        """``AP: true`` and ``arquivoAP`` (relative to the model's folder) in the open model, and
        ``paralelizaAP: true`` when the file asks for more than one thread: one undo step."""
        tab = self.window_.current_tab()
        model_path = self.model_path()
        if tab is None or self.path is None or model_path is None:
            return False
        try:
            name = os.path.relpath(self.path, model_path.parent).replace(os.sep, "/")
        except ValueError:  # another drive
            name = str(self.path)
        cfg = (self.model() or {}).get("configuracaoInicial")
        if not isinstance(cfg, dict):
            return False
        wanted: dict[str, Any] = {"AP": True, "arquivoAP": name}
        threads = self.history.data.get("nthread")
        if isinstance(threads, int) and threads > 1:
            wanted["paralelizaAP"] = True
        changes = [(f"/configuracaoInicial/{k}", v) for k, v in wanted.items() if cfg.get(k) != v]
        if changes and not tab.docs.set_values(changes):
            return False
        services().notice.emit(tr("ap.used", name=name))
        return True

    # ---- texts and units

    def apply_units(self) -> None:
        self.refresh()

    def retranslate(self) -> None:
        for key, b in self.buttons.items():
            b.setText(tr("ap." + key))
        self.buttons["useInModel"].setToolTip(tr("ap.useInModelTip"))
        self.undo_btn.setToolTip(tr("menu.undo"))
        self.redo_btn.setToolTip(tr("menu.redo"))
        self.table_panel.set_title(tr("ap.table"))
        self.checks_panel.set_title(tr("ap.checks"))
        self.note.setText(tr("vfp.steadyOnly" if self.VFP else "ap.steadyOnly"))
        for splitter in {sp for sp, _key in self.panes()}:
            splitter.refresh_labels()
        if not self.banner.isHidden():
            self._banner_for = None  # said again in the new language
        self.refresh()
