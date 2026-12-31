"""``DecimalBox``: a number box that reads ``1.5`` and ``1,5`` alike, whatever the system's language;
``NumberField``: one with its unit, committed on Enter or focus out."""

from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QWidget

from ..style import TABULAR


class DecimalBox(QDoubleSpinBox):
    """A box takes one number, so its comma can only be the decimals: it becomes a dot as it is typed. Qt's own
    box follows the system's language, and in Portuguese it read ``1.5`` as 15."""

    def __init__(self, parent: QWidget | None = None, **properties):
        super().__init__(parent, **properties)
        self.setLocale(QLocale.c())
        self.setGroupSeparatorShown(False)

    def validate(self, text: str, pos: int):
        return super().validate(text.replace(",", "."), pos)

    def valueFromText(self, text: str) -> float:  # noqa: N802 - Qt API
        return super().valueFromText(text.replace(",", "."))


class NumberField(DecimalBox):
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
        self.setProperty(TABULAR, True)
        self.set_unit(unit)

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.setSuffix(f" {unit}" if unit else "")
