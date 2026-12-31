"""Parametrização › VFP: the parametric analysis file as VFP tables (``tipoAP`` always 1).

Three panes:

* **Opções**: ``vfp`` (which simulator the tables are for, and the files the engine writes), ``nthread``,
  the artificial lift quantity (none, the gas-lift rate of a ``FonteGas`` or the frequency of a ``BCS``), and
  which source of the model each one varies.
* **Tabela**: what the tables vary, a column each: liquid rate, separator pressure, GOR, BSW and the lift
  quantity. A sweep the file has besides these comes after them; Verificação says the tables have no axis for it.
* **Verificação**: the number of cases, what is missing and the file as it will be written.

A file opened here that builds no VFP table becomes one (``tipoAP`` 1, every combination), unsaved until the
user saves it. The other sweeps of the engine are in the AP tab.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from ...core import ap_input as ap
from ...core.i18n import tr
from ..services import services
from ..widgets import PaneSplitter, Panel, remember_panes
from .ap_file import APFilePage
from .ap_page import VFP_FORMATS, SettingsForm, format_combo, shrinking, threads, threads_spin
from .ap_tables import SweepTable

UNTIED = 10  # indexes offered while no model says how many items there are


class VFPOptions(SettingsForm):
    """vfp, nthread, the artificial lift quantity and the sources the tables vary."""

    def __init__(self, page: VFPPage):
        super().__init__(page)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)  # each name above its field
        self.vfp, self.nthread = format_combo(self), threads_spin(self)
        self.add("vfp", self.vfp)
        self.files = QLabel(objectName="muted", wordWrap=True)
        self.form.addRow(self.files)
        self.add("nthread", self.nthread)
        self.lift = shrinking(QComboBox())
        for key in (None, *ap.VFP_LIFT):
            self.lift.addItem("", key)
        self.lift.activated.connect(lambda _i: self.choose_lift(self.lift.currentData()))
        self.lift_label = QLabel()
        self.form.addRow(self.lift_label, self.lift)
        self.lift_source, self.lift_source_label = shrinking(QComboBox()), QLabel()
        self.form.addRow(self.lift_source_label, self.lift_source)
        self.liquid, self.liquid_label = shrinking(QComboBox()), QLabel()
        self.form.addRow(self.liquid_label, self.liquid)
        self.liquid.activated.connect(lambda _i: self.choose_source("FonteLiquido", self.liquid.currentData()))
        self.lift_source.activated.connect(
            lambda _i: self.choose_source(self.lift.currentData(), self.lift_source.currentData()))
        self.retranslate()

    def section(self, key: str) -> ap.Section:
        return next(s for s in self.page.sections if s.key == key)

    # ---- the file -> the form

    def fill(self, data: dict[str, Any]) -> None:
        self._filling = True
        vfp = self.value(data, "vfp")
        self.vfp.setCurrentIndex(max(0, self.vfp.findData(vfp)))
        bottom, outlet = ap.VFP_FILES.get(self.vfp.currentData(), ("", ""))
        self.files.setText(tr("vfp.files", bottom=bottom, outlet=outlet))
        self.nthread.setValue(threads(self.value(data, "nthread")))
        lift = ap.lift_of(data)
        self.lift.setCurrentIndex(max(0, self.lift.findData(lift)))
        self._sources(self.liquid, "FonteLiquido", data)
        for w in (self.lift_source, self.lift_source_label):
            w.setVisible(lift is not None)
        if lift is not None:
            self.lift_source_label.setText(tr("vfp.source." + lift))
            self._sources(self.lift_source, lift, data)
        self.mark_defaults(data)
        self._filling = False

    def _sources(self, combo: QComboBox, key: str, data: dict[str, Any]) -> None:
        """The items of the model the section may point to, by position among the active ones."""
        section, model = self.section(key), self.page.model()
        first: Any = next(iter(data.get(key) or []), {})
        index = first.get(section.index_key, 0) if isinstance(first, dict) else 0
        index = index if isinstance(index, int) and index >= 0 else 0
        items = ap.active_items(model, ap.MODEL_LISTS[key]) if model is not None else []
        count = max(len(items) if model is not None else UNTIED, index + 1)
        combo.clear()
        for i in range(count):
            name = ap.item_label(items[i]) if i < len(items) else ""
            combo.addItem(f"{i} · {name}" if name else str(i), i)
        combo.setCurrentIndex(index)
        combo.setToolTip(tr("ap.objectTip", list=ap.MODEL_LISTS[key]))

    # ---- the form -> the file

    def choose_lift(self, key: str | None) -> None:
        """``key`` is the only artificial lift quantity of the file (None: there is none); the values of the one
        left are kept for when it is chosen again."""
        page = self.page
        for other in ap.VFP_LIFT:
            if other != key:
                page.history.take_out(other)
        if key is not None:
            page.history.put_back(key, [{self.section(key).index_key: 0}])
        page.refresh()

    def choose_source(self, key: str, index: int) -> None:
        index_key = self.section(key).index_key

        def apply(data: dict[str, Any]) -> None:
            items = data.setdefault(key, [])
            if not items:
                items.append({})
            items[0] = {index_key: index} | {k: v for k, v in items[0].items() if k != index_key}

        self.page.change(apply)

    def retranslate(self) -> None:
        for i, key in enumerate(VFP_FORMATS):
            self.vfp.setItemText(i, tr(key))
        for i, key in enumerate(("vfp.lift.none", *(f"vfp.lift.{k}" for k in ap.VFP_LIFT))):
            self.lift.setItemText(i, tr(key))
        self.lift_label.setText(tr("vfp.lift"))
        self.liquid_label.setText(tr("vfp.source.FonteLiquido"))


class VFPTable(SweepTable):
    """What the tables vary, a column each, there from the start; then any other sweep of the file."""

    def series(self, data: dict[str, Any]) -> list[tuple[str, list[Any]]]:
        return ap.vfp_series(data, self.page.sections)

    def label(self, pointer: str, data: dict[str, Any]) -> str:
        own = {**ap.VFP_SWEEPS, **ap.VFP_LIFT}
        tokens = pointer.strip("/").split("/")
        if own.get(tokens[0]) == tokens[-1] and tokens[1:-1] in ([], ["0"]):
            return tr("vfp.col." + tokens[0])
        return super().label(pointer, data)

    def tip(self, pointer: str, count: int) -> str:
        return tr("vfp.sweepTip", pointer=pointer, n=count)

    def emptied(self, data: dict[str, Any], section: ap.Section) -> None:
        """A sweep the tables have no axis for goes with its section: nothing here would remove it."""
        if section.key not in ap.VFP_SWEEPS and section.key not in ap.VFP_LIFT:
            ap.drop_empty(data, section)


class VFPPage(APFilePage):
    """The VFP tab of Parametrização."""

    VFP = True
    TABLE = VFPTable

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(docs, window, parent)
        self.options = VFPOptions(self)
        self.options_panel = Panel("")
        self.options_panel.body_layout.addWidget(self.options)
        self.options_panel.body_layout.addStretch(1)
        self.options_panel.setMinimumWidth(240)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        foot = QVBoxLayout()
        foot.setContentsMargins(12, 8, 12, 12)
        foot.addWidget(self.hint)
        self.table_panel.body_layout.addLayout(foot)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("options", self.options_panel, 0)
        self.split.add_pane("table", self.table_panel, 3)
        self.split.add_pane("checks", self.checks_panel, 2)
        self.split.setSizes([320, 660, 400])
        remember_panes(self.split, services().prefs, "vfp")
        self.start(self.split)

    def panes(self) -> list[tuple[PaneSplitter, str]]:
        return [(self.split, "options"), (self.split, "table"), (self.split, "checks")]

    def show_data(self) -> None:
        self.options.fill(self.history.data)

    def retranslate(self) -> None:
        self.options_panel.set_title(tr("vfp.options"))
        self.hint.setText(tr("ap.seriesHint"))
        super().retranslate()
