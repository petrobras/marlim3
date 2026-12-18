"""Resultados › Perfis pT: the profiles of a run as pressure against temperature, at one instant.

Like Perfis (the time slider above the chart, marked on the timeline; Produção and Serviço on one chart or
stacked), but each curve is the line's pressure against its temperature (``dat.pt_columns``: both at the cell
centres, else both at the boundaries). Over the curves, both dashed:

* a **hydrate curve** from the library (Biblioteca › Hidrato, ``core.library``: temperature °C × pressure
  kgf/cm², converted to the units of the profiles);
* a **constant temperature line** (°C), named as the user likes: by default WAT in English, TCD in Portuguese.
"""

from __future__ import annotations

from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QSlider, QWidget

from ..app import preferences as pref
from ..app.services import services
from ..core import dat, units
from ..core import library as lib
from ..core import results_service as rs
from ..core import unit_system as us
from ..core.i18n import tr
from . import tasks
from .charts import MultiAxisPlot, pen_style
from .design import charts as design
from .library_page import default_library
from .live import UnitAware
from .results_page import LINES, _ChartTab, _form
from .theme import tokens
from .widgets import ElidingComboBox, alive

HYDRATE_P, HYDRATE_T = lib.KINDS["hydrate"].unit, "C"  # the units of a library hydrate curve
CONSTANT_RANGE = (-100.0, 400.0)  # °C


def library_folder() -> Path:
    value = services().prefs.get(pref.LIBRARY_FOLDER)
    return Path(value) if value else default_library()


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
        self.constant_t = QDoubleSpinBox(self)  # in the temperature unit shown; saved in °C
        self.constant_t.setDecimals(1)
        self.t_shown = "C"
        self.apply_units()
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
        self.controls.addStretch(1)
        self.controls.addWidget(self.image_btn)
        # the time slider above the chart, as in Perfis
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.time_label = QLabel()
        self.time_label.setMinimumWidth(80)
        self.time_title = QLabel(objectName="muted")
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 0, 8, 4)
        row.addWidget(self.time_title)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        self.chart.layout().insertWidget(0, bar)
        self._slider_timer = QTimer(self, singleShot=True, interval=150)
        self._slider_timer.timeout.connect(self.draw)
        self.slider.valueChanged.connect(self._slider_moved)
        self.indexes: dict[str, list[tuple[rs.CaseFolder, dict[str, dat.ProfileIndex]]]] = {line: [] for line in LINES}
        self.times: list[float] = []
        self.constant_lines: list[pg.InfiniteLine] = []  # drawn on each chart shown
        self.retranslate()

    def enabled_lines(self) -> list[str]:
        return [line for line, box in self.line_checks.items() if box.isChecked() and self.indexes.get(line)]

    # ---- choices

    def apply_units(self) -> None:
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
            self.time_label.setText(f"{self.times[self.slider.value()]:.1f} s")
        self._slider_timer.start()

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

    def fill_hydrates(self) -> None:
        """The library's hydrate curves (read again with the cases: a curve saved meanwhile appears)."""
        current = self.hydrate.currentData() if self.hydrate.count() else services().prefs.get(pref.RESULTS_PT_HYDRATE)
        self.hydrate.blockSignals(True)
        self.hydrate.clear()
        self.hydrate.addItem(tr("results.pt.hydrateNone"), "")
        for path in lib.profile_files(library_folder(), "hydrate"):
            self.hydrate.addItem(path.stem, str(path))
        self.hydrate.setCurrentIndex(max(0, self.hydrate.findData(current)))
        self.hydrate.blockSignals(False)

    # ---- loading

    def reload(self) -> None:
        self.fill_hydrates()
        cases = self.page.results.selected()
        req = self.next_load()
        self.status.setText(tr("results.indexing") if cases else tr("results.noneSelected"))

        def work():
            return {line: [(c, rs.index_profiles(c.of("profile", line))) for c in cases] for line in LINES}

        def done(per_line) -> None:
            if req != self._load or not alive(self):
                return
            self.indexes = {line: [(c, idx) for c, idx in per_case if idx] for line, per_case in per_line.items()}
            times = sorted({i.time for line in LINES for _c, idx in self.indexes[line]
                            for pi in idx.values() for i in pi.instants})
            current = self.times[self.slider.value()] if self.times else None
            self.times = times
            self.slider.blockSignals(True)
            self.slider.setRange(0, max(0, len(times) - 1))
            nearest = rs.nearest_instant(times, current) if current is not None else None
            self.slider.setValue(times.index(nearest) if nearest is not None else 0)
            self.slider.blockSignals(False)
            self.time_label.setText(f"{times[self.slider.value()]:.1f} s" if times else "")
            for line, box in self.line_checks.items():
                box.setEnabled(bool(self.indexes[line]))
            self.status.setText("" if times else tr("results.noProfiles"))
            self.draw()

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    # ---- drawing

    def draw(self) -> None:
        req = self.next_request()
        if not self.times:
            self.reset_plots()
            self.finish_plots()
            self.details.set_dataset(None)
            return
        wanted_time = self.times[self.slider.value()]
        if self.page.tabs.currentWidget() is self:
            self.page.timeline.canvas.set_cursor(wanted_time)
        indexes = {line: list(self.indexes.get(line, [])) for line in self.enabled_lines()}
        comparing = any(len(per_case) > 1 for per_case in indexes.values())
        hydrate_path = self.hydrate.currentData()
        cache = self.page.cache
        self.status.setText(tr("results.loading"))

        def work():
            out = []
            for line, per_case in indexes.items():
                for case, idx in per_case:
                    pairs = [(f, i.time) for f, pi in idx.items() for i in pi.instants]
                    if not pairs:
                        continue
                    t = rs.nearest_instant(sorted({p[1] for p in pairs}), wanted_time)
                    f = next(Path(p) for p, tt in pairs if tt == t)
                    out.append((line, case, t, cache.get(f, t)))
            hydrate, error = None, None
            if hydrate_path:
                try:
                    hydrate = lib.load_profile(Path(hydrate_path))
                except (OSError, ValueError) as e:
                    error = str(e)
            return out, hydrate, error

        def done(result) -> None:
            if req != self._request or not alive(self):
                return  # an older answer never replaces the current choice
            self._render(*result, wanted_time, comparing)

        tasks.run(work, done, lambda e: self.status.setText(str(e)), owner=self)

    def _render(self, loaded, hydrate: lib.Profile | None, error: str | None, wanted_time: float,
                comparing: bool) -> None:
        notes = [tr("results.pt.hydrateError", error=error)] if error else []
        pairs = [(line, case, t, ds, dat.pt_columns(ds.columns)) for line, case, t, ds in loaded]
        first = next(((ds, cols) for _l, _c, _t, ds, cols in pairs if cols is not None), None)
        t_unit = first[0].columns[first[1][0]].unit if first else HYDRATE_T
        p_unit = first[0].columns[first[1][1]].unit if first else HYDRATE_P
        self.reset_plots(tr("results.pt.temperature"), t_unit)
        self.constant_lines = []
        n = 0
        for line, case, t, ds, cols in pairs:
            if cols is None:
                notes.append(tr("results.pt.noColumns", case=self.page.case_name(case), line=tr("xy." + line)))
                continue
            ti, pi = cols
            parts = [self.page.case_name(case)] if comparing else []
            if abs(t - wanted_time) > 1e-9:
                parts.append(tr("results.timeUsed", time=f"{t:.1f}", diff=f"{t - wanted_time:+.1f}"))
            style = self.curve_style(n, case, 0, comparing)
            dashed = "dot" if line == "service" and not self.stacked() else style.dash  # dashes: hydrate, constant
            self.target(line).add_curve([r[ti] for r in ds.rows], [r[pi] for r in ds.rows], ds.columns[pi].unit,
                                        self.curve_name(line, parts), style.color, dashed=dashed,
                                        symbol=self.symbol() or style.symbol)
            n += 1
        plots = [self.plot] + ([self.plot2] if self.plot2.isVisible() else [])
        for plot in plots:
            self._overlays(plot, hydrate, t_unit, p_unit)
            plot.getPlotItem().setLabel("left", tr("results.pt.pressure"), units=p_unit or None)
        self.finish_plots()
        firsts = [ds for _l, _c, _t, ds, cols in pairs if cols is not None]
        self.details.set_dataset(firsts[0] if firsts else None)
        self.status.setText("; ".join(notes) if notes else ("" if n else tr("results.nothingToPlot")))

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
                                   pen=pg.mkPen(color, width=design.LINE_WIDTH, style=pen_style("dash")),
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
        self.constant_name.setPlaceholderText(tr("results.pt.constantDefault"))
        for w in (self.constant_t, self.constant_name):
            w.setEnabled(self.constant.isChecked())
        self.time_title.setText(tr("results.time"))
        self.slider.setAccessibleName(tr("results.time"))


__all__ = ["PTProfilesView", "constant_name", "library_folder"]
