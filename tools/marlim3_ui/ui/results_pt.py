"""Resultados › Perfis pT: the profiles of a run as pressure against temperature, at one instant.

Like Perfis (the time slider above the chart, marked on the timeline; Produção and Serviço on one chart or
stacked), but each curve is the line's pressure against its temperature (``dat.pt_columns``: both at the cell
centres, else both at the boundaries). The pressure axis stays at the span of the whole run while the instant
moves, as in Perfis, unless its box is unchecked. Over the curves, both dashed:

* a **hydrate curve** from the library (Biblioteca › Hidrato, ``core.library``: temperature °C × pressure
  kgf/cm², converted to the units of the profiles);
* a **constant temperature line** (°C), named as the user likes: by default WAT in English, TCD in Portuguese.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QSlider, QWidget

from ..app import preferences as pref
from ..app.services import services
from ..core import dat, units
from ..core import library as lib
from ..core import results_service as rs
from ..core import unit_system as us
from ..core.i18n import tr
from . import tasks
from .calculated import fill_hydrates, library_folder
from .charts import KeptCurves, MultiAxisPlot, pen_style
from .components.number_field import DecimalBox
from .live import UnitAware
from .results_parts import no_instants, profiles_unread, unread_notes
from .results_page import (
    LINES, HeldRanges, SliderFollow, _ChartTab, _form, held_key, hold_range, profile_picks, show_instants,
)
from .theme import chart_look, tokens
from .time_unit import TimeLabel, TimeUnitBox, time_text
from .widgets import ElidingComboBox, alive

HYDRATE_P, HYDRATE_T = lib.KINDS["hydrate"].unit, "C"  # the units of a library hydrate curve
CONSTANT_RANGE = (-100.0, 400.0)  # °C


def constant_name(text: str) -> str:
    """The name of the constant temperature line: as typed, else WAT (English) or TCD (Portuguese)."""
    return text.strip() or tr("results.pt.constantDefault")


class PTProfilesView(UnitAware, _ChartTab):
    def __init__(self, page):
        super().__init__(page, legend_top=True)
        prefs = services().prefs
        self.line_checks = {line: QCheckBox(tr("xy." + line), self) for line in LINES}
        for box in self.line_checks.values():
            box.setChecked(True)
            box.toggled.connect(lambda _on: self.draw())
        lines_row = QHBoxLayout()
        for box in self.line_checks.values():
            lines_row.addWidget(box)
        lines_row.addStretch(1)
        self.lines_label = QLabel(objectName="muted")
        self.controls.addWidget(self.lines_label)
        self.controls.addLayout(lines_row)
        self.hydrate = ElidingComboBox(self)
        self.hydrate.currentIndexChanged.connect(self._hydrate_changed)
        self.constant = QCheckBox(self)
        self.constant.setChecked(prefs.get(pref.RESULTS_PT_CONSTANT))
        self.constant.toggled.connect(self._constant_changed)
        self.constant_t = DecimalBox(self)  # in the temperature unit shown; saved in °C
        self.constant_t.setDecimals(1)
        self.t_shown = "C"
        self._constant_units()
        self.constant_t.valueChanged.connect(self._constant_changed)
        self.constant_name = QLineEdit(self)
        self.constant_name.setText(prefs.get(pref.RESULTS_PT_CONSTANT_NAME))
        self.constant_name.textChanged.connect(self._constant_changed)
        self.labels = {key: QLabel(objectName="muted") for key in ("display", "hydrate", "constantT", "constantName")}
        form = _form()
        for key, field in (("display", self.display), ("hydrate", self.hydrate)):
            self.labels[key].setBuddy(field)
            form.addRow(self.labels[key], field)
        self.controls.addLayout(form)
        self.controls.addWidget(self.constant)
        constant_form = _form()
        for key, field in (("constantT", self.constant_t), ("constantName", self.constant_name)):
            self.labels[key].setBuddy(field)
            constant_form.addRow(self.labels[key], field)
        self.controls.addLayout(constant_form)
        self.controls.addWidget(self.markers)
        self.fixed_range = QCheckBox(self)  # the pressure axis stays put while the instant moves
        self.fixed_range.setChecked(prefs.get(pref.RESULTS_PT_FIXED_RANGE))
        self.fixed_range.toggled.connect(self._fixed_toggled)
        self.controls.addWidget(self.fixed_range)
        self.controls.addStretch(1)
        self.controls.addWidget(self.image_btn)
        # the time slider above the chart, as in Perfis
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.time_label = TimeLabel()
        self.time_title = QLabel(objectName="muted")
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 0, 8, 4)
        row.addWidget(self.time_title)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        row.addWidget(TimeUnitBox(bar))
        self.chart.layout().insertWidget(0, bar)
        self.follow = SliderFollow(self.draw)  # the chart moves with the slider
        self.slider.valueChanged.connect(self._slider_moved)
        self.kept = KeptCurves(self.plot, self.plot2)  # moving the instant only replaces the curves' data
        self.indexes: dict[str, list[tuple[rs.CaseFolder, rs.ProfileSet]]] = {line: [] for line in LINES}
        self.times: list[float] = []
        self.hydrate_read: tuple[Any, lib.Profile | None, str | None] | None = None  # (file and stamp), curve, error
        self.constant_lines: list[pg.InfiniteLine] = []  # drawn on each chart shown
        self.retranslate()

    def enabled_lines(self) -> list[str]:
        return [line for line, box in self.line_checks.items() if box.isChecked() and self.indexes.get(line)]

    # ---- choices

    def apply_units(self) -> None:
        self._constant_units()
        self.draw()  # a curve at another instant says which in its name

    def _constant_units(self) -> None:
        """The constant temperature in the unit shown (Preferências › Unidades); the charts follow by themselves."""
        self.t_shown = us.current().display_unit(HYDRATE_T) or HYDRATE_T
        self.constant_t.blockSignals(True)
        self.constant_t.setRange(*(units.convert(t, HYDRATE_T, self.t_shown) for t in CONSTANT_RANGE))
        self.constant_t.setSuffix(" " + units.label(self.t_shown))
        saved = services().prefs.get(pref.RESULTS_PT_CONSTANT_T)
        self.constant_t.setValue(units.convert(saved, HYDRATE_T, self.t_shown))
        self.constant_t.blockSignals(False)

    def _slider_moved(self, _v: int) -> None:
        if self.times:
            self.time_label.show_time(self.times[self.slider.value()])
        self.follow.moved()

    def _fixed_toggled(self, on: bool) -> None:
        services().prefs.set(pref.RESULTS_PT_FIXED_RANGE, on)
        self.draw()

    def _hydrate_changed(self) -> None:
        services().prefs.set(pref.RESULTS_PT_HYDRATE, self.hydrate.currentData() or "")
        self.draw()

    def _constant_changed(self, *_a) -> None:
        prefs = services().prefs
        prefs.set(pref.RESULTS_PT_CONSTANT, self.constant.isChecked())
        prefs.set(pref.RESULTS_PT_CONSTANT_T, units.convert(self.constant_t.value(), self.t_shown, "C"))
        prefs.set(pref.RESULTS_PT_CONSTANT_NAME, self.constant_name.text().strip())
        for w in (self.constant_t, self.constant_name):
            w.setEnabled(self.constant.isChecked())
        self.draw()

    def hydrate_profile(self) -> tuple[lib.Profile | None, str | None]:
        """The hydrate curve chosen, read again only when its file changes, and the error reading it."""
        path = self.hydrate.currentData()
        if not path:
            return None, None
        key = (path, rs.file_stamp(Path(path)))
        if self.hydrate_read is None or self.hydrate_read[0] != key:
            try:
                self.hydrate_read = (key, lib.load_profile(Path(path)), None)
            except (OSError, ValueError) as e:
                self.hydrate_read = (key, None, str(e))
        return self.hydrate_read[1], self.hydrate_read[2]

    def fill_hydrates(self) -> None:
        """The library's hydrate curves (read again with the cases: a curve saved meanwhile appears)."""
        fill_hydrates(self.hydrate)

    # ---- loading

    def reload(self) -> None:
        self.fill_hydrates()
        cases = self.page.results.selected()
        req = self.next_load()
        store = self.page.store  # shared with Perfis: what one read, the other has
        self.status.setText(tr("results.indexing") if cases else tr("results.noneSelected"))

        def work():
            return {line: [(c, store.profiles(c, line)) for c in cases] for line in LINES}

        def done(per_line) -> None:
            if req != self._load or not alive(self):
                return
            self.indexes = {line: [(c, ps) for c, ps in per_case if ps.indexes] for line, per_case in per_line.items()}
            times = sorted({t for line in LINES for _c, ps in self.indexes[line] for t in ps.times})
            current = self.times[self.slider.value()] if self.times else None
            self.times = times
            self.slider.blockSignals(True)
            self.slider.setRange(0, max(0, len(times) - 1))
            nearest = rs.nearest_instant(times, current) if current is not None else None
            self.slider.setValue(times.index(nearest) if nearest is not None else 0)
            self.slider.blockSignals(False)
            self.time_label.show_time(times[self.slider.value()] if times else None)
            for line, box in self.line_checks.items():
                box.setEnabled(bool(self.indexes[line]))
            self.status.setText("" if times else no_instants(per_line))
            self.draw()

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    # ---- drawing

    def draw(self) -> None:
        req = self.next_request()
        if not self.times:
            self.follow.drawing(req, reading=False)
            self.reset_plots()
            self.finish_plots()
            self.details.set_dataset(None)
            return
        wanted_time = self.times[self.slider.value()]
        if self.page.tabs.currentWidget() is self:
            self.page.timeline.canvas.set_cursor(wanted_time)
        sets = {line: list(self.indexes.get(line, [])) for line in self.enabled_lines()}
        comparing = any(len(per_case) > 1 for per_case in sets.values())
        hydrate, error = self.hydrate_profile()
        fixed = self.fixed_range.isChecked()  # the spans of the whole run, read with the files
        picks = profile_picks(sets, wanted_time)

        def show(datasets: list[dat.Dataset]) -> None:
            loaded = [(p.line, p.case, p.time, ds, p.profiles.ranges if fixed else {}) for p, ds in zip(picks, datasets)]
            self._render(loaded, hydrate, error, wanted_time, comparing)

        show_instants(self, req, picks, show)

    def _render(self, loaded, hydrate: lib.Profile | None, error: str | None, wanted_time: float,
                comparing: bool) -> None:
        notes = [tr("results.pt.hydrateError", error=error)] if error else []
        pairs = [(line, case, t, ds, dat.pt_columns(ds.columns), ranges) for line, case, t, ds, ranges in loaded]
        first = next(((ds, cols) for _l, _c, _t, ds, cols, _r in pairs if cols is not None), None)
        t_unit = first[0].columns[first[1][0]].unit if first else HYDRATE_T
        p_unit = first[0].columns[first[1][1]].unit if first else HYDRATE_P
        curves: list[tuple[Any, ...]] = []  # chart, xs, ys, unit, name, colour, dash, marker
        held: HeldRanges = {}
        for line, case, t, ds, cols, ranges in pairs:
            if cols is None:
                notes.append(tr("results.pt.noColumns", case=self.page.case_name(case), line=tr("xy." + line)))
                continue
            ti, pi = cols
            parts = [self.page.case_name(case)] if comparing else []
            if abs(t - wanted_time) > 1e-9:
                parts.append(tr("results.timeUsed", time=time_text(t), diff=time_text(t - wanted_time, signed=True)))
            style = self.curve_style(len(curves), case, 0, comparing)
            dashed = "dot" if line == "service" and not self.stacked() else style.dash  # dashes: hydrate, constant
            curves.append((self.target(line), [r[ti] for r in ds.rows], [r[pi] for r in ds.rows], ds.columns[pi].unit,
                           self.curve_name(line, parts), style.color, dashed, self.symbol() or style.symbol))
            hold_range(held, self.target(line), ds.columns[pi].unit, ranges.get(ds.columns[pi].name))
        layout = (self.stacked(), tuple(self.enabled_lines()), t_unit, p_unit, tr("results.pt.temperature"),
                  tr("results.pt.pressure"),
                  tuple((id(c[0]), MultiAxisPlot.axis_key(c[3], c[4]), *c[5:]) for c in curves),
                  (hydrate.name, tuple(hydrate.points())) if hydrate is not None else None,
                  (self.constant.isChecked(), self.constant_t.value(), self.t_shown, self.constant_name.text()),
                  held_key(held))
        if self.kept.same(layout):  # only the instant moved: the curves take its data, the overlays stay
            self.kept.update([(xs, ys, name) for _p, xs, ys, _u, name, *_look in curves])
        else:
            self.reset_plots(tr("results.pt.temperature"), t_unit)
            self.constant_lines = []
            drawn = [(plot, plot.add_curve(xs, ys, unit, name, color, dashed=dash, symbol=symbol))
                     for plot, xs, ys, unit, name, color, dash, symbol in curves]
            plots = [self.plot] + ([self.plot2] if self.plot2.isVisible() else [])
            for plot in plots:
                self._overlays(plot, hydrate, t_unit, p_unit)
                plot.getPlotItem().setLabel("left", tr("results.pt.pressure"), units=p_unit or None)
            self.finish_plots()
            for plot, held_ranges in held.values():
                plot.fix_y(held_ranges)
            self.kept.keep(layout, drawn)
        firsts = [ds for _l, _c, _t, ds, cols, _r in pairs if cols is not None]
        self.details.set_dataset(firsts[0] if firsts else None)
        if not notes and not curves:
            notes = [tr("results.nothingToPlot")]
        notes += unread_notes(profiles_unread(self.indexes, self.enabled_lines()))
        self.status.setText("; ".join(notes))

    def _overlays(self, plot: MultiAxisPlot, hydrate: lib.Profile | None, t_unit: str, p_unit: str) -> None:
        """The hydrate curve and the constant temperature line, dashed, in the units of the profiles."""
        if hydrate is not None and hydrate.points():
            pts = hydrate.points()
            xs = [units.convert(t, HYDRATE_T, t_unit) for t, _p in pts]
            ys = [units.convert(p, HYDRATE_P, p_unit) for _t, p in pts]
            plot.add_curve(xs, ys, p_unit, tr("results.pt.hydrateCurve", name=hydrate.name), tokens().error,
                           dashed="dash")
        if self.constant.isChecked():
            color = tokens().text  # neutral: the series and the hydrate curve keep the colours
            name = constant_name(self.constant_name.text())
            line = pg.InfiniteLine(units.convert(self.constant_t.value(), self.t_shown, t_unit), angle=90, movable=False,
                                   pen=pg.mkPen(color, width=chart_look().width, style=pen_style("dash")),
                                   label=name, labelOpts={"position": 0.08, "color": color, "movable": False})
            line.setObjectName(name)
            plot.getPlotItem().addItem(line, ignoreBounds=True)
            self.constant_lines.append(line)

    def retranslate(self) -> None:
        super().retranslate()
        self.lines_label.setText(tr("results.pt.lines"))
        for line, box in self.line_checks.items():
            box.setText(tr("xy." + line))
        for key, text in (("display", "results.display"), ("hydrate", "results.pt.hydrate"),
                          ("constantT", "results.pt.constantT"), ("constantName", "results.pt.constantName")):
            self.labels[key].setText(tr(text))
        self.hydrate.setToolTip(tr("results.pt.hydrate.tip"))
        if self.hydrate.count():
            self.hydrate.setItemText(0, tr("results.pt.hydrateNone"))
        self.constant.setText(tr("results.pt.constant"))
        self.fixed_range.setText(tr("results.fixedRange"))
        self.fixed_range.setToolTip(tr("results.pt.fixedRange.tip"))
        self.constant_name.setPlaceholderText(tr("results.pt.constantDefault"))
        for w in (self.constant_t, self.constant_name):
            w.setEnabled(self.constant.isChecked())
        self.time_title.setText(tr("results.time"))
        self.slider.setAccessibleName(tr("results.time"))


__all__ = ["PTProfilesView", "constant_name", "library_folder"]
