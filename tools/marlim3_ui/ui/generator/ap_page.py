"""Parametrização › AP: the parametric analysis input file (``leituraAP.json``), any of its sweeps.

Five panes:

* **Geral**: ``tipoAP``, ``vfp``, ``combinacao``, ``imprimePerfil`` and ``nthread``; a key the file does not
  have is in italics (the engine's default).
* **Seções** (below it): every sweep section of the schema (``IPR``, ``psep``, ``FonteLiquido`` …), checked
  when the file has it; the VFP tables (``tipoAP`` 1) need the ones marked *VFP*.
* **Edição**: the section chosen, one row per instance (the index column picks a model item by its position
  among the active ones), one column per sweep.
* **Tabela** (below Edição): every sweep of the file as a column, its values down the rows, edited
  in place; a header click shows its section in Edição.
* **Verificação**: the number of cases, the problems (schema, VFP rules, indexes the open model
  lacks) and the file as it will be written.

The file commands and the link to the model are in ``ap_file.py``, shared with the VFP tab (``vfp_page.py``),
which is for the VFP tables alone.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QListWidget, QListWidgetItem, QSpinBox, QWidget

from ...core import ap_input as ap
from ...core.i18n import tr
from ...core.model import finite
from ..live import Retranslatable
from ..services import services
from ..widgets import PaneSplitter, Panel, remember_panes
from .ap_file import APFilePage
from .ap_tables import SectionEditor

MAX_THREADS = 256
VFP_FORMATS = ("ap.vfp.cmg", "ap.vfp.eclipse", "ap.vfp.cmg2", "ap.vfp.eclipse2")  # vfp 0 to 3


class SettingsForm(Retranslatable, QWidget):
    """A form over keys of the file: ``add(key, widget)`` labels it with the key and the schema's description.
    A key the file does not have is in italics: what is shown is the engine's default."""

    def __init__(self, page: APFilePage):
        super().__init__()
        self.page = page
        self.form = QFormLayout(self)
        self.form.setContentsMargins(12, 8, 12, 12)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.labels: dict[str, QLabel] = {}
        self._filling = False

    def add(self, key: str, widget: QWidget) -> None:
        label = QLabel(key)
        label.setToolTip(str(self.page.schema.get("properties", {}).get(key, {}).get("description", "")))
        widget.setToolTip(label.toolTip())
        self.labels[key] = label
        self.form.addRow(label, widget)

    def value(self, data: dict[str, Any], key: str) -> Any:
        """The key in the file, else the engine's default."""
        return data.get(key, self.page.schema.get("properties", {}).get(key, {}).get("default"))

    def mark_defaults(self, data: dict[str, Any]) -> None:
        for key, label in self.labels.items():
            font = label.font()
            font.setItalic(key not in data)
            label.setFont(font)

    def write(self, key: str, value: Any) -> None:
        if not self._filling:
            self.page.change(lambda data: data.update({key: value}))


def shrinking(combo: QComboBox) -> QComboBox:
    """A combo as wide as its column, not as its longest choice (elided, whole in the list)."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(12)
    return combo


def format_combo(form: SettingsForm) -> QComboBox:
    """``vfp``: which simulator the tables are for."""
    combo = shrinking(QComboBox())
    for v in range(len(VFP_FORMATS)):
        combo.addItem("", v)
    combo.activated.connect(lambda _i: form.write("vfp", combo.currentData()))
    return combo


def threads_spin(form: SettingsForm) -> QSpinBox:
    spin = QSpinBox(minimum=1, maximum=MAX_THREADS)
    spin.valueChanged.connect(lambda v: form.write("nthread", v))
    return spin


def threads(value: Any) -> int:
    """``nthread`` of a file, within what the box takes (the file may hold anything)."""
    return min(max(int(value), 1), MAX_THREADS) if finite(value) else 1


class GeneralForm(SettingsForm):
    """tipoAP, vfp, combinacao, imprimePerfil, nthread."""

    def __init__(self, page: APPage):
        super().__init__(page)
        self.tipo = shrinking(QComboBox())
        for v in (0, 1):
            self.tipo.addItem("", v)
        self.tipo.activated.connect(lambda _i: self.write("tipoAP", self.tipo.currentData()))
        self.vfp = format_combo(self)
        self.combinacao, self.imprime = QCheckBox(), QCheckBox()
        self.combinacao.toggled.connect(lambda on: self.write("combinacao", on))
        self.imprime.toggled.connect(lambda on: self.write("imprimePerfil", on))
        self.nthread = threads_spin(self)
        for key, w in (("tipoAP", self.tipo), ("vfp", self.vfp), ("combinacao", self.combinacao),
                       ("imprimePerfil", self.imprime), ("nthread", self.nthread)):
            self.add(key, w)
        self.retranslate()

    def fill(self, data: dict[str, Any]) -> None:
        self._filling = True
        vfp = ap.is_vfp(data)
        self.tipo.setCurrentIndex(max(0, self.tipo.findData(self.value(data, "tipoAP"))))
        self.vfp.setCurrentIndex(max(0, self.vfp.findData(self.value(data, "vfp"))))
        self.vfp.setEnabled(vfp)
        self.combinacao.setChecked(self.value(data, "combinacao") is not False)
        self.combinacao.setEnabled(not vfp)  # VFP tables need every combination
        self.imprime.setChecked(self.value(data, "imprimePerfil") is not False)
        self.imprime.setEnabled(not vfp)  # ignored by VFP
        self.nthread.setValue(threads(self.value(data, "nthread")))
        self.mark_defaults(data)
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
        for i, key in enumerate(VFP_FORMATS):
            self.vfp.setItemText(i, tr(key))
        self.combinacao.setText(tr("ap.combinacao"))
        self.imprime.setText(tr("ap.imprimePerfil"))


class APPage(APFilePage):
    """The AP tab of Parametrização."""

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(docs, window, parent)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(lambda _r: self.show_current())
        self.list.itemChanged.connect(self._toggled)
        self.sweeps.sectionRequested.connect(self.select_section)
        self.general = GeneralForm(self)
        self.editor = SectionEditor(self)
        self.general_panel, self.sections_panel, self.edit_panel = Panel(""), Panel(""), Panel("")
        self.general_panel.body_layout.addWidget(self.general)
        self.sections_panel.body_layout.addWidget(self.list)
        self.edit_panel.body_layout.addWidget(self.editor)
        self.left = PaneSplitter(Qt.Orientation.Vertical)  # Geral over Seções
        self.left.add_pane("general", self.general_panel, 0)
        self.left.add_pane("sections", self.sections_panel, 1, scroll=False)
        self.middle = PaneSplitter(Qt.Orientation.Vertical)  # Edição over Tabela
        self.middle.add_pane("edit", self.edit_panel, 1, scroll=False)
        self.middle.add_pane("table", self.table_panel, 1, scroll=False)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.left)
        self.split.addWidget(self.middle)
        self.split.add_pane("checks", self.checks_panel, 2)
        self.split.setStretchFactor(1, 3)
        self.left.setMinimumWidth(240)
        self.left.setSizes([260, 460])
        self.split.setSizes([320, 660, 400])
        for splitter, key in ((self.left, "ap.left"), (self.middle, "ap.middle"), (self.split, "ap")):
            remember_panes(splitter, services().prefs, key)
        self._filling = False
        self._fill_list()
        self.start(self.split)
        self.list.setCurrentRow(0)

    def panes(self) -> list[tuple[PaneSplitter, str]]:
        return [(self.left, "general"), (self.left, "sections"), (self.middle, "edit"), (self.middle, "table"),
                (self.split, "checks")]

    def _fill_list(self) -> None:
        self._filling = True
        for s in self.sections:
            item = QListWidgetItem(s.key)
            item.setData(Qt.ItemDataRole.UserRole, s.key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setToolTip(s.description)
            self.list.addItem(item)
        self._filling = False

    def _toggled(self, item: QListWidgetItem) -> None:
        if self._filling:
            return
        s = next(x for x in self.sections if x.key == item.data(Qt.ItemDataRole.UserRole))
        if item.checkState() == Qt.CheckState.Checked:  # ticked again: the values it had come back
            first = {s.index_key: 0} if s.multiple and s.index_key else {}
            self.history.put_back(s.key, [first] if s.multiple else first)
        else:
            self.history.take_out(s.key)
        self.refresh()
        self.list.setCurrentItem(item)

    def show_current(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            key = item.data(Qt.ItemDataRole.UserRole)
            self.editor.show_section(next(s for s in self.sections if s.key == key), self.history.data)

    def select_section(self, key: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key:
                self.list.setCurrentRow(i)
                return

    def show_data(self) -> None:
        data = self.history.data
        self._filling = True
        vfp = ap.is_vfp(data)
        for i in range(self.list.count()):
            item = self.list.item(i)
            key = item.data(Qt.ItemDataRole.UserRole)
            item.setCheckState(Qt.CheckState.Checked if key in data else Qt.CheckState.Unchecked)
            mark = " · VFP" if vfp and key in ap.VFP_SWEEPS else ""
            n = len(data[key]) if isinstance(data.get(key), list) else 0
            item.setText(key + (f" ({n})" if n else "") + mark)
        self._filling = False
        self.general.fill(data)
        self.show_current()

    def retranslate(self) -> None:
        self.general_panel.set_title(tr("ap.general"))
        self.sections_panel.set_title(tr("ap.sections"))
        self.edit_panel.set_title(tr("ap.edit"))
        super().retranslate()
