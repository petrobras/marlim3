"""Edição › Resumo, Seções transversais and Problemas."""

from __future__ import annotations

import html
import math
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFormLayout, QFrame, QHeaderView, QLabel, QMenu,
    QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, UnitAware
from ...core import geometry
from ...core import jsonpointer as jp
from ...core import summary as summary_mod
from ...core import unit_system as us
from ...core import units
from ...core.i18n import tr
from ...core.jobs.plan import FILES
from ...core.thermal import active_materials, format_sig3, section_thermal
from ..design import charts as chart_design
from ..theme import tokens
from .. import icons
from ..components.icon_label import IconLabel
from ..table_tools import TableTools
from ..widgets import LazyRefresh, context_menu, plain_tip
from .. import controller as controller_mod
from ..problems import latest


def _usable(controller) -> dict | None:
    if not controller.has_document or not controller.doc.visual_ok:
        return None
    value = controller.model  # an English document is read with Portuguese keys, as the engine reads it
    return value if isinstance(value, dict) else None


# ---------------------------------------------------------------- Resumo


class Sparkline(QWidget):
    """The line's elevation along its length, drawn small and without axes (lowest and highest point named)."""

    def __init__(self, xs: list[float], ys: list[float], parent: QWidget | None = None):
        super().__init__(parent)
        self.points = _profile(xs, ys)
        self.setFixedHeight(56)
        self.setMinimumWidth(160)
        if self.points:
            low, high = min(y for _d, y in self.points), max(y for _d, y in self.points)
            self.setToolTip(tr("summary.elevation", low=f"{low:.4g}", high=f"{high:.4g}"))

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        if len(self.points) < 2:
            return
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d_max = self.points[-1][0] or 1.0
        lo, hi = min(y for _d, y in self.points), max(y for _d, y in self.points)
        span = (hi - lo) or 1.0
        w, h = self.width() - 4, self.height() - 6
        poly = [QPointF(2 + d / d_max * w, 3 + (hi - y) / span * h) for d, y in self.points]
        p.setPen(QPen(QColor(t.production), 1.6))
        for a, b in zip(poly, poly[1:]):
            p.drawLine(a, b)


def _profile(xs: list[float], ys: list[float]) -> list[tuple[float, float]]:
    """(distance along the line, elevation) for the vertices of a polyline (gaps are bridged)."""
    out: list[tuple[float, float]] = []
    dist, last = 0.0, None
    for x, y in zip(xs, ys):
        if x != x or y != y:  # NaN: a gap between ducts
            continue
        if last is not None:
            dist += math.hypot(x - last[0], y - last[1])
        out.append((dist, y))
        last = (x, y)
    return out


class SummaryView(LazyRefresh, QScrollArea):
    """Resumo as cards: the model (system, regime, fluid, service line), then one card per line with its
    length and volume (in all, and of the well and the line, or the line and the annulus), cells (links to the
    extreme ducts), its equipment by position (links to each one's input) and an elevation sparkline."""

    def __init__(self, controller, open_table, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.open_table = open_table
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.cards = QVBoxLayout(body)
        self.cards.setContentsMargins(16, 12, 16, 12)
        self.cards.setSpacing(12)
        self.setWidget(body)
        self.label = QLabel(objectName="muted", wordWrap=True)  # all the text, for messages and searching
        self.label.hide()
        controller.changed.connect(self.request_refresh)
        self.request_refresh()

    def _clear(self) -> None:
        while self.cards.count():
            w = self.cards.takeAt(0).widget()
            if w is not None and w is not self.label:
                w.deleteLater()

    def _card(self, title: str, rows: list[tuple[str, str]], extra: QWidget | None = None) -> None:
        frame = QFrame(objectName="settingsCard")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.addWidget(QLabel(title, objectName="cardTitle"))
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        for key, value in rows:
            v = QLabel(value, textFormat=Qt.TextFormat.RichText, wordWrap=True,
                       textInteractionFlags=Qt.TextInteractionFlag.TextBrowserInteraction)
            v.linkActivated.connect(lambda ptr: self.open_table(ptr))
            form.addRow(QLabel(key, objectName="muted"), v)
        lay.addLayout(form)
        if extra is not None:
            lay.addWidget(extra)
        self.cards.addWidget(frame)

    @staticmethod
    def _wellhead_note(head: summary_mod.Wellhead | None) -> list[tuple[str, str]]:
        """A row when no duct tells where the well ends, or the wellhead valve is far from where they say."""
        if head is None or (head.environment is not None and not head.far):
            return []
        well = summary_mod.format_length(head.environment)
        if head.environment is None:
            text = tr("summary.noWell" if head.at is None else "summary.noWell.byValve", valve=head.valve,
                      at=summary_mod.format_length(head.at))
            return [(tr("summary.wellhead"), html.escape(text))]
        text = tr("summary.valveFar.end" if head.well_first else "summary.valveFar.start", valve=head.valve,
                  at=summary_mod.format_length(head.at), well=well, distance=summary_mod.format_length(head.distance))
        color = tokens().warning
        return [(tr("summary.wellhead"),
                 f"<a href='{html.escape(head.pointer or '')}' style='color:{color}'>⚠ {html.escape(text)}</a>")]

    def refresh(self) -> None:
        self._clear()
        value = _usable(self.controller)
        if value is None:
            self.label.setText(tr("table.invalidDoc") if self.controller.has_document else "")
            self.label.show()
            self.cards.addWidget(self.label)
            self.cards.addStretch(1)
            return
        self.label.hide()
        built = {which: controller_mod.line(self.controller, which) for which in (geometry.PRODUCTION, geometry.SERVICE)}
        s = summary_mod.summarize(value, (built[geometry.PRODUCTION], built[geometry.SERVICE]))
        t = tokens()

        def link(ptr: str | None, text: str) -> str:
            if not ptr:
                return html.escape(text)
            return f"<a href='{html.escape(ptr)}' style='color:{t.accent}'>{html.escape(text)}</a>"

        rows = [
            (tr("summary.system"), html.escape(s.system)),
            (tr("summary.regime"), tr("summary.transient") if s.transient else tr("summary.permanent")),
            (tr("summary.fluid"), tr(s.fluid_key)),
            (tr("summary.service"), tr("summary.enabled") if s.service_enabled else tr("summary.disabled")),
        ]
        self._card(tr("summary.model"), rows)
        texts = [f"{k}: {v}" for k, v in rows]
        for ln in s.lines:
            name = tr("xy.production") if ln.line == geometry.PRODUCTION else tr("xy.service")
            cells = [
                (tr("summary.length"), summary_mod.format_size(ln.total_length, ln.total_volume)),
                *((tr(part.key), summary_mod.format_size(part.length, part.volume)) for part in ln.stretches),
                *self._wellhead_note(ln.wellhead),
                (tr("summary.cells"), f"{ln.cell_count:,}".replace(",", "\u202f")),
                (tr("summary.minCell"), link(ln.min_pointer, f"{summary_mod.format_length(ln.min_cell)} m")),
                (tr("summary.maxCell"), link(ln.max_pointer, f"{summary_mod.format_length(ln.max_cell)} m")),
                (tr("summary.equipment"),
                 "<br>".join(f"{link(e.pointer, e.name)} · {summary_mod.format_length(e.s)} m" for e in ln.equipment)
                 or html.escape(tr("summary.noEquipment"))),
            ]
            xs, ys = geometry.polyline(built[ln.line])
            self._card(name, cells, Sparkline(xs, ys))
            texts += [name] + [f"{k}: {v}" for k, v in cells[:-1]]
            texts += [f"{tr('summary.equipment')}: {e.name} {summary_mod.format_length(e.s)} m" for e in ln.equipment]
        self.label.setText("\n".join(texts))
        self.cards.addStretch(1)


# ---------------------------------------------------------------- Seções transversais


class SectionDrawing(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.radii: list[float] = []  # inner radius first, then each layer's outer radius
        self.inner: float | None = None
        self.label = ""
        self.legend: list[str] = []  # one line per layer, innermost first
        self.setMinimumSize(220, 220)
        context_menu(self, self.build_context_menu)

    def build_context_menu(self, _pos) -> QMenu:
        menu = QMenu(self)
        menu.addAction(tr("plot.copyImage"), lambda: QGuiApplication.clipboard().setImage(self.grab().toImage()))
        menu.addAction(tr("plot.saveImage"), self.save_image)
        return menu

    def save_image(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("plot.saveImage"), "secao.png", "PNG (*.png)")
        if path:
            self.grab().save(path if path.lower().endswith(".png") else path + ".png")

    def set_section(self, label: str, inner: float | None, radii: list[float], legend: list[str] = ()) -> None:
        self.label, self.inner, self.radii, self.legend = label, inner, radii, list(legend)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = tokens()
        p.fillRect(self.rect(), QColor(t.surface))
        if not self.radii:
            p.setPen(QColor(t.muted))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("sections.none"))
            return
        fm = p.fontMetrics()
        row = fm.height() + 4
        legend_h = row * len(self.legend) + (8 if self.legend else 0)
        size = min(self.width(), self.height() - legend_h) - 40
        rmax = max(self.radii)
        if rmax <= 0 or size <= 0:
            return
        c = QPointF(self.width() / 2, (self.height() - legend_h) / 2 + 8)
        for i, r in reversed(list(enumerate(self.radii))):
            rr = r / rmax * size / 2
            p.setPen(QPen(QColor(t.border_strong), 1))
            color = QColor(chart_design.color(i - 1, t.name)) if i else QColor(t.sunken)  # the bore, then the layers
            p.setBrush(QBrush(color))
            p.drawEllipse(c, rr, rr)
        p.setPen(QColor(t.text))
        p.drawText(QRectF(0, 4, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self.label)
        y = self.height() - legend_h + 4  # the legend: each layer's colour, name, material and thickness
        for i, text in enumerate(self.legend):
            p.setPen(QPen(QColor(t.border_strong), 1))
            p.setBrush(QColor(chart_design.color(i, t.name)))
            p.drawRoundedRect(QRectF(16, y + (row - 12) / 2, 12, 12), 3, 3)
            p.setPen(QColor(t.text))
            p.drawText(QRectF(36, y, self.width() - 44, row), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, self.width() - 44))
            y += row


def _thickness(metres: float) -> str:
    """A layer's thickness: in the unit chosen for diameters, else in mm (a few hundredths of a metre)."""
    system = us.current()
    unit = system.display_unit("m", "espessura")
    shown = metres * 1000 if unit is None else system.to_display(metres, "m", "espessura")
    return f"{shown:.3g} {units.label(unit or 'mm')}"


class SectionsView(Retranslatable, UnitAware, LazyRefresh, QSplitter):
    """Concentric layers + properties (id, label, ID, computed OD, roughness, layers, U, TEC), in the units shown.

    A click on a row draws that section; the table button at the start of the
    row (or a double click / Enter) opens the section in Tabela.
    """

    NARROW_PX = 900
    # column -> its engine unit, and the key that says what it measures
    COLUMNS: tuple[tuple[str, str, str], ...] = (
        ("id", "", ""), ("label", "", ""), ("id_inner", "m", "diametroInterno"), ("od", "m", "diametroExterno"),
        ("roughness", "m", "rugosidade"), ("layers", "", ""), ("u", "W/(m2.K)", ""), ("tec", "W/(m.K)", ""))

    def __init__(self, controller, open_table, parent: QWidget | None = None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.controller = controller
        self.open_table = open_table
        self.drawing = SectionDrawing()
        self.table = QTableWidget(0, 1 + len(self.COLUMNS))  # first column: the "open in Tabela" button
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(lambda r, *_: self._draw(r))
        self.table.cellDoubleClicked.connect(self._open)
        self.table.cellClicked.connect(lambda r, _c: self._draw(r))
        self.table.itemActivated.connect(lambda item: self._open(item.row(), item.column()))
        self.tools = TableTools(self.table, "sections", fixed=(0,))
        self.diag = IconLabel(objectName="muted", wrap=True)
        self.diag.setWordWrap(True)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.table, 1)
        rl.addWidget(self.diag)
        self.addWidget(self.drawing)
        self.addWidget(right)
        self.setStretchFactor(1, 2)
        self._data: list = []
        controller.changed.connect(self.request_refresh)
        self.request_refresh()

    def retranslate(self) -> None:
        self.refresh()

    def apply_units(self) -> None:
        self.request_refresh()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        # the summary goes below on narrow screens
        want = Qt.Orientation.Vertical if self.width() < self.NARROW_PX else Qt.Orientation.Horizontal
        if self.orientation() != want:
            self.setOrientation(want)

    def refresh(self) -> None:
        self.table.setHorizontalHeaderLabels(
            [""] + [us.titled(tr("sections.col." + key), unit, hint) for key, unit, hint in self.COLUMNS])
        self.table.horizontalHeader().resizeSection(0, 36)  # the "open in Tabela" button
        value = _usable(self.controller)
        current = max(self.table.currentRow(), 0)
        self._data = []
        self.table.setRowCount(0)
        if value is None:
            self.drawing.set_section("", None, [])
            self.diag.setText("")
            return
        sections = value.get("secaoTransversal") if isinstance(value.get("secaoTransversal"), list) else []
        materials = active_materials(value)
        diags = []
        for i, _sec in enumerate(sections):
            th = section_thermal(value, i, materials)
            self._data.append(th)
            diags += th.diagnostics
        self.table.setRowCount(len(self._data))

        def fmt(v, unit, hint):
            if v is None:
                return "—"
            v = us.display_value(v, unit, hint)
            return format_sig3(v) if unit.startswith("W") else f"{v:.6g}" if isinstance(v, float) else str(v)

        for r, th in enumerate(self._data):
            values = (th.id, th.label, th.inner_diameter, th.outer_diameter, th.roughness, th.layer_count, th.U, th.TEC)
            for c, text in enumerate([""] + [fmt(v, unit, hint) for v, (_k, unit, hint) in zip(values, self.COLUMNS)]):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, th.pointer)
                if th.diagnostics:
                    item.setToolTip(plain_tip("\n".join(d.message for d in th.diagnostics)))
                self.table.setItem(r, c, item)
            self.table.setCellWidget(r, 0, self._open_button(th.pointer))
        self.diag.set_message("warning", "\n".join(f"{jp.display(d.pointer)}: {d.message}" for d in diags[:20]))
        if self._data:
            row = min(current, len(self._data) - 1)
            self.table.selectRow(row)
            self._draw(row)

    def _draw(self, row: int) -> None:
        if not 0 <= row < len(self._data):
            self.drawing.set_section("", None, [])
            return
        th = self._data[row]
        radii = list(th.radii)  # same geometry as the U/TEC computation
        self.drawing.set_section(th.label, radii[0] if radii else None, radii, self._legend(th, radii))

    def _legend(self, th, radii: list[float]) -> list[str]:
        """Per layer: its label, its material and its thickness (from the drawn radii)."""
        value = _usable(self.controller) or {}
        sections = value.get("secaoTransversal") if isinstance(value.get("secaoTransversal"), list) else []
        sec = sections[th.index] if 0 <= th.index < len(sections) and isinstance(sections[th.index], dict) else {}
        layers = sec.get("camadas") if isinstance(sec.get("camadas"), list) else []
        names = {m.get("id"): m.get("rotulo") for m in value.get("material") or [] if isinstance(m, dict)}
        out = []
        for i in range(1, len(radii)):
            layer = layers[i - 1] if i - 1 < len(layers) and isinstance(layers[i - 1], dict) else {}
            parts = [str(layer.get("rotulo") or tr("sections.layer", n=i))]
            if names.get(layer.get("idMaterial")):
                parts.append(str(names[layer.get("idMaterial")]))
            parts.append(_thickness(radii[i] - radii[i - 1]))
            out.append(" · ".join(parts))
        return out

    def _open_button(self, pointer: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("rowAction")
        b.setIcon(icons.icon("table", "text", active="accent"))
        b.setIconSize(QSize(20, 20))
        b.setAutoRaise(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tr("sections.openTable"))
        b.setAccessibleName(tr("sections.openTable"))
        b.clicked.connect(lambda: self.open_table(pointer))
        return b

    def _open(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is not None:
            self.open_table(item.data(Qt.ItemDataRole.UserRole))


# ---------------------------------------------------------------- Problemas


class ProblemsView(Retranslatable, QTreeWidget):
    """What is wrong with the model (``ui/problems.py``); a click goes to the path in Texto."""

    def __init__(self, controller, goto, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.goto = goto  # callable(pointer, offset)
        self.setColumnCount(4)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.header().setStretchLastSection(True)
        self.itemActivated.connect(self._go)
        self.itemClicked.connect(self._go)
        self.count = 0
        self.missing_files = False  # a file the model names is missing or cannot be read
        self.tools = TableTools(self, "problems")
        self._of: object = None  # the document whose problems are listed
        controller.changed.connect(self.refresh)
        controller.checked.connect(self.refresh)
        self.refresh()

    def retranslate(self) -> None:
        self.refresh()

    def _waiting(self) -> None:
        """A large model is being checked: its list stays until then; another model's goes."""
        if self._of is self.controller.doc:
            return
        self._of = self.controller.doc
        self.clear()
        self.count, self.missing_files = 0, False
        item = QTreeWidgetItem(["", "", "", tr("problems.checking")])
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.addTopLevelItem(item)

    def refresh(self) -> None:
        self.setHeaderLabels([tr("problems.col.severity"), tr("problems.col.source"), tr("problems.col.path"),
                              tr("problems.col.message")])
        issues = latest(self.controller)
        if issues is None:
            self._waiting()
            return
        self._of = self.controller.doc
        self.clear()
        self.count = len(issues)
        self.missing_files = any(i.source == FILES for i in issues)
        for issue in issues[:2000]:
            item = QTreeWidgetItem([
                tr("problems.sev." + issue.severity),
                tr("problems.src." + (issue.source or "syntax")), jp.display(issue.pointer), issue.message])
            item.setIcon(0, icons.status_icon(issue.severity))
            item.setData(0, Qt.ItemDataRole.UserRole, issue.pointer)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, issue.offset)
            self.addTopLevelItem(item)
        if not issues and self.controller.doc is not None:
            item = QTreeWidgetItem(["", "", "", tr("problems.none")])
            item.setIcon(0, icons.status_icon("success"))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addTopLevelItem(item)

    def _go(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        ptr = item.data(0, Qt.ItemDataRole.UserRole)
        if ptr is None:
            return
        self.goto(ptr, item.data(0, Qt.ItemDataRole.UserRole + 1))
