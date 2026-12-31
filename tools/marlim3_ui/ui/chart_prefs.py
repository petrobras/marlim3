"""The look of the charts (``design.charts.ChartLook``): kept in the preferences, chosen in Preferências › Gráficos.

``load(prefs)`` makes the saved look current (at start); ``choose(prefs, look)`` saves it, makes it current and tells
every widget, as a change of theme does. ``ChartsCard`` is the section's form, with a chart that shows the choices.
"""

from __future__ import annotations

import math
from dataclasses import replace
from functools import partial

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QColorDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
    QVBoxLayout, QWidget,
)

from ..app import preferences as pref
from ..core.i18n import tr
from . import theme
from .charts import MultiAxisPlot, series_style
from .components.icon_label import IconLabel
from .components.number_field import DecimalBox
from .design import charts as design
from .live import Retranslatable, Themed, broadcast_theme

STRIP = QSize(18 * design.CUSTOM_COLORS, 16)
SHOWN = 6  # curves of the example
SAMPLES = 60
EXAMPLE_HEIGHT = 230


def read(prefs: pref.Preferences | None) -> design.ChartLook:
    """The look saved; what cannot be used is left at its default."""
    if prefs is None:
        return design.ChartLook()
    colors = tuple(c for c in prefs.get(pref.CHART_COLORS) if design.valid_color(c))[:design.CUSTOM_COLORS]
    chosen = prefs.get(pref.CHART_PALETTE)
    if chosen not in design.CHOICES or (chosen == design.CUSTOM and not colors):
        chosen = design.MARLIM
    width = prefs.get(pref.CHART_LINE)
    width = min(max(width, design.LINE_WIDTHS[0]), design.LINE_WIDTHS[1]) if math.isfinite(width) else design.LINE_WIDTH
    return design.ChartLook(chosen, colors, width, prefs.get(pref.CHART_GRID))


def load(prefs: pref.Preferences | None) -> design.ChartLook:
    """Make the saved look current (no broadcast: the widgets are being built)."""
    look = theme.state().charts = read(prefs)
    return look


def choose(prefs: pref.Preferences | None, look: design.ChartLook) -> None:
    if look == theme.chart_look():
        return
    if prefs is not None:
        prefs.set(pref.CHART_PALETTE, look.palette)
        prefs.set(pref.CHART_COLORS, list(look.custom))
        prefs.set(pref.CHART_LINE, look.width)
        prefs.set(pref.CHART_GRID, look.grid)
    theme.state().charts = look
    broadcast_theme()  # every chart takes its colours again


def strip(colors: tuple[str, ...], size: QSize = STRIP) -> QIcon:
    """The colours side by side."""
    pm = QPixmap(size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor(128, 128, 128, 90))
    wide = size.width() / len(colors)
    for i, color in enumerate(colors):
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(i * wide + 1, 1, wide - 3, size.height() - 2), 3, 3)
    p.end()
    return QIcon(pm)


class ChartsCard(Retranslatable, Themed, QWidget):
    """The palettes with their colours, the user's own colours, the lines, the grid, and an example; applied at once."""

    def __init__(self, prefs: pref.Preferences | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.prefs = prefs
        self.palette_label = QLabel()
        self.group = QButtonGroup(self)
        self.choices = {key: QRadioButton() for key in design.CHOICES}
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        for i, (key, button) in enumerate(self.choices.items()):
            button.setIconSize(STRIP)
            button.clicked.connect(partial(self._palette_chosen, key))
            self.group.addButton(button)
            grid.addWidget(button, i // 2, i % 2)
        grid.setColumnStretch(1, 1)
        self.custom_row = QWidget()
        row = QHBoxLayout(self.custom_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.custom_label = QLabel(objectName="muted")
        row.addWidget(self.custom_label)
        self.color_buttons = [QPushButton() for _ in range(design.CUSTOM_COLORS)]
        for n, color_button in enumerate(self.color_buttons):
            color_button.setIconSize(QSize(28, 16))
            color_button.clicked.connect(partial(self._pick, n))
            row.addWidget(color_button)
        row.addStretch(1)
        self.warning = IconLabel(objectName="muted", wrap=True)
        self.width_label = QLabel()
        self.line_width = DecimalBox()
        self.line_width.setRange(*design.LINE_WIDTHS)
        self.line_width.setSingleStep(0.5)
        self.line_width.setDecimals(1)
        self.line_width.setSuffix(" px")
        self.line_width.valueChanged.connect(lambda v: self._changed(replace(self.look(), width=v)))
        self.width_label.setBuddy(self.line_width)
        self.grid = QCheckBox()
        self.grid.toggled.connect(lambda on: self._changed(replace(self.look(), grid=on)))
        lines = QHBoxLayout()
        for part in (self.width_label, self.line_width, self.grid):
            lines.addWidget(part)
        lines.insertSpacing(2, 16)
        lines.addStretch(1)
        self.example_label = QLabel(objectName="muted")
        self.example = MultiAxisPlot(export_name="exemplo")
        self.example.setFixedHeight(EXAMPLE_HEIGHT)
        self.note = QLabel(objectName="muted", wordWrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.palette_label)
        lay.addLayout(grid)
        for w in (self.custom_row, self.warning):
            lay.addWidget(w)
        lay.addLayout(lines)
        for w in (self.example_label, self.example, self.note):
            lay.addWidget(w)
        self.retranslate()

    def look(self) -> design.ChartLook:
        return theme.chart_look()

    def _changed(self, look: design.ChartLook) -> None:
        choose(self.prefs, look)
        self.fill()  # when the card is not in a window yet, no broadcast reaches it

    def _palette_chosen(self, key: str) -> None:
        look = self.look()
        colors = look.custom
        if key == design.CUSTOM and len(colors) < design.CUSTOM_COLORS:  # the user's own start from the ones in use
            colors = design.first_custom(theme.tokens().name, look)
        self._changed(replace(look, palette=key, custom=colors))

    def _pick(self, n: int) -> None:
        colors = list(self.look().custom)
        color = QColorDialog.getColor(QColor(colors[n]), self, tr("charts.color", number=n + 1))
        if color.isValid():
            colors[n] = color.name()
            self._changed(replace(self.look(), custom=tuple(colors)))

    def fill(self) -> None:
        """The choices in force and the example with them."""
        look, tokens = self.look(), theme.tokens()
        for key, button in self.choices.items():
            button.setIcon(strip(design.palette(tokens.name, replace(look, palette=key)) if key != design.CUSTOM
                                 else look.custom or design.first_custom(tokens.name, look)))
        self.choices[look.palette].setChecked(True)
        custom = look.palette == design.CUSTOM
        self.custom_row.setVisible(custom)
        faint = []
        for n, (color_button, color) in enumerate(zip(self.color_buttons, look.custom)):
            color_button.setIcon(strip((color,), QSize(28, 16)))
            if design.contrast(color, tokens.surface) < design.SEEN:
                faint.append(str(n + 1))
        self.warning.setVisible(custom and bool(faint))
        self.warning.set_message("warning", tr("charts.faint", numbers=", ".join(faint)) if faint else "")
        for field in (self.line_width, self.grid):
            field.blockSignals(True)
        self.line_width.setValue(look.width)
        self.grid.setChecked(look.grid)
        for field in (self.line_width, self.grid):
            field.blockSignals(False)
        self._draw()

    def _draw(self) -> None:
        self.example.reset(tr("charts.example.x"), "h")
        xs = [i * 10 / SAMPLES for i in range(SAMPLES + 1)]
        for n in range(SHOWN):
            style = series_style(n)
            ys = [40 - 5 * n + 6 * math.exp(-x / 4) * math.cos(1.6 * x + n) for x in xs]
            curve = self.example.add_curve(xs[::4] if style.symbol else xs, ys[::4] if style.symbol else ys, "bar",
                                           tr("charts.series", number=n + 1), style.color, style.dash, style.symbol)
            curve.setZValue(-n)
        self.example.finish()

    def apply_theme(self) -> None:
        self.fill()

    def retranslate(self) -> None:
        self.palette_label.setText(tr("charts.palette"))
        for key, button in self.choices.items():
            button.setText(tr(f"charts.palette.{key}"))
            button.setToolTip(tr(f"charts.palette.{key}.tip"))
        self.custom_label.setText(tr("charts.colors"))
        for n, color_button in enumerate(self.color_buttons):
            color_button.setToolTip(tr("charts.color", number=n + 1))
            color_button.setAccessibleName(tr("charts.color", number=n + 1))
        self.width_label.setText(tr("charts.lineWidth"))
        self.grid.setText(tr("charts.grid"))
        self.grid.setToolTip(tr("charts.grid.tip"))
        self.example_label.setText(tr("charts.example"))
        self.example.setAccessibleName(tr("charts.example"))
        self.note.setText(tr("charts.note"))
        self.fill()
