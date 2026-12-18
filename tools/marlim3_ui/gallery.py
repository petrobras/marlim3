"""Design-system gallery: every token, type role, icon and component in one window.

Run (from tools/)::

    uv run --project marlim3_ui python -m marlim3_ui.gallery            # follows the system theme
    uv run --project marlim3_ui python -m marlim3_ui.gallery --theme light --density compact
    QT_QPA_PLATFORM=offscreen uv run --project marlim3_ui python -m marlim3_ui.gallery --save shots/gallery.png

The bar at the top switches theme, density and font size live, so a change to the tokens or
the stylesheet can be checked on every component at once. A developer tool: its labels are
not translated.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QProgressBar, QRadioButton, QScrollArea, QSlider, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from .ui.live import Themed, broadcast_theme
from .core import results as results_mod
from .ui import icons, theme
from .ui.components import (
    Banner, Breadcrumb, EmptyState, IconLabel, NumberField, Panel, SearchField, SegmentedControl, SplitButton,
    StatusChip, Switch, Toast, button, ghost_button, icon_button,
)
from .ui.design import charts as chart_design
from .ui.design.tokens import BACKGROUNDS, EDGE_ROLES, TEXT_ROLES, TYPE_SCALE

SIZE = (1280, 900)


class Swatch(QWidget):
    """A colour chip with its role name and value, drawn from the current tokens at paint time."""

    def __init__(self, role: str | None = None, colour: str | None = None, label: str = ""):
        super().__init__()
        self.role, self.colour, self.label = role, colour, label or role or ""
        self.setMinimumSize(132, 52)

    def value(self) -> str:
        return self.colour or getattr(theme.tokens(), self.role)

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(t.separator))
        p.setBrush(QColor(self.value()))
        p.drawRoundedRect(1, 1, 30, 30, 6, 6)
        p.setPen(QColor(t.text))
        p.drawText(40, 14, self.label)
        p.setPen(QColor(t.muted))
        p.drawText(40, 30, self.value())
        p.end()


def _row(*widgets, stretch: bool = True) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(8)
    for w in widgets:
        lay.addWidget(w)
    if stretch:
        lay.addStretch(1)
    return lay


def _section(title: str) -> tuple[Panel, QVBoxLayout]:
    panel = Panel(title)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setContentsMargins(16, 12, 16, 16)
    lay.setSpacing(12)
    panel.body_layout.addWidget(body)
    panel.content_layout = lay
    return panel, lay


def _caption(text: str) -> QLabel:
    return QLabel(text, objectName="caption")


class Gallery(Themed, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Marlim 3 — design system")
        self.resize(*SIZE)
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._controls())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.content = QWidget(objectName="galleryContent")
        grid = QGridLayout(self.content)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setSpacing(16)
        sections = [self._type(), self._colours(), self._buttons(), self._inputs(), self._feedback(),
                    self._navigation(), self._data(), self._icons(), self._chart(), self._empty()]
        for i, panel in enumerate(sections):
            panel.content_layout.addStretch(1)  # content at the top of tall rows
            grid.addWidget(panel, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll, 1)
        self.setCentralWidget(root)

    # ---- live controls

    def _controls(self) -> QWidget:
        bar = QFrame(objectName="topBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(12)
        title = QLabel("Design system", objectName="sectionTitle")
        self.theme_ctl = SegmentedControl([(theme.SYSTEM, "System"), (theme.DARK, "Dark"), (theme.LIGHT, "Light")],
                                          theme.mode(), accessible="Theme")
        self.theme_ctl.changed.connect(lambda m: self._apply(name=m))
        self.density_ctl = SegmentedControl([(theme.COMFORTABLE, "Comfortable"), (theme.COMPACT, "Compact")],
                                            theme.metrics().density, accessible="Density")
        self.density_ctl.changed.connect(lambda d: self._apply(density=d))
        self.font_ctl = QComboBox()
        self.font_ctl.setAccessibleName("Font size")
        for pt in (0, 9, 10, 11, 12, 14):
            self.font_ctl.addItem("Default font" if pt == 0 else f"{pt} pt", pt)
        self.font_ctl.currentIndexChanged.connect(lambda _i: self._apply(font_size=self.font_ctl.currentData()))
        lay.addWidget(title)
        lay.addStretch(1)
        for label, w in (("Theme", self.theme_ctl), ("Density", self.density_ctl), ("Font", self.font_ctl)):
            lay.addWidget(_caption(label))
            lay.addWidget(w)
        return bar

    def _apply(self, name=None, density=None, font_size=None) -> None:
        app = QApplication.instance()
        theme.apply(app, name if name is not None else theme.mode(), font_size if font_size is not None
                    else self.font_ctl.currentData(), density or theme.metrics().density)
        broadcast_theme()

    def apply_theme(self) -> None:
        self._draw_chart()
        self.content.update()
        for w in self.content.findChildren(QWidget):
            w.update()

    # ---- sections

    def _type(self) -> Panel:
        panel, lay = _section("Type scale")
        body = theme.font_points()
        for role, (px, weight) in TYPE_SCALE.items():
            label = QLabel(f"{role.capitalize()} — {px} px at a 13 px body, weight {weight}")
            label.setStyleSheet(theme.type_font(role))  # demo only: real widgets use object names
            lay.addWidget(label)
        lay.addWidget(_caption(f"Body is the system font at {body:g} pt; sizes scale with it."))
        mono = QLabel("Tabular 0123456789 · 1.234,56 bar")
        mono.setFont(theme.mono_font())
        lay.addWidget(mono)
        return panel

    def _colours(self) -> Panel:
        panel, lay = _section("Colour roles")
        for title, roles in (("Backgrounds", BACKGROUNDS), ("Text (4.5:1)", TEXT_ROLES),
                             ("Edges and status (3:1)", EDGE_ROLES),
                             ("Decorative", ("separator", "border_strong", "disabled", "selection"))):
            lay.addWidget(_caption(title))
            grid = QGridLayout()
            for i, role in enumerate(roles):
                grid.addWidget(Swatch(role), i // 3, i % 3)
            lay.addLayout(grid)
        lay.addWidget(_caption("Chart series (design.charts)"))
        self.series_grid = QGridLayout()
        self._series_swatches = []
        for n in range(6):
            sw = Swatch(colour="#000000", label=f"Series {n + 1}")
            self._series_swatches.append(sw)
            self.series_grid.addWidget(sw, n // 3, n % 3)
        lay.addLayout(self.series_grid)
        self._update_series_swatches()
        return panel

    def _update_series_swatches(self) -> None:
        for n, sw in enumerate(self._series_swatches):
            sw.colour = chart_design.color(n, theme.tokens().name)

    def _buttons(self) -> Panel:
        panel, lay = _section("Buttons")
        lay.addLayout(_row(button("Run", "primary", "run"), button("Open…", icon="open-folder"),
                           button("Stop", "danger", "stop"), button("Details", "ghost")))
        disabled = [button("Run", "primary"), button("Open…"), button("Stop", "danger")]
        for b in disabled:
            b.setEnabled(False)
        lay.addLayout(_row(*disabled, _caption("disabled")))
        split = SplitButton("Run", "run")
        for engine in ("Marlim 3 (local)", "Marlim 3 (cluster)"):
            split.menu_.addAction(engine)
        lay.addLayout(_row(split, ghost_button("Raiz /", "Root"), icon_button("refresh", "Refresh"),
                           icon_button("more", "More"), icon_button("close", "Close")))
        return panel

    def _inputs(self) -> Panel:
        panel, lay = _section("Inputs")
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        edit = QLineEdit("INJETOR-01")
        search = SearchField("Filter variables")
        number = NumberField("bar", decimals=2)
        number.setValue(123.45)
        combo = QComboBox()
        combo.addItems(["Black oil", "Compositional"])
        spin = QSpinBox()
        spin.setValue(12)
        bad = QLineEdit("abc")
        bad.setEnabled(False)
        for r, (label, w) in enumerate((("Text", edit), ("Search", search), ("Number", number), ("Choice", combo),
                                        ("Integer", spin), ("Disabled", bad))):
            form.addWidget(QLabel(label), r, 0)
            form.addWidget(w, r, 1)
        lay.addLayout(form)
        check = QCheckBox("Allow MR2 run", checked=True)
        radio_a, radio_b = QRadioButton("Steady", checked=True), QRadioButton("Transient")
        lay.addLayout(_row(check, radio_a, radio_b))
        lay.addLayout(_row(Switch("Follow the log", True), Switch("Markers"), _caption("switch: applies at once")))
        seg = SegmentedControl([("overlay", "Overlay"), ("stacked", "Stacked"), ("table", "Table", "table")],
                               accessible="Display")
        slider = QSlider(Qt.Horizontal)
        slider.setValue(40)
        slider.setMinimumWidth(160)
        lay.addLayout(_row(seg, slider))
        return panel

    def _feedback(self) -> Panel:
        panel, lay = _section("Feedback")
        for kind, text in (("info", "Results from an older run are shown."),
                           ("success", "Converted 3 files."),
                           ("warning", "Partial data: the run stopped at 1 200 s."),
                           ("error", "The engine was not found.")):
            b = Banner()
            b.show_message(kind, text)
            lay.addWidget(b)
        labels = QHBoxLayout()
        for kind in ("info", "success", "warning", "error"):
            il = IconLabel()
            il.set_message(kind, kind.capitalize())
            labels.addWidget(il)
        labels.addStretch(1)
        lay.addLayout(labels)
        chips = QGridLayout()
        for i, state in enumerate(results_mod.DISPLAY):
            chip = StatusChip()
            chip.set_state(state)
            chips.addWidget(chip, i // 4, i % 4, Qt.AlignLeft)
        lay.addLayout(chips)
        progress = QProgressBar()
        progress.setValue(62)
        toast_btn = button("Show a toast", icon="info")
        toast_btn.clicked.connect(lambda: Toast.for_window(self).show_message("Diagnostics copied.", "success"))
        lay.addLayout(_row(progress, toast_btn, stretch=False))
        return panel

    def _navigation(self) -> Panel:
        panel, lay = _section("Navigation")
        crumb = Breadcrumb(accessible="Path")
        crumb.set_parts(["/", "dutos", "0", "camadas"])
        lay.addWidget(crumb)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        for name in ("Tramo", "Tabela", "Resumo"):
            page = QLabel(f"{name} view", alignment=Qt.AlignCenter)
            page.setMinimumHeight(48)
            tabs.addTab(page, name)
        lay.addWidget(tabs)
        return panel

    def _data(self) -> Panel:
        panel, lay = _section("Data")
        table = QTableWidget(5, 4)
        table.setHorizontalHeaderLabels(["Section", "MD (m)", "ID (in)", "Roughness (mm)"])
        for r in range(5):
            for c, value in enumerate((f"Tramo {r + 1}", f"{(r + 1) * 812.5:,.1f}", f"{6 - r * 0.5:.3f}",
                                       f"{0.045 + r * 0.01:.3f}")):
                item = QTableWidgetItem(value)
                if c:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(r, c, item)
        table.horizontalHeader().setStretchLastSection(True)
        table.resizeColumnsToContents()
        table.setMinimumHeight(table.horizontalHeader().sizeHint().height() + 5 * theme.metrics().row + 8)
        lay.addWidget(table)
        lay.addWidget(_caption("Rows follow the density; numbers use tabular digits."))
        return panel

    def _icons(self) -> Panel:
        panel, lay = _section("Icons (Lucide)")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for i, name in enumerate(sorted(icons.SEMANTIC)):
            cell = IconLabel()
            cell.icon_view.setIcon(icons.icon(name, "text"))
            cell.icon_view.show()
            cell.label.setText(name)
            cell.label.setObjectName("caption")
            grid.addWidget(cell, i // 4, i % 4)
        lay.addLayout(grid)
        return panel

    def _chart(self) -> Panel:
        from .ui.charts import MultiAxisPlot

        panel, lay = _section("Chart")
        self.chart = MultiAxisPlot(legend_top=True, export_name="gallery")
        self.chart.setMinimumHeight(300)
        lay.addWidget(self.chart)
        lay.addWidget(_caption("Six colours per theme; series 7+ change dash and marker."))
        self._draw_chart()
        return panel

    def _draw_chart(self) -> None:
        from .ui.charts import series_style

        self._update_series_swatches()
        self.chart.reset("Time", "h")
        xs = [i / 4 for i in range(41)]
        for n in range(8):
            style = series_style(n)
            self.chart.add_curve(xs, [math.sin(x + n * 0.6) + n * 0.5 for x in xs], "bar", f"Series {n + 1}",
                                 style.color, dashed=style.dash, symbol=style.symbol)
        self.chart.finish()

    def _empty(self) -> Panel:
        panel, lay = _section("Empty state")
        lay.addWidget(EmptyState("results", "No results yet", "Run the model or add a results folder.",
                                 [button("Run", "primary", "run"), button("Add results…")]))
        return panel


def save(window: Gallery, path: Path) -> None:
    """The whole gallery (not just the visible part) as one PNG."""
    app = QApplication.instance()
    content = window.content
    window.scroll.takeWidget()
    content.resize(window.width(), content.sizeHint().height())
    for _ in range(3):
        app.processEvents()
    content.grab().save(str(path))
    window.scroll.setWidget(content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m marlim3_ui.gallery", description=__doc__.split("\n")[0])
    parser.add_argument("--theme", choices=theme.MODES, default=theme.SYSTEM)
    parser.add_argument("--density", choices=theme.DENSITIES, default=theme.COMFORTABLE)
    parser.add_argument("--save", type=Path, help="write the whole gallery to this PNG and quit")
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply(app, args.theme, 0, args.density)
    window = Gallery()
    window.show()
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        save(window, args.save)
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
