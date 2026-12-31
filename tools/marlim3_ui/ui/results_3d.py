"""Resultados › 3D: the production line through the ground and the sea at one instant, with the flow pattern of each
stretch drawn inside the pipe as its shape: long bubbles, small ones, layers, a film on the wall.

The line comes from the model of the case and what flows in it from its profiles (``core.flow_scene``); the patterns
are read as in the legend of the charts (``core.flow_patterns``). A real line is thousands of times longer than its
diameter, so two sliders set the scales of the drawing: how many times larger than its length the diameter is drawn,
and how many times taller than its width the line is. The picture says both.

The equipment of the model is on the line, in the colour of what it does at the instant, and the gas goes down the
annulus and through the gas-lift valves that are open (``core.fittings``). A pig goes along the line from its launcher
to its receiver, where the recorded velocities take it (``core.pigs``: an estimate, and said to be one).

The scenery and the speed of the flow are illustrative: the results are the patterns, the liquid holdup that shapes
them and the numbers of the labels. The time slider, and its button that plays the simulation, only show recorded
instants.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ..app import preferences as pref
from ..app.services import services
from ..core import dat
from ..core import fittings as ft
from ..core import flow_patterns as fp
from ..core import flow_scene as fs
from ..core import lithology, pigs
from ..core import results_service as rs
from ..core import unit_system as us
from ..core.case_model import CaseModel, ModelStore, read_model, shown_patterns
from ..core.i18n import tr
from . import icons, tasks
from .design.flow import SceneColors, scene_colors
from .live import Retranslatable, UnitAware
from .pattern_legend import PatternLegendBar
from .plotting import report
from .results_page import ResultsWorkspace, SliderFollow, profile_picks, show_instants
from .results_parts import Message, dot, unread_notes
from .scene3d import drawer
from .scene3d.canvas import CLOSE_UP, Scene, SceneCanvas
from .scene3d.fittings import anchors, colour, positions
from .scene3d.controls import RatioSlider, TimeBar
from .scene3d.labels import ABOVE, LEFT, RIGHT, Label
from .scene3d.scenery import Shown, build
from .theme import tokens
from .time_unit import time_text
from .widgets import ElidingComboBox, FlowLayout, Panel, PaneSplitter, alive, remember_panes

LINE, SERVICE = "production", "service"  # the engine writes the flow pattern of the first only
SAMPLED = 60  # instants of a run read to know what they have in common
PACE = 0.5  # slug units a second, at the fastest instant of the run
GAS_PACE = 1.6  # and marks of the gas in the annulus
LIFT_TYPES = {ft.ORIFICE: "results.scene.lift.orifice", ft.CALIBRATED: "results.scene.lift.calibrated",
              ft.VENTURI: "results.scene.lift.venturi"}
TOGETHER = 1.0  # s: the two lines at instants farther apart than this are said to be
#: the buttons that go to a part of the line: how much of it is seen, in radii of the pipe, and from what height
VIEWS = {"well": (20.0, 2.0), "line": (22.0, 16.0), "riser": (26.0, -2.0)}
#: the labels that get their place first
PRIORITY = (fs.HEAD, fs.CHOKE, fs.TOP, fs.BOTTOM, fs.START, fs.END, fs.TREND)


@dataclass(frozen=True)
class Found:
    """A case, as this view reads it."""

    case: rs.CaseFolder
    profiles: rs.ProfileSet
    model: CaseModel
    layout: fs.Layout
    run: fs.Run
    service: rs.ProfileSet  # the profiles of the gas line; without instants when there are none
    fittings: tuple[ft.Fitting, ...] = ()
    fastest: float = 0.0  # the highest speed of the gas in the annulus over the run
    trips: tuple[pigs.Trip, ...] = ()  # of the pigs


def read_case(store: rs.ProfileStore, models: ModelStore, case: rs.CaseFolder) -> Found | None:
    """The line of ``case`` and what its instants have in common (in a worker); ``None``: nothing to draw."""
    profiles = store.profiles(case, LINE)
    if not profiles.times:
        return None
    model = models.get(case)
    flows, layout, doc = [], None, read_model(model.path)
    if case.joined and doc is not None:  # its line goes on in another branch: neither choke nor separator
        doc = {k: v for k, v in doc.items() if k not in ("chokeSup", "separador")}
    for t in profiles.times[::max(1, len(profiles.times) // SAMPLED)]:
        ds = store.get(case, profiles.where[t], t)
        if layout is None:
            layout = fs.layout_for(doc, ds)
        flow = fs.flow_of(ds, model.criteria, t)
        if flow is not None:
            flows.append(flow)
    if layout is None or not flows:
        return None
    if case.joined:
        layout = replace(layout, marks=tuple(replace(m, kind=fs.END) if m.kind == fs.TOP else m for m in layout.marks))
    service = store.profiles(case, SERVICE) if layout.annulus else rs.ProfileSet()
    gases = [ft.gas_of(store.get(case, service.where[t], t), t)
             for t in service.times[::max(1, len(service.times) // SAMPLED)]]
    fastest = max((gas.fastest(layout) for gas in gases if gas is not None), default=0.0)
    fittings = ft.find(doc, layout)
    return Found(case, profiles, model, layout, fs.run_of(flows), service, fittings, fastest,
                 read_trips(store, case, profiles, model, fittings))


def read_trips(store: rs.ProfileStore, case: rs.CaseFolder, profiles: rs.ProfileSet, model: CaseModel,
               fittings: tuple[ft.Fitting, ...]) -> tuple[pigs.Trip, ...]:
    """The way of each pig, through every instant recorded since the first one is launched."""
    waiting = pigs.launched(fittings)
    if not waiting:
        return ()
    first = min(float(launcher.raw["tempo"]) for launcher, _end in waiting)
    before = [t for t in profiles.times if t <= first][-1:]
    flows = [fs.flow_of(store.get(case, profiles.where[t], t), model.criteria, t)
             for t in (*before, *(t for t in profiles.times if t > first))]
    return pigs.trips(fittings, [flow for flow in flows if flow is not None])


# ---------------------------------------------------------------- texts


def ratio_text(value: float) -> str:
    """The X:Y ratio: ``1:2.4`` is drawn 2.4 times taller."""
    return f"1:{value:g}" if value >= 1 else f"{fs.round_ratio(1 / value):g}:1"


def thickness_text(value: float) -> str:
    return f"{value:,.0f}×".replace(",", " ") if value >= 10 else f"{value:g}×"


def shown_value(flow: fs.Flow, key: str, s: float) -> str:
    """A variable at the measured length ``s``, in the unit shown; empty when the profile does not have it."""
    value = flow.value(key, s)
    return us.measure(value, flow.units[key], key, 2 if key in ("gas", "liquid") else 1) if value is not None else ""


def fitting_name(fitting: ft.Fitting) -> str:
    """``fitting``, with its position where the model has several like it."""
    name = tr(f"results.scene.kit.{fitting.key}{'.' + fitting.role if fitting.role else ''}")
    return name if fitting.asked is None else f"{name} {us.measure(fitting.asked, 'm', 'length', 0)}"


def state_text(state: ft.State, value: bool = True) -> str:
    """What it does, in words; ``value``: with the number of its schedule, or the gas through it."""
    word = ""
    if state.word:
        word = tr(f"results.scene.state.{state.word}", value=f"{100 * (state.opening or 0.0):.3g}")
    numbers = []
    if value and state.value is not None and state.word != ft.OFF:
        numbers = [us.measure(state.value, state.unit, "gas" if state.unit == "Sm3/d" else "", 1)]
        if state.word == pigs.MOVING:  # a place, and only an estimate of it
            numbers = ["≈ " + us.measure(state.value, state.unit, "length", 0)]
    if value and state.passing is not None and state.passing_unit:
        numbers = [us.measure(state.passing, state.passing_unit, "gas", 0 if "3/" in state.passing_unit else 3)]
    return " · ".join(text for text in (word, *numbers) if text)


def pressures_text(state: ft.State) -> str:
    """What opens or closes a gas-lift valve."""
    if state.annulus is None or state.tubing is None:
        return ""
    annulus, tubing = (us.measure(p, state.pressure_unit, "pressure", 1) for p in (state.annulus, state.tubing))
    return tr("results.scene.pressures", annulus=annulus, tubing=tubing)


#: the equipment that is a place of the line with its own label
_MARKED = {"master1": fs.HEAD, "chokeSup": fs.CHOKE}


def fitting_labels(drawing: fs.Drawing, work: ft.Work, colors: SceneColors) -> tuple[Label, ...]:
    """What each piece of equipment does, beside it: the gas-lift valves first."""
    out, marks = [], {mark.kind for mark in drawing.layout.marks}
    past = 2.2 * float(drawing.radius.max())
    placed = [(fitting, state, at) for (fitting, state), at in zip(work.fittings, anchors(drawing, work))]
    for fitting, state, at in sorted(placed, key=lambda item: item[0].kind not in (ft.GAS_LIFT, ft.TRAVELLER)):
        if at is None or not state.word or _MARKED.get(fitting.key) in marks:
            continue
        if fitting.kind == ft.TRAVELLER and state.word != pigs.MOVING:
            continue  # it is in a trap
        layout = drawing.layout
        upright = fitting.beside or (layout.well is not None and layout.well[0] <= (fitting.s or 0.0) <= layout.well[1])
        reach = 1.6 * past if fitting.kind == ft.GAS_LIFT else past
        said = state_text(state, value=fitting.kind == ft.TRAVELLER)
        out.append(Label(at, fitting_name(fitting), said, "",
                         LEFT if fitting.beside else RIGHT if upright else ABOVE, reach, reach,
                         colour(fitting, state, colors),
                         2.0 * float(drawing.radius.max()) if fitting.kind == ft.TRAVELLER else 0.0))
    return tuple(out)


def place_labels(drawing: fs.Drawing, flow: fs.Flow, unit: bool = True, work: ft.Work | None = None,
                 colors: SceneColors | None = None) -> tuple[Label, ...]:
    """The places of the line with their pressure and temperature, the most important first. ``unit``: the
    production unit is drawn, and they go over it. ``work``: the equipment, when it is drawn."""
    does = {_MARKED[f.key]: colour(f, state, colors) for f, state in work.fittings if f.key in _MARKED and state.word
            } if work is not None and colors is not None else {}
    layout, out = drawing.layout, []
    past = 2.2 * float(drawing.radius.max())  # the casing
    for mark in sorted(layout.marks, key=lambda m: PRIORITY.index(m.kind)):
        on_land = layout.place == fs.LAND and mark.kind in (fs.HEAD, fs.TOP)
        name = mark.name or tr(f"results.scene.mark.{mark.kind}{'.land' if on_land else ''}")
        in_well = layout.well is not None and layout.well[0] <= mark.s <= layout.well[1] and mark.kind != fs.HEAD
        out.append(Label(drawing.at(mark.s), name, shown_value(flow, "pressure", mark.s),
                         shown_value(flow, "temperature", mark.s), RIGHT if in_well else ABOVE, drawing.over(mark, unit),
                         past, does.get(mark.kind, "")))
    return (*out, *(fitting_labels(drawing, work, colors) if work is not None and colors is not None else ()))


def rock_name(rock: str) -> str:
    return tr(f"results.scene.rock.{rock}")


def rock_note(layout: fs.Layout) -> str:
    """The formations of the model, from the top: the rock chosen for each, and the properties that chose it."""
    lines = []
    for bed in layout.beds:
        k, rho = bed.formation.conductivity, bed.formation.density
        known = ([us.measure(k, "W/(m.K)", "conductivity", 2)] if k is not None else []) + (
            [us.measure(rho, "kg/m3", "density", 0)] if rho is not None else [])
        lines.append(" · ".join([rock_name(bed.rock), *known]))
    return "\n".join(dict.fromkeys(lines)) or tr("results.scene.rock.none")


def readout(flow: fs.Flow, s: float, layout: fs.Layout | None = None) -> list[str]:
    """What the results say at the measured length ``s``, for the pointer, and the diameter there."""
    pattern, holdup = flow.pattern_at(s), flow.value("holdup", s)
    lines = [" · ".join([us.measure(s, "m", "length", 1)] + ([fp.name(pattern)] if pattern is not None else []))]
    if holdup is not None:
        lines.append(tr("results.scene.holdup", value=f"{holdup:.2f}"))
    if layout is not None and layout.from_model:
        lines.append(tr("results.scene.diameter", value=us.measure(layout.diameter_at(s), "m", "diameter", 4)))
    pressure, temperature, gas, liquid = (shown_value(flow, k, s) for k in ("pressure", "temperature", "gas", "liquid"))
    if pressure or temperature:
        lines.append(" · ".join(text for text in (pressure, temperature) if text))
    if gas and liquid:
        lines.append(tr("results.scene.velocities", gas=gas, liquid=liquid))
    return lines


def annulus_readout(gas: ft.Gas | None, layout: fs.Layout, s: float) -> list[str]:
    """What the results say of the annulus around the measured length ``s``."""
    at = ft.service_at(layout, s)
    if gas is None or at is None:
        return []
    rate = gas.rate_at(at)
    known = [shown_value(gas.flow, "pressure", at)] + ([us.measure(
        rate, gas.rate_unit, "gas", 0 if "3/" in gas.rate_unit else 3)] if rate is not None and gas.rate_unit else [])
    text = " · ".join(part for part in known if part)
    return [tr("results.scene.inAnnulus", value=text)] if text else []


def fitting_readout(drawing: fs.Drawing, work: ft.Work, s: float) -> list[str]:
    """The equipment at the measured length ``s``, as large as it is drawn."""
    here, out = float(np.interp(s, drawing.s, drawing.along)), []
    for (fitting, state), at in zip(work.fittings, positions(drawing, work)):
        if at is None:
            continue
        away = abs(float(np.interp(at, drawing.s, drawing.along)) - here)
        if away <= 2.0 * float(np.interp(at, drawing.s, drawing.radius)):
            out.append(": ".join(text for text in (fitting_name(fitting), state_text(state)) if text))
            out += [text for text in (pressures_text(state),) if text]
    return out


def describe(view: FlowSceneView, s: float) -> list[str]:
    """What is under the pointer, at the measured length ``s``."""
    if view.flow is None or view.found is None or view.canvas.scene is None:
        return []
    layout, work = view.found.layout, view.canvas.work if view.canvas.shown.equipment else ft.Work()
    return [*readout(view.flow, s, layout), *annulus_readout(view.gas, layout, s),
            *fitting_readout(view.canvas.scene.drawing, work, s)]


def trip_notes(found: Found, time: float) -> list[str]:
    """That the place of a pig on its way is an estimate, and what it depends on."""
    moving = [trip for trip in found.trips if trip.at(time)[0] == pigs.MOVING]
    if not moving:
        return []
    return [tr("results.scene.pig.estimate", gap=us.measure(max(trip.gap for trip in moving), "s", "time", 0))
            + (" " + tr("results.scene.pig.leaks") if any(trip.leaks for trip in moving) else "")]


def part_of(layout: fs.Layout, view: str) -> tuple[float, float] | None:
    """The part of the line a view (``VIEWS``) goes to, if there is one."""
    return {"well": layout.well, "line": layout.lying, "riser": layout.riser}[view]


# ---------------------------------------------------------------- the view


class FittingList(Retranslatable, QListWidget):
    """The equipment of the model and what each piece does at the instant; as tall as it needs, up to a limit."""

    ROWS = 9  # shown at once

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.title = QLabel(objectName="muted")
        self.title.setBuddy(self)
        self.retranslate()

    def show_work(self, work: ft.Work) -> None:
        """Every piece of equipment and what it does; nothing when there is none."""
        rows, colors = [], scene_colors(tokens().name)
        for fitting, state in work.fittings:
            text = ": ".join(part for part in (fitting_name(fitting), state_text(state)) if part)
            tip = [tr(f"results.scene.kit.{fitting.key}{'.' + fitting.role if fitting.role else ''}.tip")]
            tip += [tr(LIFT_TYPES[of])] if (of := fitting.raw.get("tipoValvula")) in LIFT_TYPES else []
            tip += [pressures_text(state)] if state.annulus is not None else []
            tip += [tr("results.scene.notDrawn")] if fitting.s is None else []
            rows.append((colour(fitting, state, colors), text, "\n".join([text, *tip])))  # the row may be cut short
        self.fill(rows)
        for w in (self, self.title):
            w.setVisible(bool(rows))

    def retranslate(self) -> None:
        self.title.setText(tr("results.scene.fittings"))
        self.title.setToolTip(tr("results.scene.fittings.tip"))
        self.setAccessibleName(tr("results.scene.fittings"))

    def fill(self, rows: Sequence[tuple[str, str, str]]) -> None:
        """A row for each (colour, text, tooltip); the rows stay the same ones while the simulation plays."""
        while self.count() > len(rows):
            self.takeItem(self.count() - 1)
        while self.count() < len(rows):
            self.addItem(QListWidgetItem())
        for i, (color, text, tip) in enumerate(rows):
            item = self.item(i)
            if item.data(Qt.ItemDataRole.UserRole) != color:
                item.setData(Qt.ItemDataRole.UserRole, color)
                item.setIcon(dot(color))
            if item.text() != text:
                item.setText(text)
            if item.toolTip() != tip:
                item.setToolTip(tip)
        tall = self.sizeHintForRow(0) if rows else 0
        self.setFixedHeight(min(len(rows), self.ROWS) * tall + 2 * self.frameWidth() + 2)


class FlowSceneView(UnitAware, Retranslatable, QWidget):
    def __init__(self, page: ResultsWorkspace):
        super().__init__()
        self.page = page
        self._request = self._load = 0
        self.found: Found | None = None
        self.flow: fs.Flow | None = None  # at the instant shown
        self.gas: ft.Gas | None = None  # and the gas line, at its own nearest instant
        prefs = services().prefs
        self.status = Message(self, objectName="muted")
        self.status.setWordWrap(True)
        self.time = TimeBar(prefs)
        self.follow = SliderFollow(self.draw)
        self.time.moved.connect(self.follow.moved)
        self.canvas = SceneCanvas()
        self.canvas.describe = lambda s: describe(self, s)
        self.canvas.playPressed.connect(self.time.toggle)
        self.canvas.drawerChosen.connect(self._drawer_chosen)
        self.canvas.menuFilled.connect(self._fill_menu)
        self.legend = PatternLegendBar()
        self.scene_panel = Panel("")
        self.scene_panel.header.hide()
        body = self.scene_panel.body_layout
        body.setContentsMargins(0, 6, 0, 0)
        body.addWidget(self.time)
        body.addWidget(self.canvas, 1)
        body.addWidget(self.legend)
        self.controls_panel = Panel(tr("results.controls"))
        self.controls_panel.setMinimumWidth(260)
        self._controls(prefs)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.scene_panel)
        self.split.add_pane("controls", self.controls_panel, 0, scroll=True)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([900, 290])
        remember_panes(self.split, prefs, f"results.{type(self).__name__}.split")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.status)
        lay.addWidget(self.split, 1)
        self._parts_changed()
        self.retranslate()

    def _controls(self, prefs: pref.Preferences) -> None:
        self.case_label, self.view_label, self.parts_label, self.hint = (QLabel(objectName="muted") for _ in range(4))
        self.simple_note = Message(self, objectName="muted")
        for label in (self.simple_note, self.hint):
            label.setWordWrap(True)
        self.cases = ElidingComboBox(self)
        self.cases.currentIndexChanged.connect(lambda _i: self._read())
        self.case_label.setBuddy(self.cases)
        self.thickness = RatioSlider(thickness_text)
        self.thickness.changed.connect(self.rebuild)
        self.ratio = RatioSlider(ratio_text)
        self.ratio.changed.connect(self._ratio_changed)
        self.view_buttons = {view: QPushButton() for view in ("overview", *VIEWS)}
        views = QWidget()
        row = FlowLayout(views)
        row.setContentsMargins(0, 0, 0, 0)
        for view, button in self.view_buttons.items():
            button.clicked.connect(partial(self.go, view))
            row.addWidget(button)
        self.parts = {key: QCheckBox() for key in (
            pref.RESULTS_3D_UNIT, pref.RESULTS_3D_WATER, pref.RESULTS_3D_FORMATION, pref.RESULTS_3D_EQUIPMENT,
            pref.RESULTS_3D_LABELS, pref.RESULTS_3D_MOVEMENT)}
        for key, part in self.parts.items():
            part.setChecked(prefs.get(key))
            part.toggled.connect(self._parts_changed)
        self.rock_label = QLabel(objectName="muted")
        self.rock_note = Message(self, objectName="muted")  # why the automatic one is what it is
        self.rock_note.setWordWrap(True)
        self.rocks = ElidingComboBox(self)  # stays for the next cases, as the ratios do
        for rock in ("", *lithology.ROCKS):
            self.rocks.addItem("", rock)
        self.rocks.currentIndexChanged.connect(lambda _i: self.rebuild())
        self.rock_label.setBuddy(self.rocks)
        self.fittings = FittingList()
        self.fittings.itemClicked.connect(self._go_to_fitting)
        self.fittings.itemActivated.connect(self._go_to_fitting)
        self.simple = QCheckBox()
        self.simple.setChecked(prefs.get(pref.RESULTS_3D_DRAWING) == drawer.SIMPLE)
        self.simple.clicked.connect(self._simple_clicked)
        self.image_btn = QPushButton(icons.icon("image"), "")
        self.image_btn.clicked.connect(self.save_image)
        lay = self.controls_panel.body_layout
        lay.setContentsMargins(12, 8, 12, 12)
        lay.setSpacing(16)
        case_row = QHBoxLayout()
        case_row.addWidget(self.case_label)
        case_row.addWidget(self.cases, 1)
        lay.addLayout(case_row)
        for group in ((self.thickness,), (self.ratio,), (self.view_label, views), (self.fittings.title, self.fittings),
                      (self.parts_label, *self.parts.values(), self.simple, self.simple_note),
                      (self.rock_label, self.rocks, self.rock_note), (self.hint,)):
            column = QVBoxLayout()
            column.setSpacing(8)
            for w in group:
                column.addWidget(w)
            lay.addLayout(column)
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
        for w in (self.case_label, self.cases):
            w.setVisible(len(cases) > 1)
        self._read()

    def _read(self) -> None:
        self._load += 1
        req, key = self._load, self.cases.currentData()
        case = next((c for c in self.page.results.selected() if c.key == key), None)
        if case is None:
            self._show_case(None)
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
        self.time.set_times(found.profiles.times if found is not None else [])
        if found is None:
            self.status.setText(error or tr("results.noProfiles" if self.page.results.selected() else "results.noneSelected"))
            self.canvas.set_scene(None)
            self._set_legend(())
            self._sync()
            self.draw()
        elif old is None or old.layout != found.layout:
            self.ratio.set_range(fs.ratio_range(found.layout), fs.natural_ratio(found.layout))  # another line
            self._ratio_changed()
        else:  # the same line with other results: the scales and the camera stay
            self.draw()

    def _sync(self) -> None:
        """What can be used, for the line there is."""
        layout = self.found.layout if self.found is not None else None
        for view, button in self.view_buttons.items():
            button.setVisible(view == "overview" or (layout is not None and part_of(layout, view) is not None))
        for w in (self.thickness, self.ratio, self.rocks, *self.view_buttons.values(), self.image_btn):
            w.setEnabled(layout is not None)
        self._name_rocks()

    def _name_rocks(self) -> None:
        """The rocks to choose from; the automatic one says what it took for the model at hand."""
        layout = self.found.layout if self.found is not None else fs.Layout((0.0, 1.0), (0.0, 1.0), (0.0, 0.0), (0.1,))
        taken = dict.fromkeys([bed.rock for bed in layout.beds] or [lithology.DEFAULT])
        for i in range(self.rocks.count()):
            rock = self.rocks.itemData(i)
            self.rocks.setItemText(i, rock_name(rock) if rock else tr(
                "results.scene.rock.auto", rocks=", ".join(map(rock_name, taken))))
        self.rock_label.setText(tr("results.scene.rock"))
        self.rocks.setAccessibleName(tr("results.scene.rock"))
        self.rock_label.setToolTip(tr("results.scene.rock.tip"))
        self.rock_note.setToolTip(tr("results.scene.rock.tip"))
        self.rock_note.setText(rock_note(layout) if self.found is not None and not self.rocks.currentData() else "")

    # ---- the scales

    def _ratio_changed(self) -> None:
        """The lengths are drawn in another scale: the diameter follows them, unless the user chose its own."""
        if self.found is None:
            return
        layout, ratio = self.found.layout, self.ratio.value
        self.thickness.set_range(fs.thickness_range(layout, ratio), fs.natural_thickness(layout, ratio))
        self.rebuild()

    def rebuild(self) -> None:
        """The line and what is around it, with the ratios of the sliders."""
        if self.found is None:
            return
        drawing = fs.draw(self.found.layout, self.ratio.value, self.thickness.value)
        stage = fs.stage(drawing, self.rocks.currentData() or None)
        self.canvas.set_scene(Scene(drawing, stage, build(drawing, stage, scene_colors(tokens().name))))
        self._sync()
        self.draw()

    # ---- the instant

    def draw(self) -> None:
        self._request += 1
        req, wanted = self._request, self.time.time
        if self.found is None or wanted is None or self.canvas.scene is None:
            self.follow.drawing(req, reading=False)
            self.flow = self.gas = None
            self.fittings.show_work(ft.Work())
            return
        if self.page.tabs.currentWidget() is self:
            self.page.timeline.canvas.set_cursor(wanted)
        picks = profile_picks({LINE: [(self.found.case, self.found.profiles)],
                               SERVICE: [(self.found.case, self.found.service)]}, wanted)
        show_instants(self, req, picks, self._show, notice=False)  # a line that comes and goes would move the picture

    def _show(self, datasets: list[dat.Dataset]) -> None:
        found, scene = self.found, self.canvas.scene
        if found is None or scene is None or not datasets:
            return
        ds = datasets[0]
        flow = fs.flow_of(ds, found.model.criteria, self.time.time or 0.0)
        if flow is None:  # an instant without cells: the picture stays as it was
            self.status.setText(tr("results.nothingToPlot"))
            return
        service_time = found.service.nearest(self.time.time or 0.0) if len(datasets) > 1 else None
        self.flow = flow
        self.gas = ft.gas_of(datasets[1], service_time) if service_time is not None else None
        work = ft.work(scene.drawing, found.fittings, flow, self.gas, found.fastest)
        travelling = pigs.travelling(found.trips, flow.time)  # in the list right after the traps
        after = max((i for i, (f, _s) in enumerate(work.fittings, 1) if f.kind == ft.PIG), default=0)
        work = replace(work, fittings=(*work.fittings[:after], *travelling, *work.fittings[after:]))
        self.canvas.set_flow(fs.stations(scene.drawing, flow, found.run.holdup), self._labels(work),
                             PACE * fs.movement(flow, found.run), work, GAS_PACE * work.pace)
        self.fittings.show_work(self.canvas.work)
        column = ds.column_index(fp.is_pattern_column)
        shown = [shown_patterns(self.page.case_name(found.case), found.model, ds, column)] if column >= 0 else []
        self._set_legend(fp.legend(shown))
        self.canvas.caption = self._caption()
        missing = [] if flow.patterns is not None else [tr("results.scene.noPattern")]
        if found.layout.annulus and not found.service.times:
            missing.append(tr("results.scene.noService"))
        elif found.layout.annulus and self.gas is not None and self.gas.speeds is None:
            missing.append(tr("results.scene.noGasRate"))
        missing += trip_notes(found, flow.time)
        unread = [note + "." for note in unread_notes([*found.profiles.unread, *found.service.unread])]
        self.status.setText(" ".join(missing + ([] if found.layout.from_model else [tr("results.scene.noModel")])
                                     + unread))

    def _set_legend(self, blocks: tuple[fp.Block, ...]) -> None:
        self.legend.set_blocks(blocks)
        self.canvas.footer = self.legend.sheet  # under the exported picture too

    def _caption(self) -> str:
        parts = [self.cases.currentText()] if self.cases.count() > 1 else []
        if self.time.time is not None and len(self.time.times) > 1:
            parts.append(f"t = {time_text(self.time.time)}")
        if self.gas is not None and self.time.time is not None and abs(self.gas.flow.time - self.time.time) > TOGETHER:
            parts.append(tr("results.scene.annulusTime", time=time_text(self.gas.flow.time)))
        return " · ".join([*parts, tr("results.scene.caption", ratio=ratio_text(self.ratio.value),
                                      thickness=thickness_text(self.thickness.value))])

    # ---- the views and the options

    def go(self, view: str, _checked: bool = False) -> None:
        """See the whole scene (``overview``) or a part of the line closely (``VIEWS``)."""
        scene = self.canvas.scene
        part = part_of(scene.drawing.layout, view) if scene is not None and view in VIEWS else None
        if scene is None or part is None:
            self.canvas.look(None)
            return
        middle = int(np.argmin(np.abs(scene.drawing.s - (part[0] + part[1]) / 2)))
        self.canvas.look(scene.close_up(middle, *VIEWS[view]))

    def _go_to_fitting(self, item: QListWidgetItem) -> None:
        scene, row = self.canvas.scene, self.fittings.row(item)
        if scene is None or not 0 <= row < len(self.canvas.work.fittings):
            return
        s = positions(scene.drawing, self.canvas.work)[row] or self.canvas.work.fittings[row][0].s
        if s is not None:
            self.canvas.look(scene.close_up(int(np.argmin(np.abs(scene.drawing.s - s))), CLOSE_UP, 4.0))

    def _labels(self, work: ft.Work) -> tuple[Label, ...]:
        assert self.canvas.scene is not None and self.flow is not None
        shown = self.canvas.shown
        return place_labels(self.canvas.scene.drawing, self.flow, shown.unit, work if shown.equipment else None,
                            scene_colors(tokens().name))

    def _parts_changed(self) -> None:
        for key, part in self.parts.items():
            services().prefs.set(key, part.isChecked())
        unit, water, formation, equipment, labels, moving = (part.isChecked() for part in self.parts.values())
        self.canvas.show_parts(Shown(unit, water, formation, equipment), labels, moving)
        self.apply_units()  # the labels go over the production unit, or right over the line

    def _simple_clicked(self, on: bool) -> None:
        services().prefs.set(pref.RESULTS_3D_DRAWING, drawer.SIMPLE if on else drawer.OPENGL)
        self.canvas.reopen()

    def _drawer_chosen(self) -> None:
        """The drawing in use, and why it is the simple one when that was not asked for."""
        if self.canvas.kept.drawer is None:
            return  # about a drawing already given up: the next one says its own
        why = self.canvas.why_simple
        self.simple.setChecked(bool(why))
        self.simple.setEnabled(why != drawer.MISSING)
        self.simple_note.setText(tr(f"results.scene.simple.{why}") if why in (drawer.CLOSED, drawer.MISSING) else "")

    def _fill_menu(self, menu: QMenu) -> None:
        if self.canvas.scene is None:
            return
        for view, button in self.view_buttons.items():
            if view != "overview" and not button.isHidden():
                menu.addAction(button.text(), partial(self.go, view))
        menu.addSeparator()
        menu.addAction(tr("plot.copyImage"), self.copy_image)
        menu.addAction(tr("plot.saveImage"), self.save_image)

    def copy_image(self) -> None:
        QGuiApplication.clipboard().setImage(self.canvas.export())
        report(self, tr("results.scene.copied"))

    def save_image(self) -> None:
        name = f"{self.found.case.path.name if self.found is not None else '3d'}.png"
        path, _ = QFileDialog.getSaveFileName(self, tr("plot.saveImage"), name, "PNG (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if not self.canvas.export().save(path):
            report(self, tr("plot.saveFailed", path=path))

    # ---- texts

    def apply_units(self) -> None:
        self._name_rocks()
        if self.flow is not None and self.canvas.scene is not None:
            self.canvas.labels = self._labels(self.canvas.work)
            self.fittings.show_work(self.canvas.work)
            self.canvas.caption = self._caption()
            self.canvas.redraw()

    def retranslate(self) -> None:
        self.controls_panel.set_title(tr("results.controls"))
        self.case_label.setText(tr("results.scene.case"))
        self.thickness.set_texts(tr("results.scene.thickness"), tr("results.scene.thickness.tip"))
        self.ratio.set_texts(tr("results.scene.ratio"), tr("results.scene.ratio.tip"))
        self.view_label.setText(tr("results.scene.view"))
        self.parts_label.setText(tr("results.scene.parts"))
        for view, button in self.view_buttons.items():
            button.setText(tr(f"results.scene.view.{view}"))
        names = ("unit", "water", "formation", "equipment", "labels", "movement", "simple")
        for box, key in zip((*self.parts.values(), self.simple), names):
            box.setText(tr(f"results.scene.{key}"))
            box.setToolTip(tr(f"results.scene.{key}.tip"))
        self.hint.setText(tr("results.scene.hint"))
        self.image_btn.setText(tr("plot.saveImage"))
        self.canvas.setAccessibleName(tr("results.tab.flow3d"))
        self.canvas.setAccessibleDescription(tr("results.scene.hint"))
        self._drawer_chosen()
        self.canvas.caption = self._caption()  # also before there is a drawing
        self.apply_units()
