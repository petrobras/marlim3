"""Resultados › Análise paramétrica: the cases of a parametric analysis run, ``core.parametric``.

A result (VFP run, ``tipoAP`` 1: bottomhole pressure, wellhead temperature; standard run, ``tipoAP`` 0: any
value of the cases' steady-state summaries) against one swept parameter (X), one curve per combination of the
values chosen for the other parameters. By default X is the liquid rate when it is swept (else the first swept
parameter), the next swept parameter draws all its values (the family of curves) and the others hold their first
value. The profiles of each case are in Perfis paramétricos (``results_parametric_profiles``).

Data: every case, with its parameters and results (failed cases empty).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QListWidget, QListWidgetItem, QWidget

from ..core import dat
from ..core import parametric as pm
from ..core import unit_system as us
from ..core.i18n import tr
from . import tasks
from .live import UnitAware
from .results_page import _ChartTab, _form
from .widgets import ElidingComboBox, alive, plain

MAX_CURVES = 48  # more would hide each other; the rest wait for a narrower choice
LIST_ROWS = 4  # rows a value list shows before it scrolls


def result_name(info: pm.Result) -> str:
    return info.name or tr("parametric.result." + info.key)


def as_dataset(table: pm.ParametricTable) -> dat.Dataset:
    """The table as a ``dat.Dataset``, so Dados shows it (and exports it as CSV) like any result file."""
    names = {key: result_name(info) for key, info in table.info.items()}
    names["#"] = tr("parametric.case")
    columns = [dat.Column(f"{names.get(n, n)} ({u})" if u and u != "-" else names.get(n, n), u, "")
               for n, u in table.columns()]
    ds = dat.Dataset(table.file, Path(table.file).name, "parametric", "unknown", columns, table.table_rows())
    ds.partial, ds.error = table.partial, table.error
    return ds


def default_x(table: pm.ParametricTable) -> int:
    """The liquid rate when it is swept (the X of a VFP curve), else the first swept parameter."""
    swept = [k for k, p in enumerate(table.parameters) if len(p.values) > 1]
    liquid = [k for k in swept if "liq" in dat.fold(table.parameters[k].name.rpartition(" · ")[2])]
    return (liquid or swept or [0])[0]


def default_result(table: pm.ParametricTable) -> str | None:
    """The bottomhole pressure: VFP ``bhp``, or the summary's pressure at the start of the line (P_INI_TUB)."""
    keys = list(table.info)
    return next((k for k in keys if k == "bhp" or dat.fold(k).startswith("p_ini")), keys[0] if keys else None)


def profile_xy(ds: dat.Dataset, name: str) -> tuple[list[float], list[float]] | None:
    """Column ``name`` of a profile against the length at the same place (boundaries or cell centres)."""
    yi = ds.column_index(lambda n: n == name)
    if yi < 0:
        return None
    loc = ds.columns[yi].location
    lengths = [i for i, c in enumerate(ds.columns) if dat.is_length_column(c.name)]
    xi = next((i for i in lengths if ds.columns[i].location == loc), lengths[0] if lengths else -1)
    if xi < 0:
        return None
    rows = [r for r in ds.rows if len(r) > max(xi, yi)]
    return [r[xi] for r in rows], [r[yi] for r in rows]


def pick_file(files: list[Path]) -> Path | None:
    """The table of a VFP run, else the cases of a standard one (a VFP run writes ``relacaoAP.dat`` too)."""
    table = [f for f in files if f.name.casefold() == pm.TABLE_FILE.casefold()]
    found = table or files
    return found[0] if found else None


def _unit(unit: str | None, name: str) -> str:
    """`` (bar)``: the unit a parameter or result is shown in; nothing when it has none."""
    return f" ({us.current().shown(unit, name)})" if unit and unit != "-" else ""


def _value(v: float, unit: str | None, name: str) -> str:
    return f"{us.current().to_display(v, unit, name) if unit and unit != '-' else v:g}"


class ParametricView(UnitAware, _ChartTab):
    def __init__(self, page):
        super().__init__(page, legend_top=True)
        self.display.hide()  # one chart: Exibição (same chart or stacked) does not apply
        self.table: pm.ParametricTable | None = None
        self.lists: dict[int, QListWidget] = {}
        self.combos: dict[str, ElidingComboBox] = {}
        self.labels: dict[str, QLabel] = {}
        form = _form()
        for key in ("file", "result", "x"):  # file: several tables when cases are compared
            combo = self.combos[key] = ElidingComboBox(self)
            label = self.labels[key] = QLabel(objectName="muted")
            label.setBuddy(combo)
            form.addRow(label, combo)
        self.file, self.result, self.x_axis = (self.combos[k] for k in ("file", "result", "x"))
        self.file.currentIndexChanged.connect(self._read)
        self.x_axis.currentIndexChanged.connect(self._x_changed)
        self.result.currentIndexChanged.connect(self.draw)
        self.controls.addLayout(form)
        self.count = QLabel(objectName="muted")
        self.count.setWordWrap(True)
        self.curves_title = QLabel(objectName="muted")
        self.curves_title.setWordWrap(True)
        self.controls.addWidget(self.curves_title)
        self.values_form = _form()
        self.values_host = QWidget()
        self.values_host.setLayout(self.values_form)
        self.controls.addWidget(self.values_host)
        self.controls.addWidget(self.count)
        self.controls.addWidget(self.markers)
        self.controls.addStretch(1)
        self.controls.addWidget(self.image_btn)
        self.retranslate()

    # ---- loading

    def reload(self) -> None:
        current = self.file.currentData()
        self.file.blockSignals(True)
        self.file.clear()
        for case in self.page.results.selected():
            f = pick_file(case.of("parametric"))
            if f is not None:
                self.file.addItem(f"{self.page.case_name(case)} · {f.name}", str(f))
        i = self.file.findData(current)
        self.file.setCurrentIndex(i if i >= 0 else 0)
        self.file.blockSignals(False)
        self._read()

    def _read(self) -> None:
        path = self.file.currentData()
        req = self.next_load()
        if not path:
            self.table = None
            self._fill()
            return

        def done(table: pm.ParametricTable) -> None:
            if req != self._load or not alive(self):  # ``_load``: the counter of ``next_load``
                return
            same = self.table is not None and [p.raw for p in self.table.parameters] == [
                p.raw for p in table.parameters]
            self.table = table
            self._fill(keep=same)

        tasks.run(lambda: pm.read(path), done, lambda e: self.status.setText(str(e)), owner=self)

    @staticmethod
    def _refill(combo: ElidingComboBox, items: list[tuple[str, object]], keep: bool, default: object = None) -> None:
        current = combo.currentData()
        combo.clear()
        for text, data in items:
            combo.addItem(text, data)
        wanted = current if keep and combo.findData(current) >= 0 else default
        combo.setCurrentIndex(max(0, combo.findData(wanted)))

    def _fill(self, keep: bool = False) -> None:
        """The choices for the table loaded (kept when its parameters are), then the value lists and Data."""
        table = self.table
        for combo in self.combos.values():
            if combo is not self.file:
                combo.blockSignals(True)
        if table is None:
            for key in ("result", "x"):
                self.combos[key].clear()
        else:
            self._refill(self.result, [(result_name(r) + _unit(r.unit, result_name(r)), k)
                                       for k, r in table.info.items()], keep, default_result(table))
            self._refill(self.x_axis, [(p.name + _unit(p.unit, p.name), k) for k, p in enumerate(table.parameters)],
                         keep, default_x(table))
        for combo in self.combos.values():
            combo.blockSignals(False)
        for w in (self.file, self.labels["file"]):
            w.setVisible(self.file.count() > 1)
        self._value_lists(keep)
        self.details.set_dataset(as_dataset(table) if table is not None else None)
        self.draw()

    def _x_changed(self) -> None:
        self._value_lists(keep=True)
        self.draw()

    def _value_lists(self, keep: bool) -> None:
        """One check list per swept parameter (but X on the results chart): its values drawn. The first list
        starts with all its values (the family of curves), the others with their first one."""
        kept = {k: self.chosen_values(k) for k in self.lists} if keep else {}
        while self.values_form.rowCount():
            self.values_form.removeRow(0)
        self.lists = {}
        table = self.table
        x = self.x_axis.currentData()
        if table is None or x is None:
            self.curves_title.hide()
            return
        family = True
        for k, p in enumerate(table.parameters):
            if k == x or len(p.values) < 2:
                continue
            lw = QListWidget()
            lw.setAccessibleName(p.name)
            wanted = kept.get(k) or (p.values if family else p.values[:1])
            family = False
            for v in p.values:
                item = QListWidgetItem(_value(v, p.unit, p.name))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if v in wanted else Qt.CheckState.Unchecked)
                item.setData(Qt.ItemDataRole.UserRole, v)
                lw.addItem(item)
            lw.setMaximumHeight(lw.sizeHintForRow(0) * min(LIST_ROWS, len(p.values)) + 2 * lw.frameWidth() + 2)
            lw.itemChanged.connect(lambda _i: self.draw())
            label = plain(QLabel(p.name + _unit(p.unit, p.name), objectName="muted"))
            label.setWordWrap(True)
            label.setBuddy(lw)
            self.values_form.addRow(label, lw)
            self.lists[k] = lw
        self.values_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.curves_title.setText(tr("parametric.curves"))
        self.curves_title.setVisible(bool(self.lists))

    def chosen_values(self, k: int) -> list[float]:
        lw = self.lists[k]
        return [lw.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lw.count())
                if lw.item(i).checkState() == Qt.CheckState.Checked]

    # ---- drawing

    def draw(self) -> None:
        self.next_request()
        table = self.table
        if table is None or self.result.currentData() is None:
            self.reset_plots()
            error = table.error if table is not None else None
            self.status.setText(tr("parametric.none") if not self.file.count() else error or "")
            self.count.setText("")
            self.finish_plots()
            return
        self._status(table)
        self._draw_results(table)

    def _status(self, table: pm.ParametricTable) -> None:
        failed = sum(table.failed)
        kind = table.format if table.mode == "vfp" else tr("parametric.standard")
        bits = [tr("parametric.cases", count=table.cases, format=kind or "—")]
        if failed:
            bits.append(tr("parametric.failed", count=failed))
        if table.partial or table.error:
            bits.append(tr("results.partial", rows=1) if table.partial else str(table.error))
        self.status.setText(" · ".join(bits))

    def _count(self, total: int) -> None:
        self.count.setText(tr("parametric.curveCount", count=total) if total <= MAX_CURVES
                           else tr("parametric.tooMany", count=total, shown=MAX_CURVES))

    def _draw_results(self, table: pm.ParametricTable) -> None:
        x, result = self.x_axis.currentData(), self.result.currentData()
        p = table.parameters[x]
        self.reset_plots(p.name, p.unit if p.unit != "-" else "")
        chosen = {k: self.chosen_values(k) for k in self.lists}
        curves = pm.curves(table, x, result, chosen)
        info = table.info[result]
        varying = {k for k, values in chosen.items() if len(values) > 1}  # the legend names only these
        for n, curve in enumerate(curves[:MAX_CURVES]):
            style = self.curve_style(n, None, 0, False)
            label = pm.curve_label(table, curve, only=varying)
            self.plot.add_curve(curve.xs, curve.ys, info.unit, label or result_name(info), style.color,
                                dashed=style.dash, symbol=self.symbol() or style.symbol)
        self.plot.getPlotItem().setLabel("left", result_name(info), units=info.unit or None)
        self.finish_plots()
        self._count(len(curves))

    def apply_units(self) -> None:
        self._fill(keep=True)  # the choices and value lists name the units now shown

    def retranslate(self) -> None:
        super().retranslate()
        for key, text in (("file", "results.file"), ("result", "parametric.result"), ("x", "parametric.x")):
            self.labels[key].setText(tr(text))
        self.curves_title.setText(tr("parametric.curves"))
        if self.table is not None:
            self._fill(keep=True)


__all__ = ["ParametricView", "as_dataset", "default_result", "default_x", "pick_file", "profile_xy"]
