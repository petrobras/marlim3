"""Resultados › Resfriamento: the time from the well shut in until hydrates can form (``core.cooldown``).

The time in large, where it happens and in what conditions, and the map of the line over the shutdown: length across,
time up, coloured by what each section is. The choices (the shut-in, the hydrate curve, the holdup from which a section
counts, the margin) are beside it; a change only works the numbers out again, the files were read.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..app import preferences as pref
from ..app.services import services
from ..core import cooldown as cd
from ..core import results_service as rs
from ..core import unit_system as us
from ..core import units
from ..core.case_model import CaseModel, ModelStore, read_model
from ..core.i18n import tr
from . import icons, tasks
from .calculated import DIFFERENCE, fill_hydrates
from .charts import MultiAxisPlot
from .components.number_field import DecimalBox
from .design.flow import COOLDOWN
from .edit.steady_view import model_of, write
from .live import Retranslatable, Themed, UnitAware
from .plotting import save_image_dialog
from .results_page import ResultsWorkspace
from .results_parts import Message, dot, no_instants
from .theme import tokens
from .time_unit import TimeUnitBox, in_seconds, in_unit, time_text, time_unit
from .widgets import ElidingComboBox, FlowLayout, Panel, PaneSplitter, alive, plain, remember_panes

LINE = "production"
OTHER = -1  # another instant than those of the valves
STATES = {cd.INSIDE: "inside", cd.POCKET: "pocket", cd.IGNORED: "ignored", cd.WET: "wet", cd.DRY: "dry"}


@dataclass(frozen=True)
class Found:
    """A case, as this view reads it."""

    case: rs.CaseFolder
    model: CaseModel
    closings: tuple[cd.Closing, ...]
    history: cd.History | None
    problem: str = ""  # why there is no history


def read_case(store: rs.ProfileStore, models: ModelStore, case: rs.CaseFolder) -> Found:
    """The model and every profile of ``case`` (in a worker)."""
    profiles = store.profiles(case, LINE)
    model = models.get(case)
    doc = read_model(model.path)
    if case.joined and doc is not None:  # its line goes on in another branch: no choke at its end
        doc = {k: v for k, v in doc.items() if k != "chokeSup"}
    closings = tuple(cd.closings(doc))
    if not profiles.times:
        return Found(case, model, closings, None, no_instants({LINE: [(case, profiles)]}))
    try:
        history = cd.history(profiles.times, lambda t: store.get(case, profiles.where[t], t))
    except cd.NoColumns as e:
        return Found(case, model, closings, None, tr("cooldown.noColumns", names=str(e)))
    return Found(case, model, closings, history)


HOURS = "h"  # the unit of time here until one is chosen


def duration(seconds: float) -> str:
    """In the unit chosen for the instants; in hours, a short one is told in minutes: ``8.3 h``, ``42 min``."""
    unit = time_unit(HOURS)
    if unit != HOURS:
        return f"{in_unit(seconds, HOURS):.{2 if unit == 'd' else 0}f} {unit}"
    return f"{seconds / 3600:.1f} h" if seconds >= 3570 else f"{seconds / 60:.0f} min"


def axis_unit() -> tuple[str, float]:
    """The unit of the time of the map, and its seconds."""
    unit = time_unit(HOURS)
    return unit, units.transform(unit, "s")[0]


def closing_name(closing: cd.Closing) -> str:
    name = tr(f"equip.{closing.key}")
    if closing.key == "valvula" and closing.position is not None:
        name += " " + us.measure(closing.position, "m", "length", 0)
    return tr("cooldown.start.valve", valve=name, time=time_text(closing.start, whole=True, rest=HOURS))


class CooldownMap(MultiAxisPlot):
    """The line across and the time up, and in words what is under the pointer."""

    def __init__(self) -> None:
        super().__init__(legend_top=True, export_name="resfriamento", units_key="CooldownView")
        self.history: cd.History | None = None
        self.result: cd.Cooldown | None = None
        self.states: np.ndarray | None = None
        self.readout = plain(QLabel(objectName="muted"))
        self.scene().sigMouseMoved.connect(self._moved)

    def show_result(self, history: cd.History | None, result: cd.Cooldown | None) -> None:
        self.history, self.result = history, result
        self.states = cd.picture(history, result) if history is not None and result is not None else None
        self.draw()

    def draw(self) -> None:
        self.reset(tr("cooldown.axis.length"), "m")
        self.readout.setText("")
        h, c = self.history, self.result
        if h is None or c is None or self.states is None:
            self.finish()
            return
        colors = np.array([QColor(x).getRgb() for x in COOLDOWN], dtype=np.uint8)
        image = pg.ImageItem(colors[self.states], axisOrder="row-major", levels=(0, 255))
        unit, one = axis_unit()
        image.setRect(QRectF(h.edges[0], 0.0, h.edges[-1] - h.edges[0], c.until / one))
        image.setZValue(-10)
        box = self.getPlotItem().getViewBox()
        box.setDefaultPadding(0.0)
        self.getPlotItem().addItem(image)
        for entry, key, symbol in ((c.wet, "cooldown.mark.wet", "d"), (c.first, "cooldown.mark.first", "o")):
            if entry is None or (entry is c.wet and entry == c.first):
                continue
            at = entry.after / one
            if entry is c.first:
                for color, width in ((tokens().surface, 4), (tokens().text, 1.5)):  # edged, to be seen over any colour
                    self.getPlotItem().addItem(pg.InfiniteLine(
                        at, angle=0, pen=pg.mkPen(color, width=width, style=Qt.PenStyle.DashLine)))
            point = self.add_curve([entry.length], [at], "", tr(key), tokens().text, "none", symbol)
            point.setSymbolBrush(pg.mkBrush(tokens().surface))
            point.setSymbolSize(11)
        self.getAxis("left").setLabel(tr("cooldown.axis.time", unit=unit))  # adding a curve names the axis after its unit
        self.finish()

    def apply_units(self) -> None:
        super().apply_units()
        self.draw()

    def apply_theme(self) -> None:
        super().apply_theme()
        if hasattr(self, "states"):
            self.draw()

    def _moved(self, pos: QPointF) -> None:
        box = self.getPlotItem().getViewBox()
        found = None
        if self.history is not None and self.result is not None and box.sceneBoundingRect().contains(pos):
            p = box.mapSceneToView(pos)
            found = cd.reading(self.history, self.result, p.y() * axis_unit()[1], p.x())
        self.readout.setText(self.words(found) if found is not None else "")

    def words(self, r: cd.Reading) -> str:
        where = us.measure(r.length, "m", "length", 0)
        if r.elevation is not None:
            where += " (" + tr("cooldown.elevation", value=us.measure(r.elevation, "m", "length", 0)) + ")"
        return " · ".join((
            where, duration(r.after), us.measure(r.pressure, "kgf/cm2", "", 1), us.measure(r.temperature, "C", "", 1),
            tr("cooldown.holdup.value", value=f"{r.holdup:.2f}"),
            tr("cooldown.in" if r.inside >= 0 else "cooldown.out", value=us.measure(abs(r.inside), "C", DIFFERENCE, 1))))


class StateLegend(Retranslatable, Themed, QWidget):
    """What each colour of the map is."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: dict[int, tuple[QLabel, QLabel]] = {}
        lay = FlowLayout(self)
        lay.setContentsMargins(8, 0, 8, 4)
        for state in STATES:
            mark, text = self.rows[state] = QLabel(), QLabel(objectName="muted")
            cell = QWidget()
            row = QHBoxLayout(cell)
            row.setContentsMargins(0, 0, 12, 0)
            row.setSpacing(6)
            row.addWidget(mark)
            row.addWidget(text)
            lay.addWidget(cell)
        self.apply_theme()
        self.retranslate()

    def apply_theme(self) -> None:
        for state, (mark, _text) in self.rows.items():
            mark.setPixmap(dot(COOLDOWN[state]).pixmap(12, 12))

    def retranslate(self) -> None:
        for state, (_mark, text) in self.rows.items():
            text.setText(tr(f"cooldown.state.{STATES[state]}"))
            text.setToolTip(tr(f"cooldown.state.{STATES[state]}.tip"))


class CooldownView(UnitAware, Retranslatable, QWidget):
    def __init__(self, page: ResultsWorkspace):
        super().__init__()
        self.page = page
        self._load = 0
        self.found: Found | None = None
        self.result: cd.Cooldown | None = None
        prefs = services().prefs
        self.status = Message(self, objectName="muted")
        self.answer = plain(QLabel(objectName="emptyTitle"))
        self.first, self.wet, self.notes = (Message(self) for _ in range(3))
        self.notes.setObjectName("muted")
        for label in (self.status, self.answer, self.first, self.wet, self.notes):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.map = CooldownMap()
        self.legend = StateLegend()
        main = Panel("")
        main.header.hide()
        body = main.body_layout
        body.setContentsMargins(0, 6, 0, 0)
        top = QVBoxLayout()
        top.setContentsMargins(12, 4, 12, 8)
        top.setSpacing(4)
        for label in (self.answer, self.first, self.wet, self.notes):
            top.addWidget(label)
        body.addLayout(top)
        body.addWidget(self.map, 1)
        reading = QHBoxLayout()
        reading.setContentsMargins(8, 0, 8, 0)
        reading.addWidget(self.map.readout)
        body.addLayout(reading)
        body.addWidget(self.legend)
        self.controls_panel = Panel(tr("results.controls"))
        self.controls_panel.setMinimumWidth(260)
        self._controls(prefs)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(main)
        self.split.add_pane("controls", self.controls_panel, 0, scroll=True)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([900, 290])
        remember_panes(self.split, prefs, f"results.{type(self).__name__}.split")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.status)
        lay.addWidget(self.split, 1)
        self.retranslate()
        self.apply_units()

    def _controls(self, prefs: pref.Preferences) -> None:
        self.cases, self.start, self.hydrate = (ElidingComboBox(self) for _ in range(3))
        self.instant, self.holdup, self.margin = (DecimalBox(self) for _ in range(3))
        self.instant.setRange(0, 1e10)
        self.other = 0.0  # what ``instant`` holds, in s: its box rounds it in the unit chosen
        self.unit = TimeUnitBox(self, HOURS)
        self.holdup.setRange(0.0, 1.0)
        self.holdup.setSingleStep(0.05)
        self.holdup.setValue(prefs.get(pref.RESULTS_COOLDOWN_HOLDUP))
        self.margin.setDecimals(1)
        for box in (self.instant, self.holdup, self.margin):
            box.setKeyboardTracking(False)
        for wide in (self.cases, self.start, self.hydrate, self.instant, self.holdup, self.margin, self.unit):
            wide.setSizePolicy(QSizePolicy.Policy.Expanding, wide.sizePolicy().verticalPolicy())
        self.cases.currentIndexChanged.connect(lambda _i: self._read())
        self.start.currentIndexChanged.connect(lambda _i: self._start_chosen())
        self.instant.valueChanged.connect(self._instant_typed)
        self.hydrate.currentIndexChanged.connect(self._hydrate_chosen)
        self.holdup.valueChanged.connect(self._holdup_typed)
        self.margin.valueChanged.connect(self._margin_typed)
        self.rows = {"results.scene.case": self.cases, "cooldown.start": self.start, "cooldown.instant": self.instant,
                     "results.pt.hydrate": self.hydrate, "cooldown.holdup": self.holdup, "cooldown.margin": self.margin,
                     "results.timeUnit": self.unit}
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.form.setVerticalSpacing(8)
        self.labels: dict[str, QLabel] = {}
        for key, field in self.rows.items():
            label = self.labels[key] = QLabel(objectName="muted")
            label.setBuddy(field)
            self.form.addRow(label, field)
        self.add_btn = QPushButton(icons.icon("add"), "")
        self.add_btn.clicked.connect(self.add_profiles)
        self.image_btn = QPushButton(icons.icon("image"), "")
        self.image_btn.clicked.connect(lambda: save_image_dialog(self, self.map.getPlotItem(), "resfriamento.png"))
        self.hint = QLabel(objectName="muted")
        self.hint.setWordWrap(True)
        lay = self.controls_panel.body_layout
        lay.setContentsMargins(12, 8, 12, 12)
        lay.setSpacing(12)
        lay.addLayout(self.form)
        lay.addWidget(self.add_btn)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        lay.addWidget(self.image_btn)

    # ---- the case

    def reload(self) -> None:
        """The cases checked, those with profiles of the production line in the list."""
        cases = [c for c in self.page.results.selected() if c.of("profile", LINE)]
        current = self.cases.currentData()
        self.cases.blockSignals(True)
        self.cases.clear()
        for case in cases:
            self.cases.addItem(self.page.case_name(case), case.key)
        self.cases.setCurrentIndex(max(0, self.cases.findData(current)) if cases else -1)
        self.cases.blockSignals(False)
        self.form.setRowVisible(self.cases, len(cases) > 1)
        fill_hydrates(self.hydrate)
        self._read()

    def _read(self) -> None:
        self._load += 1
        req, key = self._load, self.cases.currentData()
        case = next((c for c in self.page.results.selected() if c.key == key), None)
        if case is None:
            self._show_case(None, tr("results.noProfiles" if self.page.results.selected() else "results.noneSelected"))
            return
        store, models = self.page.store, self.page.models
        if self.found is None or self.found.case.key != case.key:
            self.status.setText(tr("results.loading"))

        def done(found: Found | None, error: str = "") -> None:
            if req == self._load and alive(self):
                self._show_case(found, error)

        tasks.run(lambda: read_case(store, models, case), done, lambda e: done(None, str(e)), owner=self)

    def _show_case(self, found: Found | None, error: str = "") -> None:
        old, self.found = self.found, found
        same = old is not None and found is not None and old.case.key == found.case.key and old.closings == found.closings
        self.status.setText(error or (found.problem if found is not None else ""))
        if not same:
            self._fill_starts(0)
        self.start.setEnabled(found is not None)
        self.work_out()

    def _fill_starts(self, chosen: int) -> None:
        closings = self.found.closings if self.found is not None else ()
        self.start.blockSignals(True)
        self.start.clear()
        for i, closing in enumerate(closings):
            self.start.addItem(closing_name(closing), i)
        self.start.addItem(tr("cooldown.start.other"), OTHER)
        self.start.setCurrentIndex(min(max(chosen, 0), self.start.count() - 1))
        self.start.blockSignals(False)
        self.form.setRowVisible(self.instant, self.start.currentData() == OTHER)

    # ---- the choices

    def _start_chosen(self) -> None:
        other = self.start.currentData() == OTHER
        if other and self.result is not None:  # it goes on from the instant shown
            self.other = self.result.start
            self._show_instant()
        self.form.setRowVisible(self.instant, other)
        self.work_out()

    def _instant_typed(self, value: float) -> None:
        self.other = in_seconds(value, HOURS)
        self.work_out()

    def _show_instant(self) -> None:
        self.instant.blockSignals(True)
        unit = time_unit(HOURS)
        self.instant.setDecimals(2 if unit == "s" else 4)
        self.instant.setSuffix(" " + unit)
        self.instant.setValue(in_unit(self.other, HOURS))
        self.instant.blockSignals(False)

    def _hydrate_chosen(self, _i: int) -> None:
        services().prefs.set(pref.RESULTS_PT_HYDRATE, self.hydrate.currentData() or "")
        self.page.update_views()  # the calculator reads the curve

    def _holdup_typed(self, value: float) -> None:
        services().prefs.set(pref.RESULTS_COOLDOWN_HOLDUP, value)
        self.work_out()

    def _margin_typed(self, value: float) -> None:
        stored = us.engine_number(repr(value), "C", DIFFERENCE)
        if stored is not None:
            services().prefs.set(pref.RESULTS_COOLDOWN_MARGIN, float(stored))
            self.work_out()

    def interval(self) -> tuple[float, float | None]:
        """The shut-in, and when the valve opens again."""
        chosen = self.start.currentData()
        if self.found is None or chosen is None or chosen == OTHER:
            return self.other, None
        closing = self.found.closings[chosen]
        return closing.start, closing.end

    def add_profiles(self) -> None:
        """Open the model of the case and ask it for the profiles from the shut-in on: one step to undo."""
        if self.found is None or self.found.model.path is None:
            return
        tab = self.page.window_.open_path(self.found.model.path)
        if tab is None:
            return
        tab.show_view("output")
        changes = cd.profile_changes(model_of(tab.docs), *self.interval())
        self.notes.setText(tr("cooldown.add.done" if write(tab.docs, changes) else "cooldown.add.none"))

    # ---- the answer

    def work_out(self) -> None:
        found, self.result = self.found, None
        history = found.history if found is not None else None
        envelope = self.page.store.calculator.envelope
        self.add_btn.setEnabled(found is not None and found.model.path is not None)
        problem = self.page.calculator_problem
        if history is not None and len(envelope) > 1:
            prefs = services().prefs
            try:
                self.result = cd.work_out(history, envelope, *self.interval(), prefs.get(pref.RESULTS_COOLDOWN_HOLDUP),
                                          prefs.get(pref.RESULTS_COOLDOWN_MARGIN))
            except cd.NoProfiles:
                problem = tr("cooldown.noProfiles")
        elif history is not None:
            problem = problem or tr("cooldown.noHydrate")
        self.map.show_result(history, self.result)
        self._write(problem)

    def _write(self, problem: str = "") -> None:
        c = self.result
        if c is None:
            self.answer.setText("")
            self.answer.setVisible(False)
            for label, text in ((self.first, problem), (self.wet, ""), (self.notes, "")):
                label.setText(text)
            return
        self.answer.setVisible(True)
        self.answer.setText(tr("cooldown.answer", time=duration(c.first.after)) if c.first is not None
                            else tr("cooldown.answer.more", time=duration(c.until)))
        self.first.setText(self.where(c.first) if c.first is not None
                           else tr("cooldown.reopened" if c.reopened else "cooldown.notReached", time=duration(c.until)))
        wet = tr("cooldown.wet.none", time=duration(c.until)) if c.wet is None else tr(
            "cooldown.wet", time=duration(c.wet.after), length=us.measure(c.wet.length, "m", "length", 0))
        self.wet.setText("" if c.first is None or c.first == c.wet else wet)
        self.notes.setText("\n".join(self._notes(c)))

    def where(self, e: cd.Entry) -> str:
        """Where a section enters the envelope, and in what conditions."""
        kind = "cooldown.where.start" if e.after == 0 else "cooldown.where.pocket" if e.pocket else "cooldown.where.wet"
        return tr(kind, length=us.measure(e.length, "m", "length", 0), pressure=us.measure(e.pressure, "kgf/cm2", "", 1),
                  temperature=us.measure(e.temperature, "C", "", 1), holdup=f"{e.holdup:.2f}")

    def _notes(self, c: cd.Cooldown) -> list[str]:
        """What to know before trusting the number."""
        found, out = self.found, []
        assert found is not None and found.history is not None
        if not found.closings:
            out.append(tr("cooldown.note.noValve"))
        if c.late:
            out.append(tr("cooldown.note.late", time=time_text(found.history.times[0], whole=True, rest=HOURS)))
        if c.first is not None and c.uncertain:
            out.append(tr("cooldown.note.far", start=duration(c.first.between[0]), end=duration(c.first.between[1])))
        if found.history.dry_oil:
            out.append(tr("cooldown.note.noWater"))
        pressures = [p for _t, p in self.page.store.calculator.envelope]
        if c.first is not None and not min(pressures) <= c.first.pressure <= max(pressures):
            out.append(tr("results.calc.outside", low=f"{min(pressures):g}", high=f"{max(pressures):g}"))
        if found.model.changed:
            out.append(tr("cooldown.note.changed"))
        if found.history.left_out:
            out.append(tr("cooldown.note.leftOut", count=found.history.left_out))
        return out

    # ---- texts and units

    def apply_units(self) -> None:
        shown = us.current().display_unit("C", DIFFERENCE) or "C"
        self.margin.blockSignals(True)
        self.margin.setRange(0.0, us.display_value(50.0, "C", DIFFERENCE))
        self.margin.setSuffix(" " + units.label(shown))
        self.margin.setValue(us.display_value(services().prefs.get(pref.RESULTS_COOLDOWN_MARGIN), "C", DIFFERENCE))
        self.margin.blockSignals(False)
        self._show_instant()
        self._words()

    def _words(self) -> None:
        """The sentences again, in the units and the language shown; nothing is worked out."""
        self._fill_starts(self.start.currentIndex())
        if self.result is not None:
            self._write()

    def retranslate(self) -> None:
        self.controls_panel.set_title(tr("results.controls"))
        self.split.refresh_labels()
        for key, label in self.labels.items():
            label.setText(tr(key))
            tip = "results.calc.hydrate.tip" if key == "results.pt.hydrate" else f"{key}.tip"
            if key != "results.scene.case":
                self.rows[key].setToolTip(tr(tip))
        if self.hydrate.count():
            self.hydrate.setItemText(0, tr("results.pt.hydrateNone"))
        self.add_btn.setText(tr("cooldown.add"))
        self.add_btn.setToolTip(tr("cooldown.add.tip"))
        self.image_btn.setText(tr("export.image"))
        self.hint.setText(tr("cooldown.hint"))
        self.map.setAccessibleName(tr("cooldown.map"))
        self._words()
        if self.result is not None:
            self.map.draw()
