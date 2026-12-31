"""The controls of the 3D view: a slider for a ratio of its scales, and the bar that plays the simulation."""

from __future__ import annotations

import math
from collections.abc import Callable
from time import perf_counter

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from ...app import preferences as pref
from ...app.preferences import Preferences
from ...core import results_service as rs
from ...core.flow_scene import round_ratio
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable
from ..time_unit import TimeLabel, TimeUnitBox
from ..widgets import ElidingComboBox, icon_button

STEPS = 1000  # of a ratio slider, from its lowest to its highest value
HOLD = 14  # steps: nearer than this, the slider takes the value chosen for the scene, or 1
SPEEDS = (1, 10, 60, 600, 3600, 36000)  # seconds of the simulation per second
WHOLE_RUN = 20.0  # seconds the whole simulation takes to play at the automatic speed
TICK_MS = 33


class RatioSlider(QWidget):
    """A ratio on a logarithmic slider, with its value above it and a button back to the value chosen for the scene
    (``natural``), which the slider holds on to when it passes near. A value chosen by the user stays when the limits
    change, as far as it fits them, and comes back when it fits again."""

    changed = Signal()  # by the user

    def __init__(self, text: Callable[[float], str], parent: QWidget | None = None):
        super().__init__(parent)
        self.text = text
        self.low, self.high, self.natural = 0.1, 10.0, 1.0
        self.asked: float | None = None  # by the user; None: the natural one
        self.title = QLabel(objectName="muted")
        self.shown = QLabel()
        self.reset = icon_button("reset", size=14)
        self.reset.clicked.connect(self.to_natural)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, STEPS)
        self.slider.setPageStep(STEPS // 20)
        self.slider.setSingleStep(STEPS // 100)
        self.slider.valueChanged.connect(self._moved)
        self.title.setBuddy(self.slider)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.shown)
        head.addWidget(self.reset)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(head)
        lay.addWidget(self.slider)
        self._show()

    @property
    def value(self) -> float:
        return self.natural if self.asked is None else min(max(self.asked, self.low), self.high)

    @property
    def is_natural(self) -> bool:
        return self.asked is None

    def set_range(self, limits: tuple[float, float], natural: float) -> None:
        """Another scene, or another ratio of the other slider."""
        (self.low, self.high), self.natural = limits, natural
        self._show()

    def to_natural(self) -> None:
        if self.asked is not None:
            self.asked = None
            self._show()
            self.changed.emit()

    def _position(self, value: float) -> int:
        return round(STEPS * math.log(value / self.low) / math.log(self.high / self.low))

    def _moved(self, position: int) -> None:
        value = round_ratio(self.low * (self.high / self.low) ** (position / STEPS))
        for held in (self.natural, 1.0):
            if self.low <= held <= self.high and abs(position - self._position(held)) <= HOLD:
                value = held
                break
        if value != self.value:
            self.asked = value if value != self.natural else None
            self._show(slider=False)  # the handle stays under the pointer
            self.changed.emit()

    def _show(self, slider: bool = True) -> None:
        self.shown.setText(self.text(self.value))
        self.reset.setEnabled(not self.is_natural)
        self.slider.setAccessibleDescription(self.shown.text())
        if slider:
            self.slider.blockSignals(True)
            self.slider.setValue(self._position(self.value))
            self.slider.blockSignals(False)

    def set_texts(self, title: str, tip: str) -> None:
        self.title.setText(title)
        self.slider.setAccessibleName(title)
        for w in (self.title, self.slider, self.shown):
            w.setToolTip(tip)
        self.reset.setToolTip(tr("results.scene.automatic"))
        self.reset.setAccessibleName(f"{title}: {tr('results.scene.automatic')}")
        self._show()


class TimeBar(Retranslatable, QWidget):
    """The instant shown: a slider over the recorded ones, and a button that plays them at a speed. Playing shows
    what was recorded, the last instant up to the time reached: nothing is interpolated. A steady state has one
    instant only, and no bar."""

    moved = Signal()

    def __init__(self, prefs: Preferences, parent: QWidget | None = None):
        super().__init__(parent)
        self.prefs = prefs
        self.times: list[float] = []
        self.playing = False
        self.reached = 0.0  # s of the simulation, while it plays
        self.clock = 0.0
        self.play_btn = icon_button("run", size=16)
        self.play_btn.clicked.connect(self.toggle)
        self.title = QLabel(objectName="muted")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self._slid)
        self.shown = TimeLabel()
        self.speed = ElidingComboBox(self, chars=9)
        self.speed.addItem("", 0)
        for s in SPEEDS:
            self.speed.addItem(f"{s}×", s)
        self.speed.setCurrentIndex(max(0, self.speed.findData(prefs.get(pref.RESULTS_3D_SPEED))))
        self.speed.currentIndexChanged.connect(
            lambda _i: prefs.set(pref.RESULTS_3D_SPEED, self.speed.currentData()))
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 8, 4)
        for w in (self.play_btn, self.title):
            row.addWidget(w)
        row.addWidget(self.slider, 1)
        row.addWidget(self.shown)
        row.addWidget(TimeUnitBox(self))
        row.addWidget(self.speed)
        self.timer = QTimer(self, interval=TICK_MS)
        self.timer.timeout.connect(self._advance)
        self.retranslate()

    @property
    def time(self) -> float | None:
        return self.times[self.slider.value()] if self.times else None

    def set_times(self, times: list[float]) -> None:
        """The instants of a run, keeping the one shown (or the nearest to it)."""
        nearest = rs.nearest_instant(times, self.time) if self.time is not None else None
        self.times = times
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(times) - 1))
        self.slider.setValue(times.index(nearest) if nearest is not None else 0)
        self.slider.blockSignals(False)
        self.setVisible(len(times) > 1)
        if len(times) < 2:
            self.play(False)
        self._show()

    def factor(self) -> float:
        """Seconds of the simulation per second of playback."""
        chosen = self.speed.currentData() or 0
        if chosen or len(self.times) < 2:
            return float(chosen or 1)
        return (self.times[-1] - self.times[0]) / WHOLE_RUN

    def toggle(self) -> None:
        self.play(not self.playing)

    def play(self, on: bool) -> None:
        on = on and len(self.times) > 1
        if on and self.slider.value() == self.slider.maximum():
            self.slider.setValue(0)  # from the start again
        self.playing = on
        if on:
            self.reached, self.clock = self.time or 0.0, perf_counter()
            self.timer.start()
        else:
            self.timer.stop()
        self._show()

    def _advance(self) -> None:
        if not self.isVisible():  # another page or view is shown
            self.play(False)
            return
        now = perf_counter()
        self.reached += (now - self.clock) * self.factor()
        self.clock = now
        reached, i = self.reached, self.slider.value()
        while i + 1 < len(self.times) and self.times[i + 1] <= reached:
            i += 1
        if i != self.slider.value():
            self.slider.setValue(i)
            self.reached = reached  # ``_slid`` takes the slider's instant: it was not moved by hand
        if i == self.slider.maximum():
            self.play(False)

    def _slid(self, _i: int) -> None:
        self.reached = self.time or 0.0
        self._show()
        self.moved.emit()

    def _show(self) -> None:
        self.shown.show_time(self.time)
        name = tr("results.scene.pause" if self.playing else "results.scene.play")
        self.play_btn.setIcon(icons.icon("pause" if self.playing else "run", "muted", active="text"))
        self.play_btn.setToolTip(name)
        self.play_btn.setAccessibleName(name)

    def retranslate(self) -> None:
        self.title.setText(tr("results.time"))
        self.slider.setAccessibleName(tr("results.time"))
        self.speed.setItemText(0, tr("results.scene.speed.auto"))
        self.speed.setItemData(0, tr("results.scene.speed.auto.tip", seconds=round(WHOLE_RUN)),
                               Qt.ItemDataRole.ToolTipRole)
        self.speed.setAccessibleName(tr("results.scene.speed"))
        self.speed.setToolTip(tr("results.scene.speed.tip"))
        self._show()
