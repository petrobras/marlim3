"""Gerador de casos › AP / VFP: the parametric analysis input file (``leituraAP.json``).

Three panes:

* **Seções**: *Geral*, then every sweep section of the schema (``IPR``, ``psep``, ``FonteLiquido`` …),
  checked when the file has it; the VFP tables (``tipoAP`` 1) need the ones marked *VFP*.
* **Edição**: the general settings as a form, or the section chosen: one row per instance (the
  index column picks a model item by its position among the active ones), one column per sweep;
  a sweep is written ``10, 20, 30`` or ``10:30:10`` (start:end:step).
* **Tabela** (below Edição): every sweep of the file as a column, its values down the rows, edited
  in place; a header click shows its section in Edição.
* **Verificação**: the number of cases, the problems (schema, VFP rules, indexes the open model
  lacks) and the file as it will be written.

AP runs in steady state only: the tab says so, and a banner warns while the open model is transient
(with a button that switches it to Permanente). The bar loads the open model's AP file
(``configuracaoInicial.arquivoAP`` in the model's folder), opens or saves another one, and
*Usar no modelo* turns ``AP`` on in the model and points
``arquivoAP`` to this file. Rules in ``core/ap_input.py``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core import ap_input as ap
from ...core import run_mode as rm
from ...core.i18n import tr
from ...core.jsondoc import write_atomic
from ...resources import schema_file
from .. import icons
from ..live import Retranslatable
from ..services import services
from ..theme import mono_font
from ..widgets import Banner, PaneSplitter, Panel, PanesButton, WhenShown, icon_button

GENERAL = "__general__"
FILTER = "JSON (*.json)"


def _schema() -> dict[str, Any]:
    path = schema_file(ap.SCHEMA_NAME)
    try:
        return ap.load(path) if path is not None else {}
    except (OSError, ValueError):
        return {}


def _issue_text(issue: ap.Issue) -> str:
    text = tr(issue.message, **dict(issue.args)) if issue.message.startswith("ap.issue.") else issue.message
    return f"{issue.pointer}: {text}" if issue.pointer else text[:1].upper() + text[1:]


# ---------------------------------------------------------------- Geral


class GeneralForm(Retranslatable, QWidget):
    """tipoAP, vfp, combinacao, imprimePerfil, nthread."""

    def __init__(self, page: APPage):
        super().__init__()
        self.page = page
        props = page.schema.get("properties", {})
        form = QFormLayout(self)
        form.setContentsMargins(12, 8, 12, 12)
        self.tipo = QComboBox()
        for v in (0, 1):
            self.tipo.addItem("", v)
        self.vfp = QComboBox()
        for v in (0, 1, 2, 3):
            self.vfp.addItem("", v)
        self.combinacao = QCheckBox()
        self.imprime = QCheckBox()
        self.nthread = QSpinBox(minimum=1, maximum=256)
        self.widgets: dict[str, QWidget] = {"tipoAP": self.tipo, "vfp": self.vfp, "combinacao": self.combinacao,
                                            "imprimePerfil": self.imprime, "nthread": self.nthread}
        self.labels: dict[str, QLabel] = {}
        for key, w in self.widgets.items():
            label = QLabel(key)
            label.setToolTip(str(props.get(key, {}).get("description", "")))
            w.setToolTip(label.toolTip())
            self.labels[key] = label
            form.addRow(label, w)
        self.tipo.activated.connect(lambda _i: self.write("tipoAP", self.tipo.currentData()))
        self.vfp.activated.connect(lambda _i: self.write("vfp", self.vfp.currentData()))
        self.combinacao.toggled.connect(lambda on: self.write("combinacao", on))
        self.imprime.toggled.connect(lambda on: self.write("imprimePerfil", on))
        self.nthread.valueChanged.connect(lambda v: self.write("nthread", v))
        self._filling = False
        self.retranslate()

    def default(self, key: str) -> Any:
        return self.page.schema.get("properties", {}).get(key, {}).get("default")

    def fill(self, data: dict[str, Any]) -> None:
        self._filling = True
        value = {k: data.get(k, self.default(k)) for k in self.widgets}
        self.tipo.setCurrentIndex(max(0, self.tipo.findData(value["tipoAP"])))
        self.vfp.setCurrentIndex(max(0, self.vfp.findData(value["vfp"])))
        self.combinacao.setChecked(value["combinacao"] is not False)
        self.combinacao.setEnabled(value["tipoAP"] != 1)  # VFP tables need every combination
        self.imprime.setChecked(value["imprimePerfil"] is not False)
        self.imprime.setEnabled(value["tipoAP"] != 1)  # ignored by VFP
        self.vfp.setEnabled(value["tipoAP"] == 1)
        self.nthread.setValue(int(value["nthread"] or 1))
        for key, label in self.labels.items():
            font = label.font()
            font.setItalic(key not in data)  # not in the file: the default
            label.setFont(font)
        self._filling = False

    def write(self, key: str, value: Any) -> None:
        if self._filling:
            return

        def apply(data: dict[str, Any]) -> None:
            data[key] = value
            if key == "tipoAP" and value == 1:
                data["combinacao"] = True  # the schema requires it for VFP

        self.page.change(apply)

    def retranslate(self) -> None:
        for i, key in enumerate(("ap.tipo.standard", "ap.tipo.vfp")):
            self.tipo.setItemText(i, tr(key))
        for i, key in enumerate(("ap.vfp.cmg", "ap.vfp.eclipse", "ap.vfp.cmg2", "ap.vfp.eclipse2")):
            self.vfp.setItemText(i, tr(key))
        self.combinacao.setText(tr("ap.combinacao"))
        self.imprime.setText(tr("ap.imprimePerfil"))


# ---------------------------------------------------------------- one section


class SectionEditor(Retranslatable, QWidget):
    """One row per instance of the section (one for a single object), one column per sweep."""

    def __init__(self, page: APPage):
        super().__init__()
        self.page = page
        self.section: ap.Section | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.description = QLabel(objectName="muted", wordWrap=True)
        lay.addWidget(self.description)
        self.table = QTableWidget(0, 0)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._edited)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.add_btn = QPushButton(icons.icon("add"), "")
        self.add_btn.clicked.connect(self.add)
        self.remove_btn = QPushButton(icons.icon("remove"), "")
        self.remove_btn.clicked.connect(self.remove)
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        self.hint = QLabel(objectName="muted")
        row.addWidget(self.hint)
        lay.addLayout(row)
        self._filling = False
        self.retranslate()

    def columns(self) -> list[str]:
        s = self.section
        if s is None:
            return []
        return ([s.index_key] if s.index_key else []) + list(s.sweeps)

    def items(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        s = self.section
        if s is None:
            return []
        value = data.get(s.key)
        if s.multiple:
            return [i if isinstance(i, dict) else {} for i in value] if isinstance(value, list) else []
        return [value] if isinstance(value, dict) else []

    def show_section(self, section: ap.Section, data: dict[str, Any]) -> None:
        self.section = section
        self.fill(data)

    def fill(self, data: dict[str, Any]) -> None:
        s = self.section
        if s is None:
            return
        self._filling = True
        self.description.setText(s.description)
        cols = self.columns()
        model_list = ap.MODEL_LISTS.get(s.key) if s.multiple else None
        self.table.setColumnCount(len(cols) + (1 if model_list else 0))
        self.table.setHorizontalHeaderLabels(cols + ([tr("ap.col.object")] if model_list else []))
        props = self.page.section_props(s)
        for c, key in enumerate(cols):
            header = self.table.horizontalHeaderItem(c)
            if header is not None:
                header.setToolTip(str(props.get(key, {}).get("description", "")))
        items = self.items(data)
        model_items = ap.active_items(self.page.model(), model_list) if model_list else []
        self.table.setRowCount(len(items))
        for r, item in enumerate(items):
            for c, key in enumerate(cols):
                value = item.get(key)
                text = ap.format_series(value) if key != s.index_key else ("" if value is None else str(value))
                cell = QTableWidgetItem(text)
                cell.setData(Qt.ItemDataRole.UserRole, key)
                self.table.setItem(r, c, cell)
            if model_list:
                index = item.get(s.index_key or "")
                label = (ap.item_label(model_items[index]) or f"{model_list}[{index}]"
                         if isinstance(index, int) and 0 <= index < len(model_items) else "—")
                cell = QTableWidgetItem(label)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cell.setToolTip(tr("ap.objectTip", list=model_list))
                self.table.setItem(r, len(cols), cell)
        for c in range(len(cols)):
            self.table.setColumnWidth(c, 110 if c or not s.index_key else 80)
        self.add_btn.setEnabled(s.multiple or not items)
        self.remove_btn.setEnabled(bool(items))
        self._filling = False

    def _edited(self, cell: QTableWidgetItem) -> None:
        s = self.section
        key = cell.data(Qt.ItemDataRole.UserRole)
        if self._filling or s is None or not key:
            return
        row, text = cell.row(), cell.text().strip()
        try:
            if key == s.index_key:
                value: Any = int(text)
            else:
                value = ap.parse_series(text, integer=key in s.integer_sweeps) if text else None
        except ValueError:
            services().error.emit(tr("ap.badSeries", key=key, text=text))
            self.page.refresh()
            return

        def apply(data: dict[str, Any]) -> None:
            item = data[s.key][row] if s.multiple else data[s.key]
            if value is None:
                item.pop(key, None)
            else:
                item[key] = value

        self.page.change(apply)

    def add(self) -> None:
        s = self.section
        if s is None:
            return

        def apply(data: dict[str, Any]) -> None:
            if s.multiple:
                items = data.setdefault(s.key, [])
                used = {i.get(s.index_key) for i in items if isinstance(i, dict)}
                index = next(n for n in range(len(items) + 1) if n not in used)
                items.append({s.index_key: index} if s.index_key else {})
            else:
                data.setdefault(s.key, {})

        self.page.change(apply)

    def remove(self) -> None:
        s = self.section
        if s is None:
            return
        row = self.table.currentRow()

        def apply(data: dict[str, Any]) -> None:
            if s.multiple:
                items = data.get(s.key) or []
                if 0 <= row < len(items) or items:
                    items.pop(row if 0 <= row < len(items) else len(items) - 1)
                if not items:
                    data.pop(s.key, None)
            else:
                data.pop(s.key, None)

        self.page.change(apply)

    def retranslate(self) -> None:
        self.add_btn.setText(tr("ap.addRow"))
        self.remove_btn.setText(tr("ap.removeRow"))
        self.hint.setText(tr("ap.seriesHint"))


# ---------------------------------------------------------------- Tabela: every sweep side by side


def _resolve(data: dict[str, Any], pointer: str) -> Any:
    node: Any = data
    for token in pointer.strip("/").split("/"):
        node = node[int(token)] if isinstance(node, list) else node.get(token) if isinstance(node, dict) else None
    return node


def sweep_label(pointer: str, data: dict[str, Any]) -> str:
    """``/FonteLiquido/0/vazLiq`` → ``FonteLiquido[indiceFL 0] · vazLiq``; ``/psep/pressao`` → ``psep · pressao``."""
    parts = pointer.strip("/").split("/")
    if len(parts) == 3:
        item = _resolve(data, "/" + "/".join(parts[:2]))
        index = next(((k, v) for k, v in item.items() if k.startswith("indice")), None) if isinstance(item, dict) else None
        where = f"{parts[0]}[{index[0]} {index[1]}]" if index else f"{parts[0]}[{parts[1]}]"
        return f"{where} · {parts[2]}"
    return " · ".join(parts)


class SweepTable(QTableWidget):
    """Every sweep of the file as a column, its values down the rows; the last row adds a value."""

    def __init__(self, page: APPage):
        super().__init__(0, 0)
        self.page = page
        self.pointers: list[str] = []
        self._filling = False
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.itemChanged.connect(self._edited)

    def fill(self, data: dict[str, Any]) -> None:
        self._filling = True
        series = ap.series_of(data, self.page.sections)
        self.pointers = [p for p, _v in series]
        rows = max((len(v) for _p, v in series), default=0) + (1 if series else 0)
        self.setColumnCount(len(series))
        self.setRowCount(rows)
        self.setHorizontalHeaderLabels([sweep_label(p, data) for p in self.pointers])
        self.setVerticalHeaderLabels([str(r + 1) for r in range(rows)])
        for c, (pointer, values) in enumerate(series):
            header = self.horizontalHeaderItem(c)
            if header is not None:
                header.setToolTip(tr("ap.sweepTip", pointer=pointer, n=len(values)))
            for r in range(rows):
                item = QTableWidgetItem(ap.format_series([values[r]]) if r < len(values) else "")
                if r > len(values):  # only the row right after the values takes a new one
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.setItem(r, c, item)
        self._filling = False

    def _header_clicked(self, column: int) -> None:
        if 0 <= column < len(self.pointers):
            self.page.select_section(self.pointers[column].strip("/").split("/")[0])

    def _edited(self, item: QTableWidgetItem) -> None:
        if self._filling or not 0 <= item.column() < len(self.pointers):
            return
        pointer, row, text = self.pointers[item.column()], item.row(), item.text().strip()
        section = next(s for s in self.page.sections if s.key == pointer.strip("/").split("/")[0])
        key = pointer.rsplit("/", 1)[1]
        try:
            values = ap.parse_series(text, integer=key in section.integer_sweeps) if text else []
        except ValueError:
            services().error.emit(tr("ap.badSeries", key=key, text=text))
            self.page.refresh()
            return
        parent_ptr = pointer.rsplit("/", 1)[0]

        def apply(data: dict[str, Any]) -> None:
            owner = _resolve(data, parent_ptr)
            lst = owner[key]
            if not values:  # emptied: the value goes (the sweep too when it was the last)
                if row < len(lst):
                    del lst[row]
                if not lst:
                    del owner[key]
                return
            lst[row:row + 1] = values  # one value, or a list / range typed in one cell

        self.page.change(apply)


# ---------------------------------------------------------------- Verificação


class ChecksPanel(Retranslatable, QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.cases = QLabel(objectName="sectionTitle")
        self.issues = QListWidget()
        self.issues.setWordWrap(True)
        self.preview = QPlainTextEdit(readOnly=True)
        self.preview.setFont(mono_font())
        self.preview_label = QLabel(objectName="muted")
        lay.addWidget(self.cases)
        lay.addWidget(self.issues, 1)
        lay.addWidget(self.preview_label)
        lay.addWidget(self.preview, 2)
        self.retranslate()

    def fill(self, data: dict[str, Any], count: ap.Count, issues: list[ap.Issue]) -> None:
        if count.mismatch:
            self.cases.setText(tr("ap.cases.mismatch"))
        else:
            self.cases.setText(tr("ap.cases", cases=f"{count.cases:,}".replace(",", "\u202f"), sweeps=count.sweeps))
        self.issues.clear()
        for issue in issues:
            item = QListWidgetItem(icons.icon(issue.severity if issue.severity != "info" else "info", issue.severity),
                                   _issue_text(issue))
            self.issues.addItem(item)
        if not issues:
            self.issues.addItem(QListWidgetItem(icons.icon("success", "success"), tr("ap.noIssues")))
        self.preview.setPlainText(ap.dumps(data))

    def retranslate(self) -> None:
        self.preview_label.setText(tr("ap.preview"))


# ---------------------------------------------------------------- the page


class APPage(Retranslatable, QWidget):
    """The AP / VFP tab of Gerador de casos."""

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        self.schema = _schema()
        self.sections = ap.sections(self.schema)
        self.history = ap.History()
        self.path: Path | None = None
        lay = QVBoxLayout(self)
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
        self.undo_btn.clicked.connect(lambda: self._step(self.history.undo))
        self.redo_btn = icon_button("redo")
        self.redo_btn.clicked.connect(lambda: self._step(self.history.redo))
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.redo_btn)
        self.panels_btn = PanesButton(lambda: [(self.split, "sections"), (self.middle, "edit"), (self.middle, "table"),
                                               (self.split, "checks")])
        bar.addWidget(self.panels_btn)
        lay.addLayout(bar)
        self.note = QLabel(objectName="muted", wordWrap=True)  # AP runs in steady state only
        lay.addWidget(self.note)
        self.banner = Banner()  # the open model is transient
        lay.addWidget(self.banner)
        self._banner_for: tuple[str, str] | None = None  # (model, state) the banner shows or was closed for

        self.list = QListWidget()
        self.list.currentRowChanged.connect(lambda _r: self.show_current())
        self.list.itemChanged.connect(self._toggled)
        self.general = GeneralForm(self)
        self.editor = SectionEditor(self)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.general)
        self.stack.addWidget(self.editor)
        self.checks = ChecksPanel()
        self.sweeps = SweepTable(self)
        self.sections_panel, self.edit_panel, self.checks_panel = Panel(""), Panel(""), Panel("")
        self.table_panel = Panel("")
        self.sections_panel.body_layout.addWidget(self.list)
        self.edit_panel.body_layout.addWidget(self.stack)
        self.table_panel.body_layout.addWidget(self.sweeps)
        self.checks_panel.body_layout.addWidget(self.checks)
        self.sections_panel.setMinimumWidth(200)
        self.middle = PaneSplitter(Qt.Orientation.Vertical)  # Edição over Tabela
        self.middle.add_pane("edit", self.edit_panel, 1, scroll=False)
        self.middle.add_pane("table", self.table_panel, 1, scroll=False)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("sections", self.sections_panel, 0)
        self.split.addWidget(self.middle)
        self.split.setStretchFactor(1, 3)
        self.split.add_pane("checks", self.checks_panel, 2)
        self.split.setSizes([240, 700, 420])
        lay.addWidget(self.split, 1)
        self._filling = False
        docs.changed.connect(WhenShown(self, self.refresh))  # hidden: on the next show (switching stays fast)
        model_later = WhenShown(self, self._model_changed)
        docs.activeChanged.connect(model_later)
        self._fill_list()
        self.retranslate()
        self.list.setCurrentRow(0)
        if docs.has_document:  # built after the model opened (when Parametrização/VFP is first shown): its AP file on show
            model_later()

    # ---- the model

    def model(self) -> Any:
        docs = self.docs
        return docs.model if docs.has_document and docs.doc.visual_ok else None

    def model_path(self) -> Path | None:
        docs = self.docs
        return docs.doc.path if docs.has_document and docs.doc.path is not None else None

    def section_props(self, s: ap.Section) -> dict[str, Any]:
        sub = self.schema.get("properties", {}).get(s.key, {})
        body = sub.get("items", {}) if s.multiple else sub
        return dict(body.get("properties", {}))

    def _model_changed(self) -> None:
        target = ap.model_file(self.model(), self.model_path())
        if not self.history.dirty and target is not None and target.is_file() and self.path != target:
            self.load(target)
        self.refresh()

    # ---- editing

    def change(self, fn) -> None:  # noqa: ANN001 - a callable on the data
        self.history.change(fn)
        self.refresh()

    def _step(self, move) -> None:  # noqa: ANN001 - History.undo or redo
        if move():
            self.refresh()

    def _fill_list(self) -> None:
        self._filling = True
        self.list.clear()
        general = QListWidgetItem()
        general.setData(Qt.ItemDataRole.UserRole, GENERAL)
        self.list.addItem(general)
        for s in self.sections:
            item = QListWidgetItem(s.key)
            item.setData(Qt.ItemDataRole.UserRole, s.key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setToolTip(s.description)
            self.list.addItem(item)
        self._filling = False

    def _toggled(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if self._filling or key == GENERAL:
            return
        on = item.checkState() == Qt.CheckState.Checked
        s = next(x for x in self.sections if x.key == key)

        def apply(data: dict[str, Any]) -> None:
            if not on:
                data.pop(key, None)
            elif key not in data:
                data[key] = [{s.index_key: 0}] if s.multiple and s.index_key else ([{}] if s.multiple else {})

        self.change(apply)
        self.list.setCurrentItem(item)

    def show_current(self) -> None:
        item = self.list.currentItem()
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else GENERAL
        if key == GENERAL:
            self.stack.setCurrentWidget(self.general)
            self.general.fill(self.history.data)
            return
        self.stack.setCurrentWidget(self.editor)
        self.editor.show_section(next(s for s in self.sections if s.key == key), self.history.data)

    def refresh(self) -> None:
        data = self.history.data
        self._filling = True
        vfp = data.get("tipoAP") == 1
        for i in range(1, self.list.count()):
            item = self.list.item(i)
            key = item.data(Qt.ItemDataRole.UserRole)
            item.setCheckState(Qt.CheckState.Checked if key in data else Qt.CheckState.Unchecked)
            mark = " · VFP" if vfp and key in ap.VFP_REQUIRED else ""
            n = len(data[key]) if isinstance(data.get(key), list) else 0
            item.setText(key + (f" ({n})" if n else "") + mark)
        self._filling = False
        self.show_current()
        issues = ap.check(data, self.schema, self.sections, self.model())
        self.checks.fill(data, ap.count(data, self.sections), issues)
        self.sweeps.fill(data)
        self._update_bar()
        self._update_banner()

    def _update_banner(self) -> None:
        """A warning while the open model is transient (AP runs in steady state only), with a way out."""
        model = self.model()
        state = rm.regime(model) if model is not None else None
        key = (str(self.model_path() or ""), state or "")
        if key == self._banner_for:
            return  # shown already, or closed by the user for this model and state
        self._banner_for = key
        if state != "transient":
            self.banner.hide()
            return
        steady = QPushButton(tr("ap.makeSteady"))
        steady.clicked.connect(self.make_steady)
        self.banner.show_message("warning", tr("ap.transientBanner"), [steady])

    def make_steady(self) -> bool:
        """configuracaoInicial.transiente = false in the open model (one undo step)."""
        tab, model = self.window_.current_tab(), self.model()
        if tab is None or model is None:
            return False
        return bool(tab.docs.set_values(rm.regime_changes(model, "steady")))

    def select_section(self, key: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key:
                self.list.setCurrentRow(i)
                return

    def _update_bar(self) -> None:
        name = str(self.path) if self.path is not None else tr("ap.unsaved")
        self.file_label.setText(("• " if self.history.dirty else "") + name)
        self.undo_btn.setEnabled(self.history.can_undo)
        self.redo_btn.setEnabled(self.history.can_redo)
        target = ap.model_file(self.model(), self.model_path())
        self.buttons["fromModel"].setEnabled(target is not None and target.is_file())
        self.buttons["fromModel"].setToolTip(str(target) if target is not None else tr("ap.noModel"))
        self.buttons["useInModel"].setEnabled(self.model() is not None and self.path is not None)

    # ---- files

    def maybe_close(self, closing: bool = True) -> bool:
        """True when the edits may go: none, saved, or discarded by the user. ``closing``: the window closes
        (Save offered); else another file replaces this one (discard or cancel)."""
        if not self.history.dirty:
            return True
        if not closing:
            answer = QMessageBox.question(self, tr("ap.tab"), tr("ap.discard"),
                                          QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            return answer == QMessageBox.StandardButton.Discard
        answer = QMessageBox.question(
            self, tr("dialog.unsaved.title"), tr("ap.unsavedClose", name=self.path.name if self.path else ap.DEFAULT_FILE),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def load(self, path: Path) -> bool:
        try:
            data = ap.load(path)
        except (OSError, ValueError) as e:
            services().error.emit(tr("ap.loadError", path=str(path), error=str(e)))
            return False
        self.history = ap.History(data)
        self.path = Path(path)
        self.refresh()
        return True

    def load_model_file(self) -> None:
        target = ap.model_file(self.model(), self.model_path())
        if target is not None and target.is_file() and self.maybe_close(closing=False):
            self.load(target)

    def new_file(self) -> None:
        if self.maybe_close(closing=False):
            self.history, self.path = ap.History(), None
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
            services().error.emit(tr("ap.saveError", path=str(path), error=str(e)))
            return False
        self.path = Path(path)
        self.history.dirty = False
        self.refresh()
        services().notice.emit(tr("ap.saved", path=str(path)))
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path is not None else self.save_as()

    def save_as(self) -> bool:
        target = ap.model_file(self.model(), self.model_path())
        start = self.path or target or Path.home() / ap.DEFAULT_FILE
        path, _ = QFileDialog.getSaveFileName(self, tr("ap.saveAs"), str(start), FILTER)
        return self.write(Path(path)) if path else False

    def use_in_model(self) -> bool:
        """``AP: true`` and ``arquivoAP`` (relative to the model's folder) in the open model: one undo step."""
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
        changes = [(f"/configuracaoInicial/{k}", v) for k, v in (("AP", True), ("arquivoAP", name)) if cfg.get(k) != v]
        if changes and not tab.docs.set_values(changes):
            return False
        services().notice.emit(tr("ap.used", name=name))
        return True

    def retranslate(self) -> None:
        for key, b in self.buttons.items():
            b.setText(tr("ap." + key))
        self.buttons["useInModel"].setToolTip(tr("ap.useInModelTip"))
        self.undo_btn.setToolTip(tr("menu.undo"))
        self.redo_btn.setToolTip(tr("menu.redo"))
        self.sections_panel.set_title(tr("ap.sections"))
        self.edit_panel.set_title(tr("ap.edit"))
        self.table_panel.set_title(tr("ap.table"))
        self.checks_panel.set_title(tr("ap.checks"))
        self.note.setText(tr("ap.steadyOnly"))
        for sp in (self.split, self.middle):
            sp.refresh_labels()
        self.list.item(0).setText(tr("ap.general"))
        self.refresh()
