"""Tramo › XY: controls, projections, colouring, ambient chart, PNG/SVG."""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, Themed
from ...core import ambient, geometry, summary
from ...core.i18n import tr
from ..charts import MultiAxisPlot, series_color
from ..overview.xy_view import XYOptions, XYPanel, trend_marks_icon
from ..controller import line as line_of
from ..plotting import save_image_dialog, submenu
from ..components.icon_label import IconLabel
from ..components.multi_select import MultiSelect
from ..components.number_field import DecimalBox
from ..widgets import FlowLayout, LazyRefresh, Panel, PaneSplitter, ghost_button, icon_button


def _pair(label: QWidget, field: QWidget) -> QWidget:
    """A label and its field, or two check boxes, kept on the same line when the bar wraps."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(label)
    lay.addWidget(field)
    return w


class AmbientChart(Retranslatable, LazyRefresh, Panel):
    """Second chart, always against measured length, one Y axis per unit (service dashed).

    Check boxes choose the lines (Produção, Serviço) and which part of them (Poço, Linha), split where Resumo
    splits them: where the ducts in the well end, or at the wellhead valves when none tells.
    """

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(tr("ambient.title"), parent)
        self.controller = controller
        self.selected = set(ambient.DEFAULT_SELECTION)
        # one "Séries ▾" menu (ambient conditions, then walls) and a chip per chosen series
        self.series = MultiSelect(tr("ambient.series"),
                                  ([(k, tr("ambient." + k)) for k in ambient.AMBIENT_FIELDS],
                                   [(k, tr("ambient." + k)) for k in ambient.WALL_FIELDS]), self.selected)
        self.series.changed.connect(self._chosen)
        self.prod_cb, self.serv_cb, self.well_cb, self.line_cb = (QCheckBox(checked=True) for _ in range(4))
        for box in (self.prod_cb, self.serv_cb, self.well_cb, self.line_cb):
            box.toggled.connect(self.rebuild)
        choices = QWidget()  # one row while it fits, else the check boxes over the series
        flow = FlowLayout(choices)
        flow.setContentsMargins(0, 0, 0, 0)
        flow.addWidget(_pair(self.prod_cb, self.serv_cb))
        flow.addWidget(_pair(self.well_cb, self.line_cb))
        flow.addWidget(self.series)
        box_row = QWidget()
        bl = QHBoxLayout(box_row)
        bl.setContentsMargins(8, 4, 8, 0)
        self.export_btn = icon_button("image")  # as on the XY toolbar
        self.export_btn.clicked.connect(lambda: save_image_dialog(self, self.plot.getPlotItem(), "ambiente.png"))
        bl.addWidget(choices, 1)
        bl.addWidget(self.export_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.plot = MultiAxisPlot(export_name="ambiente")
        self.note = IconLabel(objectName="muted", wrap=True)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(8, 0, 8, 8)
        lay.addWidget(box_row)
        lay.addWidget(self.plot, 1)
        lay.addWidget(self.note)
        self.body_layout.addWidget(content)
        self.retranslate()

    def retranslate(self) -> None:
        self.set_title(tr("ambient.title"))
        self.series.set_title(tr("ambient.series"))
        for key in ambient.AMBIENT_FIELDS + ambient.WALL_FIELDS:
            self.series.set_text(key, tr("ambient." + key))
        for box, key in ((self.prod_cb, "xy.production"), (self.serv_cb, "xy.service"), (self.well_cb, "ambient.well"),
                         (self.line_cb, "ambient.line")):
            box.setText(tr(key))
        self.line_cb.setToolTip(tr("ambient.line.tip"))
        self.export_btn.setToolTip(tr("export.image"))
        self.export_btn.setAccessibleName(tr("export.image"))
        self.rebuild()

    def _chosen(self, keys: set[str]) -> None:
        self.selected = set(keys)
        self.rebuild()

    def rebuild(self) -> None:
        self.request_refresh()

    def refresh(self) -> None:
        self.plot.reset(tr("xy.axis.md"), "m")
        self.note.setText("")
        c = self.controller
        value = c.model if c.has_document and c.doc.visual_ok else None  # its keys are Portuguese in any model
        if not isinstance(value, dict):
            return
        prod, serv = line_of(c, geometry.PRODUCTION), line_of(c, geometry.SERVICE)
        wells = summary.wells(value, prod, serv)
        self.serv_cb.setEnabled(serv.usable)
        self.well_cb.setEnabled(any(wells))
        self.well_cb.setToolTip(tr("ambient.well.tip" if any(wells) else "ambient.noWell"))
        windows = [(line, ambient.window(line.total_length, well, self.well_cb.isChecked(), self.line_cb.isChecked()))
                   for line, well, box in ((prod, wells[0], self.prod_cb), (serv, wells[1], self.serv_cb))
                   if line.usable and box.isChecked()]
        issues = []
        keys = [k for k in ambient.AMBIENT_FIELDS + ambient.WALL_FIELDS if k in self.selected]
        for n, key in enumerate(keys):
            color = series_color(n)
            for line, window in windows:
                if window is None:
                    continue
                s = ambient.within(ambient.series(line, key), *window)
                issues += s.issues
                if not any(not math.isnan(v) for v in s.values):
                    continue
                name = f"{tr('ambient.' + key)} · {tr('xy.production') if line is prod else tr('xy.service')}"
                self.plot.add_curve(s.s, s.values, ambient.UNITS.get(key, ""), name, color, dashed=line is serv)
        self.plot.finish()
        if issues:
            self.note.set_message("warning", "; ".join(issues[:4]))


class FullXYView(Retranslatable, Themed, QWidget):
    """XY with its controls above the plot, and the ambient chart below; both panes collapse."""

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.options = XYOptions()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # One compact toolbar: the lines, Projeção and Cor in view; the rarer choices under ⋯ (also in the
        # chart's right-click menu); fit and export as icons.
        bar = QWidget(objectName="chartToolbar")
        b = FlowLayout(bar)
        b.setContentsMargins(8, 4, 8, 0)
        self.prod_cb = QCheckBox(tr("xy.production"), checked=True)
        self.serv_cb = QCheckBox(tr("xy.service"), checked=True)
        self.projection = QComboBox()
        for key in ("xy", "md", "tvd"):
            self.projection.addItem(tr("xy.proj." + key), key)
        self.xref = DecimalBox(minimum=-1e9, maximum=1e9, decimals=3, prefix="Xref ")
        self.yref = DecimalBox(minimum=-1e9, maximum=1e9, decimals=3, prefix="Yref ")
        self.color = QComboBox()
        for key in ("line", "section", "temperature", "roughness", "diameter"):
            self.color.addItem(tr("xy.color." + key), key)
        for combo in (self.projection, self.color):  # as wide as their longest choice, so the bar stays one row
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.more_menu = QMenu(self)
        self.mirror_cb = self.more_menu.addAction(tr("xy.mirror"))
        self.cells_cb = self.more_menu.addAction(tr("xy.cells"))
        self.equal_cb = self.more_menu.addAction(tr("xy.equal"))
        for a in (self.mirror_cb, self.cells_cb, self.equal_cb):
            a.setCheckable(True)
        self.fit_btn = icon_button("fit", tr("xy.menu.fit"))
        self.more_btn = icon_button("more", tr("xy.more"))
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_btn.setMenu(self.more_menu)
        self.export_btn = icon_button("image", tr("export.image"))
        self.trends_btn = ghost_button("", tr("xy.trends"))  # the trend points (tendP, tendS) on the lines
        self.trends_btn.setCheckable(True)
        self.trends_btn.setIcon(trend_marks_icon())
        self.trends_btn.setIconSize(QSize(18, 18))
        tools = QWidget()
        tl = QHBoxLayout(tools)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(2)
        for w in (self.trends_btn, self.fit_btn, self.more_btn, self.export_btn):
            tl.addWidget(w)
        self.projection_label, self.color_label = QLabel(tr("xy.projection")), QLabel(tr("xy.colorBy"))
        for w in (self.prod_cb, self.serv_cb, _pair(self.projection_label, self.projection), self.xref,
                  self.yref, _pair(self.color_label, self.color)):
            b.addWidget(w)
        b.add_trailing(tools)
        self.xy = XYPanel(controller, options=self.options)
        self.fit_btn.clicked.connect(self.xy.fit)
        self.xy.body_layout.insertWidget(0, bar)
        self.bar = bar
        self.ambient = AmbientChart(controller)
        self.split = PaneSplitter(Qt.Orientation.Vertical, self)  # in place before the panes (see DocumentTab)
        lay.addWidget(self.split, 1)
        self.split.add_pane("xy", self.xy, 3)
        self.split.add_pane("ambient", self.ambient, 2)
        for w in (self.prod_cb, self.serv_cb, self.mirror_cb, self.cells_cb, self.equal_cb, self.trends_btn):
            w.toggled.connect(self._changed)  # check boxes and the ⋯ menu's checkable actions alike
        for w in (self.projection, self.color):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.xref, self.yref):
            w.valueChanged.connect(self._changed)
        self.export_btn.clicked.connect(lambda: save_image_dialog(self, self.xy.plot.getPlotItem(), "xy.png"))
        controller.changed.connect(self.ambient.rebuild)
        self.xy.plot.add_menu_extender(self._extend_menu)
        self._changed()

    def _extend_menu(self, menu, _scene_pos) -> None:
        """Projeção, Coloração and the cell boundaries, the same choices as the bar above."""
        for title_key, combo in (("xy.projection", self.projection), ("xy.colorBy", self.color)):
            sub = submenu(menu, tr(title_key).rstrip(": "))
            for i in range(combo.count()):
                a = sub.addAction(combo.itemText(i), lambda i=i, c=combo: c.setCurrentIndex(i))
                a.setCheckable(True)
                a.setChecked(i == combo.currentIndex())
        menu.addAction(self.cells_cb)

    def retranslate(self) -> None:
        """Every label of the toolbar and of its ⋯ menu, in the new language (the choices stay)."""
        self.prod_cb.setText(tr("xy.production"))
        self.serv_cb.setText(tr("xy.service"))
        self.projection_label.setText(tr("xy.projection"))
        self.color_label.setText(tr("xy.colorBy"))
        for combo, prefix in ((self.projection, "xy.proj."), (self.color, "xy.color.")):
            for i in range(combo.count()):
                combo.setItemText(i, tr(prefix + combo.itemData(i)))
        for action, key in ((self.mirror_cb, "xy.mirror"), (self.cells_cb, "xy.cells"), (self.equal_cb, "xy.equal")):
            action.setText(tr(key))
        for button, key in ((self.trends_btn, "xy.trends"), (self.fit_btn, "xy.menu.fit"), (self.more_btn, "xy.more"),
                            (self.export_btn, "export.image")):
            button.setToolTip(tr(key))
            button.setAccessibleName(tr(key))

    def apply_theme(self) -> None:
        self.trends_btn.setIcon(trend_marks_icon())  # the line colours of the new theme
        self.ambient.rebuild()  # the charts restyle themselves; the curves follow the new colours

    def _changed(self, *_a) -> None:
        tvd = self.projection.currentData() == "tvd"
        self.xref.setVisible(tvd)
        self.yref.setVisible(tvd)
        self.options = replace(
            self.options, show_production=self.prod_cb.isChecked(), show_service=self.serv_cb.isChecked(),
            projection=self.projection.currentData(), xref=self.xref.value(), yref=self.yref.value(),
            mirror_service=self.mirror_cb.isChecked(), cell_bounds=self.cells_cb.isChecked(),
            equal_scale=self.equal_cb.isChecked(), color=self.color.currentData(),
            trends=self.trends_btn.isChecked())
        self.xy.color_note = ""
        self.xy.set_options(self.options)
        self.ambient.rebuild()
