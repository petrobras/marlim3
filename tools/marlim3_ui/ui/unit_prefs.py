"""The units shown (``core.unit_system``): kept in the preferences, chosen in Preferências › Unidades.

``load(prefs)`` makes the saved system current (at start); ``choose(prefs, system)`` saves it, makes it current
and tells every widget (``live.broadcast_units``). ``UnitsCard`` is the section's form: the preset and, per
quantity, the unit shown (*From the preset* keeps the preset's).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..app import preferences as pref
from ..core import unit_system as us
from ..core import units
from ..core.i18n import tr
from .live import Retranslatable, broadcast_units

PRESET_KEYS = (us.ENGINE, us.SI, us.FIELD)


def read(prefs) -> us.UnitSystem:
    preset = prefs.get(pref.UNIT_SYSTEM) if prefs is not None else us.ENGINE
    overrides: dict[str, str] = {}
    for item in (prefs.get(pref.UNIT_OVERRIDES) if prefs is not None else ()) or ():
        quantity, _, unit = str(item).partition("=")
        if quantity in us.QUANTITIES and units.family(unit) == us.QUANTITIES[quantity]:
            overrides[quantity] = unit
    return us.UnitSystem(preset if preset in PRESET_KEYS else us.ENGINE, overrides)


def load(prefs) -> us.UnitSystem:
    """Make the saved system current (no broadcast: the widgets are being built)."""
    system = read(prefs)
    us.set_current(system)
    return system


def choose(prefs, system: us.UnitSystem) -> None:
    if prefs is not None:
        prefs.set(pref.UNIT_SYSTEM, system.preset)
        prefs.set(pref.UNIT_OVERRIDES, [f"{q}={u}" for q, u in system.overrides.items()])
    us.set_current(system)
    broadcast_units()


class UnitsCard(Retranslatable, QWidget):
    """The preset, then one row per quantity: its unit (the preset's, or one chosen)."""

    def __init__(self, prefs, parent: QWidget | None = None):
        super().__init__(parent)
        self.prefs = prefs
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset_label = QLabel()
        form.addRow(self.preset_label, self.preset)
        lay.addLayout(form)
        self.note = QLabel(objectName="muted", wordWrap=True)
        lay.addWidget(self.note)
        self.table = QTableWidget(len(us.QUANTITIES), 2)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(360)
        self.combos: dict[str, QComboBox] = {}
        for row, quantity in enumerate(us.QUANTITIES):
            combo = QComboBox()
            self.combos[quantity] = combo
            self.table.setCellWidget(row, 1, combo)
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, 0, item)
            combo.currentIndexChanged.connect(lambda _i: self._changed())
        lay.addWidget(self.table, 1)
        self.preset.currentIndexChanged.connect(lambda _i: self._changed())
        self.retranslate()

    def system(self) -> us.UnitSystem:
        overrides = {q: c.currentData() for q, c in self.combos.items() if c.currentData()}
        return us.UnitSystem(self.preset.currentData() or us.ENGINE, overrides)

    def _changed(self) -> None:
        choose(self.prefs, self.system())
        self._fill_units()  # "From the preset" names the new preset's unit

    def _fill_units(self) -> None:
        system = read(self.prefs)
        for quantity, combo in self.combos.items():
            combo.blockSignals(True)
            combo.clear()
            preset_unit = us.PRESETS[system.preset].get(quantity)
            combo.addItem(tr("units.fromPreset", unit=units.label(preset_unit)) if preset_unit
                          else tr("units.asEngine"), "")
            for unit in units.FAMILIES[us.QUANTITIES[quantity]]:
                combo.addItem(units.label(unit), unit)
            combo.setCurrentIndex(max(0, combo.findData(system.overrides.get(quantity, ""))))
            combo.blockSignals(False)

    def retranslate(self) -> None:
        system = read(self.prefs)
        self.preset_label.setText(tr("units.preset"))
        self.preset.blockSignals(True)
        self.preset.clear()
        for key in PRESET_KEYS:
            self.preset.addItem(tr("units.preset." + key), key)
        self.preset.setCurrentIndex(max(0, self.preset.findData(system.preset)))
        self.preset.blockSignals(False)
        self.note.setText(tr("units.note"))
        self.table.setHorizontalHeaderLabels([tr("units.quantity"), tr("units.unit")])
        for row, quantity in enumerate(us.QUANTITIES):
            item = self.table.item(row, 0)
            if item is not None:
                item.setText(tr("units.q." + quantity))
            self.combos[quantity].setAccessibleName(tr("units.q." + quantity))
        self._fill_units()


__all__ = ["UnitsCard", "choose", "load", "read"]
