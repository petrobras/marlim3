"""Modelos › Rede: the branches of a network, how they connect and what the last run gave for each.

* **Diagrama**: a card per branch and an arrow per connection (``network_diagram.py``). A branch the engine left
  out of the last run is red.
* **Tramos**: the same branches in a table, with the results side by side.
* **Tramo selecionado**: the file, the connections and the options of the branch selected.
* **Configuração da rede**: the few settings of the network that matter in a steady-state run.

The rules are in ``core/network.py``. The branch models are files of their own, read from the disk, and each opens
in its own tab; every write here is one undo step of the network's document.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ...core import jsonpointer as jp
from ...core import network as nw
from ...core import templates
from ...core import unit_system as us
from ...core.equipment import ICONS
from ...core.i18n import tr
from ...core.jsondoc import Issue
from ...core.model import as_dict
from ...core.presentation import format_cell
from ...core.results import MANIFEST_FILE
from ...resources import icon_path
from .. import icons, tasks
from ..components.buttons import button
from ..components.icon_label import IconLabel
from ..new_model import NewModelDialog, Place
from ..live import Retranslatable, UnitAware, say
from ..theme import tokens
from ..widgets import LazyRefresh, Panel, PaneSplitter, context_menu, ghost_button, icon_button, plain, plain_tip
from . import network_diagram as nd
from .steady_view import NumberField, SettingsSection, model_of, write

LOOK_MS = 2000  # how often the branch files are looked at on the disk while the view is shown
BRANCH = Qt.ItemDataRole.UserRole
INTO_ROWS = 4  # of the list of branches one can flow into, before it scrolls
SETTINGS = (("ParametroInicial", "number"), ("Relaxacao", "number"), ("limiteConvergencia", "number"),
            ("fluidoRede", "choice"), ("threadRede", "int"), ("tipoModeloDrift", "bool"), ("ChuteNos", "bool"),
            ("Transiente", "bool"))
# (attribute of ``network.BranchRun``, engine unit, hint for the unit shown, decimals)
RESULTS = (("oil", "Sm3/d", "oil", 1), ("water", "Sm3/d", "water", 1), ("gas", "Sm3/d", "gás", 0),
           ("inlet_pressure", "kgf/cm2", "", 2), ("wellhead_pressure", "kgf/cm2", "", 2),
           ("outlet_pressure", "kgf/cm2", "", 2), ("outlet_temperature", "C", "", 1))


def _number(value: float | None, unit: str, hint: str, decimals: int) -> str:
    if value is None:
        return "—"
    return format_cell(us.tidy(round(us.current().to_display(value, unit, hint), decimals)))


class NetworkState(QObject):
    """What the view shows besides the document: the branch models and the last run, read again as they change."""

    changed = Signal()

    def __init__(self, docs: Any, runs: Any, view: QWidget):
        super().__init__(view)
        self.docs, self.runs, self.view = docs, runs, view
        self.infos: dict[int, nw.BranchInfo] = {}
        self.run: nw.NetworkRun | None = None
        self._read: object = None  # the folder and what was in it, of ``run``
        self._request = 0
        self._stamps: object = None
        self._timer = QTimer(self, interval=LOOK_MS)
        self._timer.timeout.connect(self.check)
        self._timer.start()
        runs.statusChanged.connect(self.check)

    @property
    def folder(self) -> Path | None:
        doc = self.docs.doc
        return doc.path.parent if doc is not None and doc.path is not None else None

    def file(self, branch: nw.Branch) -> Path | None:
        return self.folder / branch.file if self.folder is not None and branch.file else None

    def look(self, net: nw.Network) -> None:
        """The branch models as they are now."""
        files = {b.index: self.file(b) for b in net.branches}
        self.infos = {i: nw.branch_info(f) if f is not None else nw.BranchInfo() for i, f in files.items()}
        self._stamps = [nw.stamp(f) for f in files.values() if f is not None]

    def check(self) -> None:
        """Whether a branch file or the results changed, while the view is on the screen."""
        if not self.view.isVisible():
            return
        model = model_of(self.docs)
        if model is None or not nw.is_network(model):
            return
        if self._stamps != [nw.stamp(f) for b in nw.read(model).branches if (f := self.file(b)) is not None]:
            self.changed.emit()
        self.read_run()

    def read_run(self) -> None:
        """The results of the last run, read on a worker thread when they are not the ones already read."""
        doc = self.docs.doc
        path, seen = doc.path if doc is not None else None, self.runs.inspection
        folder = seen.folder if seen is not None and seen.exists else None
        now = (path, folder, [nw.stamp(f) for f in (path, folder / nw.REPORT, folder / MANIFEST_FILE)]
               if folder is not None and path is not None else None, self._stamps)
        if now == self._read:
            return
        self._read = now
        self._request += 1
        request = self._request

        def done(run: nw.NetworkRun | None) -> None:
            if request == self._request:
                self.run = run
                self.changed.emit()

        if folder is None or path is None:
            done(None)
            return
        tasks.run(lambda: nw.read_run(folder, path), done, lambda _e: done(None), owner=self)


class BranchTable(QTableWidget):
    """The branches by name: what each flows into and the results of the last run."""

    chosen = Signal(object)  # the numbers of the branches selected
    opened = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(0, 3 + len(RESULTS), parent)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self._filling = False
        self.itemSelectionChanged.connect(self._selected)
        self.cellActivated.connect(lambda row, _c: self.opened.emit(self._branch(row)))

    def _branch(self, row: int) -> int:
        item = self.item(row, 0)
        return int(item.data(BRANCH)) if item is not None else -1

    def selected(self) -> list[int]:
        return sorted({i.data(BRANCH) for i in self.selectedItems() if i.column() == 0})

    def _selected(self) -> None:
        if not self._filling:
            self.chosen.emit(self.selected())

    def select(self, branches: list[int]) -> None:
        self._filling = True
        self.clearSelection()
        mode = self.selectionMode()
        self.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for row in range(self.rowCount()):
            if self._branch(row) in branches:
                self.selectRow(row)
        self.setSelectionMode(mode)
        self._filling = False

    def show_network(self, net: nw.Network, infos: dict[int, nw.BranchInfo], run: nw.NetworkRun | None) -> None:
        self._filling = True
        system = us.current()
        self.setHorizontalHeaderLabels(
            [tr("network.col.branch"), tr("network.col.kind"), tr("network.col.into")]
            + [f"{tr('network.r.' + key)}\n({system.shown(unit, hint)})" for key, unit, hint, _d in RESULTS])
        self.setRowCount(len(net.branches))
        for row, b in enumerate(net.branches):
            got = run.branches.get(b.file) if run is not None else None
            why = run.dropped.get(b.file) if run is not None else None
            texts = [b.name, kind_text(b, infos), ", ".join(net.branches[j].name for j in b.to) or tr("network.outlet")]
            texts += [_number(getattr(got, key), unit, hint, d) if got is not None else "—"
                      for key, unit, hint, d in RESULTS]
            if infos.get(b.index, nw.BranchInfo()).kind == "line":  # no wellhead in it
                texts[3 + [r[0] for r in RESULTS].index("wellhead_pressure")] = ""
            if why is not None:
                texts[3:] = [tr("network.dropped")] + [""] * (len(RESULTS) - 1)
            for col, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setData(BRANCH, b.index)
                if col > 2 and why is None:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if why is not None:
                    item.setForeground(QColor(tokens().error))
                    item.setToolTip(plain_tip(tr("network.dropped.why", why=why)))
                self.setItem(row, col, item)
        self._filling = False


def kind_text(b: nw.Branch, infos: dict[int, nw.BranchInfo]) -> str:
    return tr("network.kind." + infos.get(b.index, nw.BranchInfo()).kind)


def _facts(info: nw.BranchInfo | None) -> list[str]:
    """The length and the diameter of a branch, in the units shown."""
    out = []
    if info is not None and info.length:
        out.append(us.measure(info.length, "m", "length", 0))
    if info is not None and info.diameter:
        out.append(tr("network.id", d=us.measure(info.diameter, "m", "diametro", 4)))
    return out


class BranchPanel(Retranslatable, UnitAware, Panel):
    """The branch selected: its file, what it flows into and its options."""

    def __init__(self, docs: Any, state: NetworkState, open_branch: Callable[[int], None], parent: QWidget | None = None):
        super().__init__(tr("network.branch"), parent)
        self.docs, self.state, self.index = docs, state, -1
        self.hint = QLabel(objectName="muted", wordWrap=True)
        self.name = plain(QLabel(objectName="sectionTitle"))
        self.facts = plain(QLabel(objectName="muted", wordWrap=True))
        self.file = QLineEdit()
        self.file.editingFinished.connect(self._file_typed)
        self.browse = icon_button("open-folder", key="network.file.browse")
        self.browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.file, 1)
        row.addWidget(self.browse)
        holder = QWidget()
        holder.setLayout(row)
        self.into = QListWidget()
        self.into.itemChanged.connect(self._into_changed)
        self.blocked = QComboBox()
        self.blocked.activated.connect(self._blocked_chosen)
        self.options = {key: QCheckBox() for key in ("ativo", "PressaoImposta", "reverso")}
        for key, box in self.options.items():
            box.clicked.connect(lambda on, k=key: self._option(k, on))
        self.guesses = {key: NumberField(docs, "") for key in ("PressaoMontante", "PressaoJusante")}
        self.open_btn = button("", "primary", "external")
        self.open_btn.clicked.connect(lambda: open_branch(self.index))
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.labels = {k: QLabel() for k in ("file", "into", "blocked", *self.guesses)}
        self.form.addRow(self.labels["file"], holder)
        self.form.addRow(self.labels["into"], self.into)
        self.form.addRow(self.labels["blocked"], self.blocked)
        for box in self.options.values():
            self.form.addRow(box)
        for key, field in self.guesses.items():
            self.form.addRow(self.labels[key], field)
        self.body_ = QWidget()
        lay = QVBoxLayout(self.body_)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(self.name, 1)
        top.addWidget(self.open_btn)
        lay.addLayout(top)
        lay.addWidget(self.facts)
        lay.addLayout(self.form)
        outer = QVBoxLayout()
        outer.setContentsMargins(12, 4, 12, 12)
        outer.addWidget(self.hint)
        outer.addWidget(self.body_)
        outer.addStretch(1)
        self.body_layout.addLayout(outer)
        self.retranslate()

    def show_branch(self, model: Any, net: nw.Network, index: int) -> None:
        """Branch ``index``; none of them with -1."""
        self.index = index
        self.hint.setVisible(index < 0)
        self.body_.setVisible(index >= 0)
        if index < 0:
            return
        b, info = net.branches[index], self.state.infos.get(index)
        self.name.setText(b.name)
        facts = [kind_text(b, self.state.infos), *_facts(info)]
        if info is not None and info.start is not None and info.end is not None and info.absolute:
            facts.append(tr("network.ends", a=self._point(info.start), b=self._point(info.end)))
        self.facts.setText(info.error if info is not None and info.error else " · ".join(facts))
        if not self.file.hasFocus() or not self.file.isModified():
            self.file.setText(b.file)
            self.file.setModified(False)
        self.open_btn.setEnabled(info is not None and info.kind != "missing")
        self._fill_into(model, net, b)
        entry = as_dict(nw.entry(model, index))
        for key, box in self.options.items():
            box.setChecked({"ativo": b.active, "PressaoImposta": b.imposed, "reverso": b.reversed}[key])
        guess = as_dict(as_dict(model).get("configuracaoInicial")).get("ChuteNos") is True
        for key, field in self.guesses.items():
            field.pointer = jp.join([nw.LINKS, index, key])
            field.show_value(entry.get(key))
            self.form.setRowVisible(field, guess)

    @staticmethod
    def _point(at: nw.Position) -> str:
        unit = us.current().shown("m", "length")
        return "(" + "; ".join(_number(v, "m", "length", 1) for v in at) + f") {unit}"

    def _fill_into(self, model: Any, net: nw.Network, b: nw.Branch) -> None:
        self.into.blockSignals(True)
        self.into.clear()
        for other in net.branches:
            if other.index == b.index:
                continue
            item = QListWidgetItem(other.name)
            item.setData(BRANCH, other.index)
            on = other.index in b.to
            why = "" if on else nw.refusal(model, b.index, other.index)
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
                          | (Qt.ItemFlag.NoItemFlags if why else Qt.ItemFlag.ItemIsEnabled))
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            item.setToolTip(plain_tip(why))
            self.into.addItem(item)
        self.into.blockSignals(False)
        rows = min(max(self.into.count(), 1), INTO_ROWS)  # a list as tall as its branches, up to a few
        self.into.setFixedHeight(rows * max(self.into.sizeHintForRow(0), 20) + 2 * self.into.frameWidth() + 4)
        self.blocked.clear()
        self.blocked.addItem(tr("network.blocked.none"), -1)
        for j in b.to:
            self.blocked.addItem(net.branches[j].name, j)
        self.blocked.setCurrentIndex(max(0, self.blocked.findData(b.blocked if b.blocked is not None else -1)))
        self.form.setRowVisible(self.blocked, len(b.to) == 2)

    # ---- edits

    def _write(self, changes: Callable[[Any], nw.Changes]) -> None:
        model = model_of(self.docs)
        if model is not None and self.index >= 0:
            write(self.docs, changes(model))

    def _into_changed(self, item: QListWidgetItem) -> None:
        a, b, on = self.index, item.data(BRANCH), item.checkState() == Qt.CheckState.Checked
        QTimer.singleShot(0, self, lambda: self._write(  # the list is filled again: not from its own signal
            lambda m: nw.connect(m, a, b) if on else nw.disconnect(m, a, b)))

    def _blocked_chosen(self, _i: int) -> None:
        chosen = self.blocked.currentData()
        self._write(lambda m: nw.set_option(m, self.index, "bloqueio", None if chosen == -1 else chosen))

    def _option(self, key: str, on: bool) -> None:
        self._write(lambda m: nw.set_option(m, self.index, key, (1 if on else 0) if key == "reverso" else on))

    def _file_typed(self) -> None:
        name = self.file.text().strip()
        if self.file.isModified():
            self.file.setModified(False)
            self.replace_file(name)

    def _browse(self) -> None:
        for name in pick_files(self, self.state.folder, one=True):
            self.replace_file(name)

    def replace_file(self, name: str) -> None:
        if name:
            self._write(lambda m: nw.replace_file(m, self.index, name))
        else:
            self.docs.changed.emit()  # back to the model's

    def apply_units(self) -> None:
        self.retranslate()

    def retranslate(self) -> None:
        self.set_title(tr("network.branch"))
        self.hint.setText(tr("network.branch.hint"))
        for key, label in self.labels.items():
            unit = f" ({us.current().shown('kgf/cm2')})" if key in self.guesses else ""
            label.setText(tr("network.f." + key) + unit)
        for key, box in self.options.items():
            box.setText(tr("network.f." + key))
            box.setToolTip(tr(f"network.f.{key}.tip"))
        self.file.setAccessibleName(tr("network.f.file"))
        self.into.setAccessibleName(tr("network.f.into"))
        self.blocked.setAccessibleName(tr("network.f.blocked"))
        self.open_btn.setText(tr("network.open"))


def pick_files(parent: QWidget, folder: Path | None, one: bool = False) -> list[str]:
    """Branch files chosen by the user, as the network writes them: from its own folder when they can be."""
    start, kinds = str(folder or Path.home()), tr("dialog.open.filter")
    if one:
        paths = [QFileDialog.getOpenFileName(parent, tr("network.file.title"), start, kinds)[0]]
    else:
        paths = QFileDialog.getOpenFileNames(parent, tr("network.file.title"), start, kinds)[0]
    return [relative(Path(p), folder) for p in paths if p]


def _on_seabed(info: nw.BranchInfo, at: nw.Position | None) -> nw.Position | None:
    """An end of a branch, when a template can meet it there: under water, in the coordinates of the network."""
    return at if at is not None and info.absolute and -at[1] >= templates.SEA[0].minimum else None


def relative(path: Path, folder: Path | None) -> str:
    try:
        name = os.path.relpath(path, folder) if folder is not None else str(path)
    except ValueError:  # another drive (Windows)
        name = str(path)
    return name.replace(os.sep, "/")


class NetworkActions(QObject):
    """What the toolbar, the menus and the diagram do to the network."""

    def __init__(self, view: NetworkView):
        super().__init__(view)
        self.view, self.docs, self.state = view, view.docs, view.state

    def _model(self) -> dict[str, Any] | None:
        return model_of(self.docs)

    def add_files(self) -> None:
        self._add(pick_files(self.view, self.state.folder))

    def add_new(self) -> None:
        """A branch from a template: a well that ends where the branch selected starts, or a line that starts where
        it ends and takes its flow."""
        model, chosen = self._model(), self.view.selected()
        if model is None or self.state.folder is None:
            return
        place = Place(self.state.folder)
        if len(chosen) == 1:
            info = self.state.infos.get(chosen[0], nw.BranchInfo())
            name = nw.read(model).branches[chosen[0]].name
            place = Place(self.state.folder, name, *(_on_seabed(info, at) for at in (info.start, info.end)))
        dialog = NewModelDialog(self.state.folder, self.view.window(), place)
        if not dialog.exec() or dialog.created is None:
            return
        name = relative(dialog.created, self.state.folder)
        if dialog.kind == templates.WELL or place.end is None:
            self._add([name], into=dialog.kind == templates.WELL)
            return
        count = len(nw.read(model).branches)
        if write(self.docs, nw.add(model, [name], fed_by=chosen[0])):
            self.view.select([count])

    def _add(self, names: list[str], into: bool = True) -> None:
        """New branches, flowing into the one selected."""
        model = self._model()
        if model is None or not names:
            return
        chosen = self.view.selected()
        count = len(nw.read(model).branches)
        if write(self.docs, nw.add(model, names, chosen[0] if into and len(chosen) == 1 else None)):
            self.view.select(list(range(count, count + len(names))))

    def duplicate(self) -> None:
        """A copy of the file of the branch selected, beside it, flowing into the same branches."""
        model, chosen = self._model(), self.view.selected()
        if model is None or len(chosen) != 1:
            return
        b = nw.read(model).branches[chosen[0]]
        source = self.state.file(b)
        try:
            copied = nw.copy_beside(source) if source is not None else None
        except OSError as e:
            self.docs.error.emit(str(e))
            return
        if copied is None:
            return
        count = len(nw.read(model).branches)
        if write(self.docs, nw.duplicate(model, b.index, relative(copied, self.state.folder))):
            self.docs.notice.emit(tr("network.duplicated", name=copied.name))
            self.view.select([count])

    def connect_(self, a: int, b: int) -> None:
        model = self._model()
        if model is None:
            return
        why = nw.refusal(model, a, b)
        if why:
            self.docs.error.emit(why)
        else:
            write(self.docs, nw.connect(model, a, b))

    def can_connect(self, a: int, b: int) -> bool:
        model = self._model()
        return model is not None and not nw.refusal(model, a, b)

    def remove(self) -> None:
        """The connection selected, or the branches selected: out of the network, their files stay."""
        model, chosen = self._model(), self.view.diagram.selection()
        if model is None or not chosen:
            return
        if isinstance(chosen, tuple):
            write(self.docs, nw.disconnect(model, *chosen))
            return
        names = ", ".join(nw.read(model).branches[i].name for i in chosen)
        self.view.diagram.select([])
        if write(self.docs, nw.remove(model, chosen)):
            self.docs.notice.emit(tr("network.removed", names=names))

    def move(self, places: dict[int, nw.Position]) -> None:
        model = self._model()
        if model is not None:
            write(self.docs, nw.move(model, nw.read(model), places))

    def arrange(self) -> None:
        model = self._model()
        if model is not None:
            write(self.docs, nw.rearrange(model))
            self.view.diagram.fit()

    def convert_keys(self) -> None:
        """An English network with the engine's own keys, in Portuguese: the only ones it reads."""
        doc = self.docs.doc
        if doc is not None and doc.visual_ok:
            self.docs.set_document_text(nw.text_of(self.docs.model))

    def menu(self, chosen: list[int] | tuple[int, int]) -> QMenu:
        """What can be done with what is selected."""
        view, menu = self.view, QMenu(self.view)
        if isinstance(chosen, tuple):
            menu.addAction(icons.icon("remove"), tr("network.disconnect"), self.remove)
            return menu
        if len(chosen) == 1:
            menu.addAction(icons.icon("external"), tr("network.open"), lambda: view.open_index(chosen[0]))
            menu.addAction(icons.icon("copy"), tr("network.duplicate"), self.duplicate)
        if chosen:
            menu.addAction(icons.icon("remove"), tr("network.remove"), self.remove)
        else:
            self.fill_add(menu)
            menu.addSeparator()
            menu.addAction(icons.icon("fit"), tr("network.fit"), view.diagram.fit)
        return menu

    def fill_add(self, menu: QMenu) -> None:
        menu.addAction(icons.icon("new-model"), tr("network.add.new"), self.add_new).setEnabled(
            self.state.folder is not None)
        menu.addAction(icons.icon("open-folder"), tr("network.add.file"), self.add_files)
        menu.addAction(icons.icon("copy"), tr("network.duplicate"), self.duplicate).setEnabled(
            len(self.view.selected()) == 1)


class NetworkView(Retranslatable, UnitAware, LazyRefresh, QWidget):
    def __init__(self, docs: Any, runs: Any, open_branch: Callable[[Path], None], parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.open_branch = docs, open_branch
        self.state = NetworkState(docs, runs, self)
        self.net = nw.Network()
        self.actions_ = NetworkActions(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        self.english = IconLabel(kind="warning", wrap=True)
        self.convert_btn = say(QPushButton(), setText="network.convert", setToolTip="network.convert.tip")
        self.convert_btn.clicked.connect(self.actions_.convert_keys)
        self.english_row = QWidget()
        el = QHBoxLayout(self.english_row)
        el.setContentsMargins(0, 0, 0, 0)
        el.addWidget(self.english, 1)
        el.addWidget(self.convert_btn)
        lay.addWidget(self.english_row)
        self.status = IconLabel(wrap=True)
        lay.addWidget(self.status)

        self.split = PaneSplitter(Qt.Orientation.Horizontal, self)
        self.left = PaneSplitter(Qt.Orientation.Vertical, self.split)
        self.right = PaneSplitter(Qt.Orientation.Vertical, self.split)
        self.split.addWidget(self.left)
        self.split.addWidget(self.right)
        self.split.setStretchFactor(0, 1)
        lay.addWidget(self.split, 1)

        self.diagram = nd.NetworkDiagram()
        self.diagram.can_connect = self.actions_.can_connect
        self.diagram_panel = Panel(tr("network.diagram"))
        self.diagram_panel.body_layout.addWidget(self.diagram)
        self._toolbar()
        self.table = BranchTable()
        self.table_panel = Panel(tr("network.branches"))
        self.table_panel.body_layout.addWidget(self.table)
        self.left.add_pane("diagram", self.diagram_panel, 1, scroll=False)
        self.left.add_pane("branches", self.table_panel, 0, scroll=False)
        self.branch = BranchPanel(docs, self.state, self.open_index)
        self.settings = SettingsSection(docs, "network.settings", SETTINGS)
        self.right.add_pane("branch", self.branch, 1)
        self.right.add_pane("settings", self.settings, 0)

        self.diagram.chosen.connect(self._chosen)
        self.table.chosen.connect(self.select)
        for source in (self.diagram, self.table):
            source.opened.connect(self.open_index)
        self.diagram.connected.connect(self.actions_.connect_)
        self.diagram.moved.connect(self.actions_.move)
        self.diagram.removeAsked.connect(self.actions_.remove)
        context_menu(self.diagram, self._menu)
        context_menu(self.table, lambda _pos: self.actions_.menu(self.selected()))
        docs.changed.connect(self.request_refresh)
        docs.pathChanged.connect(self.request_refresh)
        self.state.changed.connect(self.request_refresh)
        self.retranslate()

    def _toolbar(self) -> None:
        self.add_btn = ghost_button("")
        self.add_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_btn.setIcon(icons.icon("add", "text"))
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        say(self.add_btn, setText="network.add", setToolTip="network.add.tip")
        self.add_menu = QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(self._fill_add)
        self.add_btn.setMenu(self.add_menu)
        self.remove_btn = icon_button("remove", key="network.remove")
        self.remove_btn.clicked.connect(self.actions_.remove)
        self.arrange_btn = icon_button("reset", key="network.arrange")
        self.arrange_btn.clicked.connect(self.actions_.arrange)
        self.fit_btn = icon_button("fit", key="network.fit")
        self.fit_btn.clicked.connect(self.diagram.fit)
        for w in (self.add_btn, self.remove_btn, self.arrange_btn, self.fit_btn):
            self.diagram_panel.add_action(w)

    def _fill_add(self) -> None:
        self.add_menu.clear()
        self.actions_.fill_add(self.add_menu)

    # ---- the selection: the diagram's, followed by the table and the pane of the branch

    def selected(self) -> list[int]:
        chosen = self.diagram.selection()
        return chosen if isinstance(chosen, list) else []

    def select(self, branches: list[int]) -> None:
        self.diagram.select(branches)
        self._chosen(self.diagram.selection())

    def _chosen(self, what: list[int] | tuple[int, int]) -> None:
        branches = what if isinstance(what, list) else []
        self.table.select(branches)
        self.remove_btn.setEnabled(bool(what))
        self.branch.show_branch(model_of(self.docs), self.net, branches[0] if len(branches) == 1 else -1)

    def _menu(self, pos: Any) -> QMenu:
        item = self.diagram.itemAt(pos)
        if item is None:
            self.select([])
        elif not item.isSelected():
            self.diagram.scene_.clearSelection()
            item.setSelected(True)
        return self.actions_.menu(self.diagram.selection())

    def open_index(self, index: int) -> None:
        path = self.state.file(self.net.branches[index]) if 0 <= index < len(self.net.branches) else None
        if path is not None and path.is_file():
            self.open_branch(path)
        elif path is not None:
            self.docs.error.emit(tr("network.err.missing", path=path))

    # ---- what it shows

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self.state.check()  # back from a branch's tab: what was saved there

    def refresh(self) -> None:
        model = model_of(self.docs)
        if model is None or not nw.is_network(model):
            return
        self.net = nw.read(model)
        self.state.look(self.net)
        self.state.read_run()
        self.english_row.setVisible(self.docs.language == "en")
        self.english.set_message("warning", tr("network.english"))
        wrong = nw.check(model, self.state.infos)
        run = self.state.run
        self._tell(run)
        cards = [self._card(b, run, wrong) for b in self.net.branches]
        well = QIcon(str(icon_path(ICONS["ipr"])))
        pictures = [well if self._is_well(b) else icons.icon("dutos", "text") for b in self.net.branches]
        self.diagram.show_network(cards, pictures, nw.positions(model, self.net), self.net.links)
        self.table.show_network(self.net, self.state.infos, run)
        self.settings.refresh(model)
        self._chosen(self.diagram.selection())

    def _is_well(self, b: nw.Branch) -> bool:
        return self.state.infos.get(b.index, nw.BranchInfo()).kind == "well"

    def _card(self, b: nw.Branch, run: nw.NetworkRun | None, wrong: list[Issue]) -> nd.Card:
        info = self.state.infos.get(b.index, nw.BranchInfo())
        why = run.dropped.get(b.file) if run is not None else None
        issue = next((i for i in wrong if i.pointer.startswith((f"/{nw.FILES}/{b.index}", f"/{nw.LINKS}/{b.index}/"))
                      or i.pointer in (f"/{nw.LINKS}/{b.index}",)), None)
        state, note = nd.OK, ""
        if info.kind in ("missing", "invalid"):
            state, note = nd.MISSING, tr("network.kind." + info.kind)
        elif not b.active:
            state, note = nd.OFF, tr("network.off")
        elif why is not None:
            state, note = nd.DROPPED, tr("network.dropped")
        elif issue is not None:
            note = tr("network.check")
        got = run.branches.get(b.file) if run is not None else None
        lines: tuple[str, ...] = ()
        if got is not None and state == nd.OK:
            lines = _result_lines(got)
        details = [b.file, info.error, tr("network.dropped.why", why=why) if why is not None else "",
                   issue.message if issue is not None else ""]
        return nd.Card(b.index, b.name, " · ".join([kind_text(b, self.state.infos), *_facts(info)]), lines, state, note,
                       plain_tip("\n".join(d for d in details if d)))

    def _tell(self, run: nw.NetworkRun | None) -> None:
        """How the last run went, in one line."""
        if run is None:
            kind, text = "info", tr("network.run.none")
        elif run.unsolved:
            kind, text = "error", tr("network.run.unsolved")
        elif run.dropped:
            kind, text = "warning", tr("network.run.dropped")
        else:
            kind, text = "success", tr("network.run.ok")
        if run is not None and run.dropped:
            text += " " + tr("network.run.names", names=", ".join(Path(f).stem for f in run.dropped))
        if run is not None and run.stale:
            text += " " + tr("network.run.stale")
            kind = "warning" if kind == "success" else kind
        self.status.set_message(kind, text)

    def apply_units(self) -> None:
        self.request_refresh()

    def retranslate(self) -> None:
        self.diagram_panel.set_title(tr("network.diagram"))
        self.table_panel.set_title(tr("network.branches"))
        self.diagram.setAccessibleName(tr("network.diagram"))
        self.diagram.setAccessibleDescription(tr("network.diagram.keys"))
        self.table.setAccessibleName(tr("network.branches"))
        for sp in (self.split, self.left, self.right):
            sp.refresh_labels()
        self.request_refresh()


def _result_lines(got: nw.BranchRun) -> tuple[str, ...]:
    system = us.current()
    rates = tr("network.card.rates", oil=_number(got.oil, "Sm3/d", "oil", 0), water=_number(got.water, "Sm3/d", "water", 0),
               unit=system.shown("Sm3/d", "oil"))
    pressures = tr("network.card.pressures", a=_number(got.inlet_pressure, "kgf/cm2", "", 1),
                   b=_number(got.outlet_pressure, "kgf/cm2", "", 1), unit=system.shown("kgf/cm2"))
    return (rates if got.oil is not None else "", pressures)


__all__ = ["NetworkActions", "NetworkView"]
