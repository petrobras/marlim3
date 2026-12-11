"""``NumberField``: a number with its unit, in the user's locale, committed on Enter or focus out."""

from __future__ import annotations

from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QWidget

from ..style import TABULAR


class NumberField(QDoubleSpinBox):
    """``value()`` is a float; ``unit`` shows after the number (``"bar"``, ``"°C"``) and never in the value."""

    def __init__(self, unit: str = "", decimals: int = 2, minimum: float = -1e12, maximum: float = 1e12,
                 step: float = 1.0, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("numberField")
        self.setDecimals(decimals)
        self.setRange(minimum, maximum)
        self.setSingleStep(step)
        self.setKeyboardTracking(False)  # valueChanged once the number is complete
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self.setGroupSeparatorShown(False)
        self.setProperty(TABULAR, True)
        self.set_unit(unit)

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.setSuffix(f" {unit}" if unit else "")
