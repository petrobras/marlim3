"""Biblioteca: profiles kept in a library folder and applied to models (rules in ``core/library.py``).

One tab per kind of profile, **Temperatura** and **Velocidade** (ambient current speed), each with:

* **Perfil** (left): the profiles saved in the library, a name, the table Y × value (Ctrl+V pastes
  two columns from a spreadsheet, or one), Salvar / Excluir;
* **Gráfico** (right): the profile, and the values the open model would get along its production and
  service lines (Y as the model is read: its coordinates with XY, else from the angles with the
  surface at 0; *Referência de Y* changes it);
* the actions: apply to the open model (ambient), to several model files, and, for the temperature,
  as the initial condition (``temp``). Each application to an open model is one undo step; a file
  that is not open is written in place.

**Hidrato** keeps hydrate curves the same way (the library list, a name, the table temperature × pressure),
with the envelope drawn on the right; Resultados › Perfis pT draws one over a run's profiles.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
    QWidget,
)

from ..app import preferences as pref
from ..app.services import VALUE, services
from ..core import library as lib
from ..core import numbers
from ..core import unit_system as us
from ..core.i18n import tr
from ..core.presentation import format_cell
from . import icons
from .cell_paste import selected_cells
from .charts import MultiAxisPlot, series_color
from .live import Retranslatable, Themed, UnitAware
from .theme import tokens
from .widgets import PaneSplitter, Panel, icon_button, plain

PATH_ROLE = Qt.ItemDataRole.UserRole
TAB_ICONS = {"temperature": "thermometer", "velocity": "waves", "hydrate": "snowflake"}


def default_library() -> Path:
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
    return Path(docs) / "Marlim3" / "Biblioteca"


def _model_of(docs) -> dict[str, Any] | None:
    if not docs.has_document or docs.doc is None or not docs.doc.visual_ok:
        return None
    value = docs.model
    return value if isinstance(value, dict) else None


COLUMN_UNITS = {"temperature": ("m", "C"), "velocity": ("m", "m/s"), "hydrate": ("C", "kgf/cm2")}  # the engine's


def _row_list(rows: list[int]) -> str:
    return ", ".join(map(str, rows[:8])) + (", …" if len(rows) > 8 else "")


class ProfileTable(Themed, UnitAware, QTableWidget):
    """Y × value; one empty row at the end for the next point; Ctrl+V pastes two columns, or one.

    The cells are in the units shown (Preferências › Unidades, or typed: ``10 bar``); ``points()`` and
    ``set_points`` in the engine's (``units``), as the library stores them. A cell that is no number stays as
    typed, in red with the reason in its tooltip: ``unread()`` says which rows have one, or lack a value."""

    def __init__(self, units: tuple[str, str] = ("", ""), parent: QWidget | None = None):
        super().__init__(0, 2, parent)
        self.units = units
        self.system = us.current()  # the units the cells were written in
        self._kept: list[tuple[str, str]] = []  # the rows as opened or saved
        self.verticalHeader().setDefaultSectionSize(26)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.itemChanged.connect(self._grow)
        self.set_points([], [])

    def set_points(self, ys: list[float], values: list[float]) -> None:
        self.system = us.current()
        self._fill([(self._shown(y, 0), self._shown(v, 1)) for y, v in zip(ys, values)])
        self.settle()

    def settle(self) -> None:
        """The rows are the profile's as opened or saved: ``changed`` counts from here."""
        self._kept = self._rows()

    @property
    def changed(self) -> bool:
        return self._rows() != self._kept

    def _fill(self, rows: list[tuple[str, str]]) -> None:
        self.blockSignals(True)
        self.setRowCount(0)
        for y, v in rows:
            self._append(y, v)
        self._append("", "")
        self.blockSignals(False)
        self.itemChanged.emit(self.item(0, 0))

    def _texts(self, row: int) -> tuple[str, str]:
        a, b = self.item(row, 0), self.item(row, 1)
        return (a.text().strip() if a else "", b.text().strip() if b else "")

    def _rows(self) -> list[tuple[str, str]]:
        """The text of every row that has some."""
        return [texts for r in range(self.rowCount()) if any(texts := self._texts(r))]

    def apply_units(self) -> None:
        """The same points in the units now shown; what is no number stays as typed."""
        changed = self.changed
        rows = [tuple((self._engine(text, c), text) for c, text in enumerate(row)) for row in self._rows()]
        self.system = us.current()
        self._fill([(self._shown(a, 0) if a is not None else x, self._shown(b, 1) if b is not None else y)
                    for (a, x), (b, y) in rows])
        if not changed:
            self.settle()

    def apply_theme(self) -> None:
        self.blockSignals(True)
        self._mark()
        self.blockSignals(False)

    def unread(self) -> list[int]:
        """The rows (from 1) with something else than two numbers."""
        return [r + 1 for r in range(self.rowCount())
                if any(row := self._texts(r)) and any(self._engine(text, c) is None for c, text in enumerate(row))]

    def _shown(self, value: float, column: int) -> str:
        unit = self.units[column]
        return format_cell(self.system.to_display(value, unit)) if unit else format_cell(value)

    def _engine(self, text: str, column: int) -> float | None:
        try:
            v = us.engine_number(text, self.units[column] or None, system=self.system)
        except us.UnitError:
            return None
        return float(v) if v is not None else None

    def _append(self, y: str, v: str) -> None:
        r = self.rowCount()
        self.insertRow(r)
        for c, text in enumerate((y, v)):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.setItem(r, c, item)

    def _mark(self) -> None:
        """The cells that are no number in red, with the reason in their tooltips. Signals are blocked."""
        for r in range(self.rowCount()):
            for c in (0, 1):
                item = self.item(r, c)
                if item is None:
                    continue
                text = item.text().strip()
                wrong = bool(text) and self._engine(text, c) is None
                item.setForeground(QColor(tokens().error) if wrong else QBrush())
                item.setToolTip(numbers.refusal(text) if wrong else "")

    def _grow(self, _item: QTableWidgetItem | None = None) -> None:
        last = self.rowCount() - 1
        items = [self.item(last, c) for c in (0, 1)] if last >= 0 else []
        if last < 0 or any(i is not None and i.text().strip() for i in items):
            self.blockSignals(True)
            self._append("", "")
            self.blockSignals(False)
        self.blockSignals(True)
        self._mark()
        self.blockSignals(False)

    def points(self) -> tuple[list[float], list[float]]:
        ys, vs = [], []
        for r in range(self.rowCount()):
            a, b = self.item(r, 0), self.item(r, 1)
            y = self._engine(a.text(), 0) if a else None
            v = self._engine(b.text(), 1) if b else None
            if y is not None and v is not None:
                ys.append(y)
                vs.append(v)
        return ys, vs

    def paste(self) -> None:
        """The clipboard, all or nothing: a row that can't be read is told, never left out (but a title above the numbers
        is no row). Two columns are points; one goes into the column of the first cell selected, from there down, or
        with nothing selected into the column still empty; one value goes into every cell selected."""
        rows: list[list[str]] = []
        for line in QApplication.clipboard().text().rstrip().splitlines():
            parts = [p.strip() for p in line.replace(";", "\t").split("\t")] if "\t" in line or ";" in line \
                else line.split()
            if rows or any(ch.isdigit() for ch in line):  # else a title
                rows.append(parts)
        width = 1 if all(len(parts) < 2 for parts in rows) else 2
        if width == 2:
            rows = [parts for parts in rows if any(parts)]
        if not rows:
            return
        chosen = selected_cells(self) if self.selectedIndexes() else []
        column = 0 if width == 2 else chosen[0][1] if chosen else self._empty_column()
        try:
            texts = [numbers.pasted([(*row, "", "")[c] for row in rows]) for c in range(width)]
        except numbers.AmbiguousNumber as e:
            services().problem.emit(VALUE, tr("edit.ambiguousPaste", text=str(e)))
            return
        read = [[self._engine(text, column + c) for text in column_] for c, column_ in enumerate(texts)]
        wrong = [n for n, row in enumerate(zip(*read), 1) if None in row]
        if wrong:
            services().problem.emit(VALUE, tr("lib.err.paste" if width == 2 else "lib.err.pasteOne", rows=_row_list(wrong)))
            return
        if width == len(rows) == 1 and len(chosen) > 1:
            cells = [(r, c, texts[0][0]) for r, c in chosen]
            if any(self._engine(text, c) is None for _r, c, text in cells):
                services().problem.emit(VALUE, tr("lib.err.pasteOne", rows="1"))
                return
        else:
            start = chosen[0][0] if chosen else len(self._rows()) if width == 2 else 0
            cells = [(start + n, column + c, text) for c, column_ in enumerate(texts) for n, text in enumerate(column_)]
        self._write(cells)
        services().settled.emit(VALUE, "")  # a paste refused before

    def _empty_column(self) -> int:
        """The first column without a text: where the second of two columns copied apart goes."""
        return next((c for c in (0, 1) if not any(row[c] for row in self._rows())), 0)

    def _write(self, cells: list[tuple[int, int, str]]) -> None:
        """``cells`` (row, column, text) over the points, in the units shown; an empty row in between closes up."""
        rows = [list(self._texts(r)) for r in range(self.rowCount())]
        rows += [["", ""] for _ in range(max(r for r, _c, _t in cells) + 1 - len(rows))]
        for r, c, text in cells:
            value = self._engine(text, c)
            rows[r][c] = text if value is None else self._shown(value, c)
        self._fill([(a, b) for a, b in rows if a or b])

    def remove_selected(self) -> None:
        rows = sorted({i.row() for i in self.selectedIndexes()}, reverse=True)
        self.blockSignals(True)
        for r in rows:
            if r < self.rowCount() - 1:
                self.removeRow(r)
        self.blockSignals(False)
        self.itemChanged.emit(self.item(0, 0))

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.matches(QKeySequence.StandardKey.Paste):
            self.paste()
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.state() != self.State.EditingState:
            for i in self.selectedIndexes():
                item = self.item(i.row(), i.column())
                if item is not None:
                    item.setText("")
            return
        super().keyPressEvent(e)


class ProfileEditor(Retranslatable, UnitAware, Panel):
    """Perfil (the middle pane): name, table, Salvar and, below, the apply buttons (``apply_box``).
    ``list_panel`` is the left pane: the profiles saved in the library, Novo / Excluir."""

    def __init__(self, kind: str, page, parent: QWidget | None = None):
        super().__init__(tr("lib.profile"), parent)
        self.kind, self.page = kind, page
        self.opened: Path | None = None  # the profile edited, when it is one of the list
        self._kept_name = ""
        self.list_panel = Panel(tr("lib.saved.list"))
        self.saved = QListWidget()
        self.saved.itemClicked.connect(self._open)
        self.name = QLineEdit()
        self.table = ProfileTable(COLUMN_UNITS[kind])
        self.new_btn, self.save_btn, self.delete_btn = QPushButton(), QPushButton(), QPushButton()
        self.paste_btn, self.remove_btn = QPushButton(), QPushButton()
        self.new_btn.clicked.connect(self.new)
        self.save_btn.clicked.connect(self.save)
        self.delete_btn.clicked.connect(self.delete)
        self.paste_btn.clicked.connect(self.table.paste)
        self.remove_btn.clicked.connect(self.table.remove_selected)
        self.saved_label, self.name_label = QLabel(objectName="muted"), QLabel()
        left = QVBoxLayout()
        left.setContentsMargins(12, 4, 12, 12)
        left.setSpacing(6)
        left.addWidget(self.saved_label)
        left.addWidget(self.saved, 1)
        files = QHBoxLayout()
        files.addWidget(self.new_btn)
        files.addWidget(self.delete_btn)
        files.addStretch(1)
        left.addLayout(files)
        self.list_panel.body_layout.addLayout(left)
        lay = QVBoxLayout()
        lay.setContentsMargins(12, 4, 12, 12)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(self.name_label)
        row.addWidget(self.name, 1)
        lay.addLayout(row)
        lay.addWidget(self.table, 1)
        edit = QHBoxLayout()
        edit.addWidget(self.paste_btn)
        edit.addWidget(self.remove_btn)
        edit.addStretch(1)
        edit.addWidget(self.save_btn)
        lay.addLayout(edit)
        self.apply_box = QVBoxLayout()  # the apply buttons (ProfileTab)
        self.apply_box.setContentsMargins(0, 8, 0, 0)
        self.apply_box.setSpacing(6)
        lay.addLayout(self.apply_box)
        self.body_layout.addLayout(lay)
        self.retranslate()

    def profile(self) -> lib.Profile:
        ys, vs = self.table.points()
        return lib.Profile(self.kind, self.name.text().strip(), ys, vs)

    def list_saved(self, select: Path | None = None) -> None:
        self.saved.clear()
        for path in lib.profile_files(self.page.library(), self.kind):
            item = QListWidgetItem(path.stem)
            item.setData(PATH_ROLE, str(path))
            self.saved.addItem(item)
            if select is not None and path == select:
                self.saved.setCurrentItem(item)
        self.delete_btn.setEnabled(self.saved.currentItem() is not None)

    @property
    def changed(self) -> bool:
        return self.table.changed or self.name.text() != self._kept_name

    def settle(self) -> None:
        """What is typed counts as kept."""
        self._kept_name = self.name.text()
        self.table.settle()

    def may_go(self, closing: bool = False) -> bool:
        """True when the profile typed may go: saved, or discarded by the user. ``closing``: the window closes
        (Save offered); else another profile takes its place."""
        if not self.changed:
            return True
        buttons = QMessageBox.StandardButton
        name = self.name.text().strip() or tr("lib.unnamed")
        choices = buttons.Discard | buttons.Cancel | (buttons.Save if closing else buttons.NoButton)
        answer = QMessageBox.question(self, tr("dialog.unsaved.title"),
                                      tr("lib.unsavedClose" if closing else "lib.unsaved", name=name), choices)
        if answer == buttons.Save:
            return self.save() is not None
        return answer == buttons.Discard

    def _select_opened(self) -> None:
        """The list back on the profile being edited."""
        found = [item for i in range(self.saved.count())
                 if (item := self.saved.item(i)) is not None and Path(item.data(PATH_ROLE)) == self.opened]
        if found:
            self.saved.setCurrentItem(found[0])
        else:
            self.saved.setCurrentRow(-1)
        self.delete_btn.setEnabled(bool(found))

    def _open(self, item: QListWidgetItem) -> None:
        if not self.may_go():
            self._select_opened()
            return
        try:
            p = lib.load_profile(Path(item.data(PATH_ROLE)))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("lib.profile"), tr("lib.err.read", error=e))
            return
        self.saved.setCurrentItem(item)
        self.opened, self._kept_name = Path(item.data(PATH_ROLE)), p.name
        self.name.setText(p.name)
        self.table.set_points(p.y, p.values)
        self.delete_btn.setEnabled(True)

    def new(self) -> None:
        if not self.may_go():
            return
        self.saved.clearSelection()
        self.saved.setCurrentItem(None)
        self.opened, self._kept_name = None, ""
        self.name.clear()
        self.table.set_points([], [])
        self.delete_btn.setEnabled(False)

    def complete(self) -> bool:
        """True when every row was read; else says which weren't: a profile never loses points in silence."""
        rows = self.table.unread()
        if rows:
            QMessageBox.information(self, tr("lib.profile"), tr("lib.err.unread", rows=_row_list(rows)))
        return not rows

    def save(self) -> Path | None:
        p = self.profile()
        if not self.complete():
            return None
        if not p.name:
            self.name.setFocus()
            QMessageBox.information(self, tr("lib.save"), tr("lib.err.name"))
            return None
        if not p.valid():
            QMessageBox.information(self, tr("lib.save"), tr("lib.err.empty"))
            return None
        target = lib.kind_folder(self.page.library(), self.kind) / f"{lib.safe_name(p.name)}.json"
        if target.exists() and self.opened != target:
            if QMessageBox.question(self, tr("lib.save"), tr("lib.overwrite", name=target.stem)) \
                    != QMessageBox.StandardButton.Yes:
                return None
        try:
            path = lib.save_profile(self.page.library(), p)
        except OSError as e:
            QMessageBox.warning(self, tr("lib.save"), tr("lib.err.write", error=e))
            return None
        self.opened = path
        self.settle()
        self.list_saved(path)
        self.page.notify(tr("lib.saved", path=path))
        return path

    def delete(self) -> None:
        item = self.saved.currentItem()
        if item is None:
            return
        path = Path(item.data(PATH_ROLE))
        if QMessageBox.question(self, tr("lib.delete"), tr("lib.delete.confirm", name=path.stem)) \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as e:
            QMessageBox.warning(self, tr("lib.delete"), tr("lib.err.write", error=e))
        self.list_saved()

    def apply_units(self) -> None:
        self.retranslate()  # the headers' units; the table converts its own cells

    def retranslate(self) -> None:
        hydrate = self.kind == "hydrate"
        self.title.setText(tr("lib.hydrate.pane" if hydrate else "lib.profile"))
        self.list_panel.title.setText(tr("lib.library"))
        self.saved_label.setText(tr("lib.hydrate.saved" if hydrate else "lib.saved.list"))
        self.name_label.setText(tr("lib.name"))
        self.name.setPlaceholderText(tr("lib.name.placeholder"))
        first = "lib.col.hydrateT" if self.kind == "hydrate" else "lib.col.y"
        shown = [us.current().shown(u) for u in self.table.units]
        self.table.setHorizontalHeaderLabels([f"{tr(first)} ({shown[0]})", f"{tr(f'lib.col.{self.kind}')} ({shown[1]})"])
        self.new_btn.setText(tr("lib.new"))
        self.save_btn.setText(tr("lib.save"))
        self.delete_btn.setText(tr("lib.delete"))
        self.paste_btn.setText(tr("lib.paste"))
        self.paste_btn.setToolTip(tr("lib.paste.tip"))
        self.remove_btn.setText(tr("lib.removeRows"))


class ProfileTab(Retranslatable, Themed, QWidget):
    """One kind of profile: Biblioteca │ Perfil (with the apply buttons) │ Gráfico."""

    def __init__(self, kind: str, page, parent: QWidget | None = None):
        super().__init__(parent)
        self.kind, self.page = kind, page
        self.spec = lib.KINDS[kind]
        self.editor = ProfileEditor(kind, page)
        self.plot = MultiAxisPlot(export_name=f"perfil-{kind}")
        self.chart = Panel(tr("lib.chart"))
        self.reference = QComboBox()
        self.reference.activated.connect(lambda _i: self.redraw())
        self.reference_label, self.status = QLabel(), plain(QLabel(objectName="muted", wordWrap=True))
        ref_row = QHBoxLayout()
        ref_row.setContentsMargins(12, 4, 12, 0)
        ref_row.addWidget(self.reference_label)
        ref_row.addWidget(self.reference)
        ref_row.addStretch(1)
        self.chart.body_layout.addLayout(ref_row)
        self.chart.body_layout.addWidget(self.plot, 1)
        sl = QVBoxLayout()
        sl.setContentsMargins(12, 4, 12, 8)
        sl.addWidget(self.status)
        self.chart.body_layout.addLayout(sl)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("library", self.editor.list_panel, 0)
        self.split.add_pane("profile", self.editor, 0)
        self.split.add_pane("chart", self.chart, 1)
        self.editor.list_panel.setMinimumWidth(180)
        self.editor.setMinimumWidth(320)
        self.split.setSizes([240, 380, 800])
        self.apply_btn, self.many_btn = QPushButton(), QPushButton()
        self.initial_btn = QPushButton() if len(self.spec.fields) > 1 else None
        self.apply_btn.clicked.connect(lambda: self.apply_current(self.spec.fields[0]))
        self.many_btn.clicked.connect(self.apply_many)
        self.portion_label, self.portion = QLabel(), QComboBox()
        for portion in lib.PORTIONS:
            self.portion.addItem("", portion)
        self.portion_label.setBuddy(self.portion)
        self.portion.activated.connect(lambda _i: self.redraw())
        actions = self.editor.apply_box
        where = QHBoxLayout()
        where.addWidget(self.portion_label)
        where.addWidget(self.portion, 1)
        actions.addLayout(where)
        actions.addWidget(self.apply_btn)
        actions.addWidget(self.many_btn)
        if self.initial_btn is not None:
            self.initial_btn.clicked.connect(lambda: self.apply_current(self.spec.fields[1]))
            actions.addWidget(self.initial_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.split, 1)
        self.editor.table.itemChanged.connect(lambda _i: self.redraw())
        self.model_ref: str | None = None  # the reference chosen for the open model
        self.retranslate()

    def apply_theme(self) -> None:
        self.redraw()  # the curves in the new colours

    def model(self) -> dict[str, Any] | None:
        return _model_of(self.page.docs)

    def current_reference(self) -> str:
        return self.reference.currentData() or lib.SURFACE

    def model_changed(self) -> None:
        model = self.model()
        self.reference.setEnabled(model is not None)
        if model is not None:
            self.reference.setCurrentIndex(max(0, self.reference.findData(lib.default_reference(model))))
        self.redraw()

    def redraw(self) -> None:
        self.plot.reset(tr(f"lib.axis.{self.kind}"), "°C" if self.kind == "temperature" else self.spec.unit)
        p = self.editor.profile()
        pts = p.points()
        if pts:
            self.plot.add_curve([v for _y, v in pts], [y for y, _v in pts], "m", tr("lib.curve.profile"),
                                series_color(0), symbol="o")
        model = self.model()
        plans = (lib.plan(model, p, self.current_reference(), self.portion.currentData())
                 if model is not None and p.valid() else [])
        for n, line in enumerate(("production", "service")):
            xs: list[float] = []
            ys: list[float] = []
            for d in (d for d in plans if d.line == line):
                for pos, v in zip(d.positions, d.values):
                    xs.append(v)
                    ys.append(d.y_start + pos * (d.y_end - d.y_start))
                xs.append(float("nan"))
                ys.append(float("nan"))
            if xs:
                self.plot.add_curve(xs, ys, "m", tr(f"lib.curve.{line}"), series_color(n + 1),
                                    dashed=line == "service")
        self.plot.getPlotItem().setLabel("left", "Y", units="m")
        self.status.setText(self.summary(model, p, plans))
        enabled = model is not None and bool(plans)
        self.apply_btn.setEnabled(enabled)
        if self.initial_btn is not None:
            self.initial_btn.setEnabled(enabled)
        self.many_btn.setEnabled(p.valid())

    def summary(self, model, p: lib.Profile, plans: list[lib.DuctPlan]) -> str:
        if model is None:
            return tr("lib.status.noModel")
        ref = tr("lib.ref." + self.current_reference())
        portion = self.portion.currentData()
        untold = lib.portion_ducts(model, portion)[1]
        left = "\n".join(tr("lib.status.untold", line=tr(f"lib.curve.{line}")) for line in untold)
        if not plans:
            return left or tr("lib.status.noDucts" if portion == lib.WHOLE else "lib.status.noPortion", reference=ref,
                              portion=self.portion.currentText())
        span = p.span()
        ys = [y for d in plans for y in (d.y_start, d.y_end)]
        outside = span is not None and (min(ys) < span[0] or max(ys) > span[1])
        text = tr("lib.status.model", ducts=len(plans), low=f"{min(ys):.6g}", high=f"{max(ys):.6g}", reference=ref,
                  portion=self.portion.currentText())
        return "\n".join(t for t in (text, tr("lib.status.outside") if outside else "", left) if t)

    def apply_current(self, target: str) -> bool:
        win = self.page.window_
        tab = win.current_tab() if hasattr(win, "current_tab") else None
        model = self.model()
        p = self.editor.profile()
        if tab is None or model is None or not p.valid() or not self.editor.complete():
            return False
        plans = lib.plan(model, p, self.current_reference(), self.portion.currentData())
        found = lib.changes(model, plans, target)
        if not found:
            QMessageBox.information(self, tr("lib.apply"), tr("lib.nothing"))
            return False
        text = tr("lib.apply.confirm", field=target, ducts=len(plans), name=tab.title(),
                  reference=tr("lib.ref." + self.current_reference()), portion=self.portion.currentText())
        if target == "temp":
            text += "\n\n" + tr("lib.apply.initialNote")
        if QMessageBox.question(self, tr("lib.apply"), text) != QMessageBox.StandardButton.Yes:
            return False
        ok = bool(tab.docs.set_values(found))
        if ok:
            self.page.notify(tr("lib.applied", ducts=len(plans), field=target))
        return ok

    def apply_many(self) -> list[lib.FileResult]:
        p = self.editor.profile()
        if not p.valid() or not self.editor.complete():
            return []
        paths, _ = QFileDialog.getOpenFileNames(self, tr("lib.applyMany"), str(self.page.last_folder()),
                                                tr("dialog.open.filter"))
        if not paths:
            return []
        self.page.remember_folder(Path(paths[0]).parent)
        if QMessageBox.question(self, tr("lib.applyMany"), tr("lib.applyMany.confirm", count=len(paths),
                                                              field=self.spec.fields[0],
                                                              portion=self.portion.currentText())) \
                != QMessageBox.StandardButton.Yes:
            return []
        results = [self.page.apply_to_path(Path(path), p, self.spec.fields[0], self.portion.currentData()) for path in paths]
        lines = [f"{r.path.name}: " + (tr("lib.result.error", error=r.error) if r.error
                                       else tr("lib.result.ok", ducts=r.ducts, writes=r.writes))
                 for r in results]
        QMessageBox.information(self, tr("lib.applyMany"), "\n".join(lines))
        return results

    def retranslate(self) -> None:
        self.chart.title.setText(tr("lib.chart"))
        self.reference_label.setText(tr("lib.reference"))
        current = self.reference.currentData()
        self.reference.clear()
        for ref in (lib.MODEL, lib.SURFACE):
            self.reference.addItem(tr("lib.ref." + ref), ref)
        self.reference.setCurrentIndex(max(0, self.reference.findData(current)))
        self.reference.setToolTip(tr("lib.reference.tip"))
        self.portion_label.setText(tr("lib.portion"))
        self.portion.setToolTip(tr("lib.portion.tip"))
        for i, portion in enumerate(lib.PORTIONS):
            self.portion.setItemText(i, tr("lib.portion." + portion))
        self.apply_btn.setText(tr("lib.apply"))
        self.apply_btn.setToolTip(tr("lib.apply.tip", field=self.spec.fields[0]))
        self.many_btn.setText(tr("lib.applyMany"))
        if self.initial_btn is not None:
            self.initial_btn.setText(tr("lib.applyInitial"))
            self.initial_btn.setToolTip(tr("lib.apply.tip", field=self.spec.fields[1]))
        self.split.refresh_labels()


class HydrateTab(Retranslatable, Themed, QWidget):
    """Hydrate curves: Biblioteca │ Curva (temperature × pressure) │ Gráfico (the envelope, pressure against
    temperature). Nothing is applied to models: Resultados › Perfis pT draws a curve over the profiles."""

    def __init__(self, page, parent: QWidget | None = None):
        super().__init__(parent)
        self.kind, self.page = "hydrate", page
        self.editor = ProfileEditor("hydrate", page)
        self.plot = MultiAxisPlot(export_name="curva-hidrato")
        self.chart = Panel(tr("lib.chart"))
        self.status = plain(QLabel(objectName="muted", wordWrap=True))
        self.chart.body_layout.addWidget(self.plot, 1)
        sl = QVBoxLayout()
        sl.setContentsMargins(12, 4, 12, 8)
        sl.addWidget(self.status)
        self.chart.body_layout.addLayout(sl)
        self.split = PaneSplitter(Qt.Orientation.Horizontal)
        self.split.add_pane("library", self.editor.list_panel, 0)
        self.split.add_pane("profile", self.editor, 0)
        self.split.add_pane("chart", self.chart, 1)
        self.editor.list_panel.setMinimumWidth(180)
        self.editor.setMinimumWidth(320)
        self.split.setSizes([240, 380, 800])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self.split, 1)
        self.editor.table.itemChanged.connect(lambda _i: self.redraw())
        self.retranslate()

    def model_changed(self) -> None:
        """A hydrate curve does not depend on the open model."""

    def apply_theme(self) -> None:
        self.redraw()  # the curve in the new theme's colour

    def redraw(self) -> None:
        self.plot.reset(tr("lib.axis.hydrateT"), "°C")
        pts = self.editor.profile().points()
        if pts:
            self.plot.add_curve([t for t, _p in pts], [p for _t, p in pts], "kgf/cm2", tr("lib.curve.hydrate"),
                                tokens().error, dashed=True, symbol="o")  # as over the pT profiles
        self.plot.getPlotItem().setLabel("left", tr("lib.axis.hydrate"), units="kgf/cm2")
        self.plot.finish()
        self.status.setText(tr("lib.status.hydrate", count=len(pts)) if pts else tr("lib.status.hydrateEmpty"))

    def retranslate(self) -> None:
        self.chart.title.setText(tr("lib.chart"))
        self.split.refresh_labels()
        self.redraw()


class LibraryPage(Retranslatable, QWidget):
    """The Biblioteca page: the library folder and one tab per kind of profile."""

    tabChanged = Signal()

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.docs, self.window_ = docs, window
        self.prefs = getattr(window, "prefs", None)
        self.folder_label = plain(QLabel(objectName="muted"))
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.change_btn = QPushButton()
        self.change_btn.clicked.connect(self.choose_library)
        self.open_btn = icon_button("folder", key="lib.folder.open")
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.library()))))
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.folder_title = QLabel()
        top.addWidget(self.folder_title)
        top.addWidget(self.folder_label, 1)
        top.addWidget(self.open_btn)
        top.addWidget(self.change_btn)
        self.tabs = QTabWidget()
        self.profiles: dict[str, ProfileTab | HydrateTab] = {kind: ProfileTab(kind, self) for kind in lib.APPLIED}
        self.profiles["hydrate"] = HydrateTab(self)
        for kind, tab in self.profiles.items():
            self.tabs.addTab(tab, icons.icon(TAB_ICONS[kind]), "")
        self.tabs.currentChanged.connect(lambda _i: self.tabChanged.emit())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        lay.addLayout(top)
        lay.addWidget(self.tabs, 1)
        docs.changed.connect(self.model_changed)
        docs.activeChanged.connect(self.model_changed)
        self.retranslate()
        self.refresh_library()
        self.model_changed()

    def current_tab(self) -> str:
        return list(self.profiles)[self.tabs.currentIndex()]

    def show_tab(self, kind: str) -> None:
        self.tabs.setCurrentWidget(self.profiles[kind])

    def maybe_close(self) -> bool:
        """True when the profiles being typed may go: saved, discarded, or without changes."""
        for kind, tab in self.profiles.items():
            if tab.editor.changed:
                self.show_tab(kind)
                if not tab.editor.may_go(closing=True):
                    return False
        return True

    def tab_title(self, kind: str) -> str:
        return self.tabs.tabText(self.tabs.indexOf(self.profiles[kind]))

    def library(self) -> Path:
        value = self.prefs.get(pref.LIBRARY_FOLDER) if self.prefs is not None else ""
        return Path(value) if value else default_library()

    def refresh_library(self) -> None:
        self.folder_label.setText(str(self.library()))
        for tab in self.profiles.values():
            tab.editor.list_saved()

    def choose_library(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("lib.folder.choose"), str(self.library()))
        if path and self.prefs is not None:
            self.prefs.set(pref.LIBRARY_FOLDER, path)
            self.refresh_library()

    def last_folder(self) -> Path:
        value = self.prefs.get(pref.LIBRARY_MODELS) if self.prefs is not None else ""
        doc = self.docs.doc if self.docs.has_document else None
        if value:
            return Path(value)
        return doc.path.parent if doc is not None and doc.path is not None else Path.home()

    def remember_folder(self, folder: Path) -> None:
        if self.prefs is not None:
            self.prefs.set(pref.LIBRARY_MODELS, str(folder))

    def apply_to_path(self, path: Path, profile: lib.Profile, target: str, portion: str = lib.WHOLE) -> lib.FileResult:
        """An open model takes the change as an edit (unsaved, undoable); a closed one is written in place."""
        workspace = getattr(self.window_, "workspace", None)
        found = workspace.find_tab(path) if workspace is not None else None  # open in any window
        if found is not None:
            tab = found[1]
        else:
            tabs = self.window_.documents.all_tabs() if hasattr(self.window_, "documents") else []
            tab = next((t for t in tabs if t.path is not None and _same(t.path, path)), None)
        if tab is None:
            return lib.apply_to_file(path, profile, target, portion=portion)
        result = lib.FileResult(path)
        model = _model_of(tab.docs)
        if model is None:
            result.error = tr("lib.err.invalid")
            return result
        plans = lib.plan(model, profile, portion=portion)
        found = lib.changes(model, plans, target)
        result.ducts, result.writes = len(plans), len(found)
        if found and not tab.docs.set_values(found):
            result.error = tr("lib.err.invalid")
        elif not plans:
            result.error = tr("lib.err.noDucts")
        return result

    def model_changed(self) -> None:
        for tab in self.profiles.values():
            tab.model_changed()

    def notify(self, message: str) -> None:
        if hasattr(self.window_, "notify"):
            self.window_.notify(message)

    def retranslate(self) -> None:
        self.folder_title.setText(tr("lib.folder"))
        self.change_btn.setText(tr("lib.folder.change"))
        for i, kind in enumerate(self.profiles):
            self.tabs.setTabText(i, tr(f"lib.tab.{kind}"))


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b
