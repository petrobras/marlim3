"""The unit of the instants of Resultados: seconds, minutes, hours or days.

One choice for every view: the unit beside a time slider (``TimeUnitBox``), and the instants written with
``time_text`` or in a ``TimeLabel`` follow it. Until one is chosen it is that of Preferências › Unidades. The files, the
model and the sliders stay in seconds: only what is written changes. ``rest`` is the unit of a view until one is
chosen, when that of Preferências is the second: hours in Resfriamento, whose times are long.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QWidget

from ..app import preferences as pref
from ..app.services import services
from ..core import unit_system as us
from ..core import units
from ..core.i18n import tr
from .live import Retranslatable, UnitAware, broadcast_units
from .widgets import ElidingComboBox

UNITS = tuple(units.choices("s"))
DECIMALS = {"s": 1, "min": 2, "h": 3, "d": 4}  # enough to tell instants a few seconds apart


def time_unit(rest: str = "s") -> str:
    chosen = services().prefs.get(pref.RESULTS_TIME_UNIT)
    if chosen in UNITS:
        return chosen
    used = us.current().display_unit("s") or "s"
    return rest if used == "s" else used


def in_unit(seconds: float, rest: str = "s") -> float:
    return seconds / units.transform(time_unit(rest), "s")[0]


def in_seconds(value: float, rest: str = "s") -> float:
    return float(us.tidy(value * units.transform(time_unit(rest), "s")[0]))


def time_text(seconds: float, whole: bool = False, signed: bool = False, rest: str = "s") -> str:
    """``12.5 h``. ``whole``: without the zeros at the end, for a list; else with the same decimals for every instant, so
    that the text does not dance while the slider moves."""
    unit = time_unit(rest)
    value = in_unit(seconds, rest)
    text = f"{us.tidy(round(value, DECIMALS[unit]))}" if whole and not signed else (
        f"{value:{'+' if signed else ''}.{DECIMALS[unit]}f}")
    return f"{text} {unit}"


class TimeLabel(UnitAware, QLabel):
    """An instant, in the unit chosen."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumWidth(80)
        self.seconds: float | None = None

    def show_time(self, seconds: float | None) -> None:
        self.seconds = seconds
        self.setText("" if seconds is None else time_text(seconds))

    def apply_units(self) -> None:
        self.show_time(self.seconds)


class TimeUnitBox(UnitAware, Retranslatable, ElidingComboBox):
    """The choice of the unit, beside a time slider."""

    def __init__(self, parent: QWidget | None = None, rest: str = "s"):
        super().__init__(parent, chars=3)
        self.rest = rest
        for unit in UNITS:
            self.addItem(unit, unit)
        self.apply_units()
        self.activated.connect(self._chosen)
        self.retranslate()

    def _chosen(self, _i: int) -> None:
        services().prefs.set(pref.RESULTS_TIME_UNIT, self.currentData())
        broadcast_units()  # this box in the other views too

    def choose(self, unit: str) -> None:
        self.setCurrentIndex(self.findData(unit))
        self._chosen(0)

    def apply_units(self) -> None:
        self.setCurrentIndex(self.findData(time_unit(self.rest)))

    def _update_tip(self) -> None:
        self.setToolTip(tr("results.timeUnit.tip"))  # never elided

    def retranslate(self) -> None:
        self.setAccessibleName(tr("results.timeUnit"))
        self._update_tip()
