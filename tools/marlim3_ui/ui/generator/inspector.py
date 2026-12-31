"""The column inspector: the path of the selected column, its relation, key/value matching and the sequence filler."""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QRadioButton, QToolButton, QVBoxLayout, QWidget,
)

from ...core import ap_input as ap
from ...core import jsonpointer as jp
from ...core import numbers
from ...core import study as st
from ...core import unit_system as us
from ...core.i18n import tr
from ...core.presentation import format_cell
from .. import icons
from ..live import Retranslatable
from ..widgets import plain
from .path_field import PathField

SEQUENCE_FIELDS = ("start", "end", "count", "step")


class ColumnInspector(Retranslatable, QGroupBox):
    changed = Signal()  # the preview is out of date
    error = Signal(str)

    def __init__(self, vm, grid, base):
        """``base()``: the base model's value, or None."""
        super().__init__()
        self.vm, self.grid, self.base = vm, grid, base
        self.col = 0
        self.loading = False
        f = QVBoxLayout(self)
        row = QHBoxLayout()
        self.path_label = plain(QLabel())
        row.addWidget(self.path_label)
        self.suggest = QStringListModel(self)
        self.path = PathField(self.suggest)  # the arrow lists every path; typing filters them in place
        self.path.committed.connect(self._path_edited)
        row.addWidget(self.path, 1)
        row.setAlignment(Qt.AlignTop)
        f.addLayout(row)

        self.rel_box = QWidget()
        rel = QHBoxLayout(self.rel_box)
        rel.setContentsMargins(0, 0, 0, 0)
        self.rel_group = QButtonGroup(self)
        self.rel_grouped, self.rel_combine = QRadioButton(), QRadioButton()
        self.rel_combine.setChecked(True)
        for rb in (self.rel_grouped, self.rel_combine):
            self.rel_group.addButton(rb)
            rel.addWidget(rb)
        rel.addStretch(1)
        f.addWidget(self.rel_box)
        self.rel_group.buttonToggled.connect(self._relation_changed)

        self.match_cb = QCheckBox(toggled=self._match_toggled)
        f.addWidget(self.match_cb)
        self.match_box = QWidget()
        mb = QVBoxLayout(self.match_box)
        mb.setContentsMargins(16, 0, 0, 0)
        mrow = QHBoxLayout()
        self.match_key, self.match_value = QLineEdit(), QLineEdit()
        self.match_btn = QPushButton(clicked=self.search)
        for w in (self.match_key, self.match_value):
            w.returnPressed.connect(self.search)
            mrow.addWidget(w, 1)
        mrow.addWidget(self.match_btn)
        mb.addLayout(mrow)
        self.match_list = QListWidget()
        self.match_list.setMaximumHeight(120)
        self.match_list.itemChanged.connect(self._kept)
        mb.addWidget(self.match_list)
        mrow2 = QHBoxLayout()
        self.match_all = QPushButton(clicked=self._keep_all)
        self.match_count = plain(QLabel(objectName="muted"))
        mrow2.addWidget(self.match_all)
        mrow2.addWidget(self.match_count, 1)
        mb.addLayout(mrow2)
        f.addWidget(self.match_box)
        self.match_box.hide()

        self.seq_toggle = QToolButton(checkable=True, toggled=self._seq_toggled)
        self.seq_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        f.addWidget(self.seq_toggle)
        self.seq_box = QWidget()
        sq = QVBoxLayout(self.seq_box)
        sq.setContentsMargins(16, 0, 0, 0)
        sb = QHBoxLayout()
        self.seq = {k: QLineEdit(maximumWidth=120) for k in SEQUENCE_FIELDS}
        for e in self.seq.values():
            sb.addWidget(e)
        self.seq_btn = QPushButton(clicked=self.fill_sequence)
        sb.addWidget(self.seq_btn)
        sb.addStretch(1)
        sq.addLayout(sb)
        self.seq_hint = QLabel(objectName="muted", wordWrap=True)  # the same, typed in a cell
        sq.addWidget(self.seq_hint)
        f.addWidget(self.seq_box)
        self.seq_box.hide()
        f.addStretch(1)
        self.retranslate()

    def show_column(self, col: int, mixed: bool) -> None:
        self.col = col
        c = self.vm.columns[col]
        self.loading = True
        try:
            self.setTitle(tr("gen.column", n=col + 1))
            self.path.setEditText(c["path"])
            self.rel_box.setVisible(mixed and col > 0)
            (self.rel_grouped if c["relation"] == "grouped" else self.rel_combine).setChecked(True)
            self.match_cb.setChecked(c["match"])
            self.match_box.setVisible(c["match"])
            self.match_key.setText(c["key"])
            self.match_value.setText(c["value"])
            self._render(c)
        finally:
            self.loading = False

    def _first_cell(self, text: str | None) -> None:
        """The base value goes into an empty first cell."""
        if text is not None and not self.grid.cells(self.col)[0].strip():
            self.grid.set_cell(0, self.col, text)

    def _path_edited(self) -> None:
        if self.loading:
            return
        error, first = self.vm.set_path(self.col, self.path.currentText(), self.base())
        if error:
            self.error.emit(error)
            return
        self._first_cell(first)
        self.changed.emit()

    def _relation_changed(self, *_a) -> None:
        if not self.loading:
            self.vm.set_relation(self.col, self.rel_grouped.isChecked())
            self.changed.emit()

    def _match_toggled(self, on: bool) -> None:
        self.match_box.setVisible(on)
        if not self.loading:
            self.vm.set_match(self.col, on)
            self.changed.emit()

    def search(self) -> None:
        error, first = self.vm.search(self.col, self.match_key.text(), self.match_value.text(), self.base())
        c = self.vm.columns[self.col]
        if error and self.base() is None:
            self.error.emit(error)
            return
        if c["path"] and self.path.currentText() != c["path"]:
            self.path.setEditText(c["path"])
        self._first_cell(first)
        self._render(c)
        if error:
            self.match_count.setText(error)
        self.changed.emit()

    def _render(self, c: dict) -> None:
        self.match_list.blockSignals(True)
        self.match_list.clear()
        for p in c["found"]:
            item = QListWidgetItem(jp.display(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if p in c["selected"] else Qt.CheckState.Unchecked)
            self.match_list.addItem(item)
        self.match_list.blockSignals(False)
        if c["found"] or not c["match"]:
            self.match_count.setText(self.vm.match_count(c))

    def _kept(self, item: QListWidgetItem) -> None:
        self.vm.keep(self.col, item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked)
        self.match_count.setText(self.vm.match_count(self.vm.columns[self.col]))
        self.changed.emit()

    def _keep_all(self) -> None:
        self.vm.keep_all(self.col)
        self._render(self.vm.columns[self.col])
        self.changed.emit()

    def show_sequence(self) -> None:
        self.seq_toggle.setChecked(True)
        self.seq["start"].setFocus()

    def _seq_toggled(self, on: bool) -> None:
        self.seq_box.setVisible(on)
        self.seq_toggle.setIcon(icons.icon("expand" if on else "collapsed", "muted", active="text"))

    def fill_sequence(self) -> None:
        try:
            values, field, computed = st.solve_sequence(*(self.seq[k].text() for k in SEQUENCE_FIELDS))
        except st.StudyError as e:
            self.error.emit(str(e))
            return
        self.seq[field].setText(format_cell(st.as_number(computed)))  # 2, not 2.0
        self.grid.set_column(self.col, [format_cell(v) for v in values])

    def series(self, col: int, text: str) -> list[str] | None:
        """The cells of a series typed in one of ``col`` (``10:50:10``); None: the text stays as it is."""
        try:
            return self.vm.series(col, text, self.base())
        except ap.DecimalComma as e:
            self.error.emit(f"{tr('gen.column', n=col + 1)}: {numbers.refusal(str(e))}")
        except ap.SeriesError as e:
            self.error.emit(tr("ap.badSeries", key=tr("gen.column", n=col + 1), text=str(e)))
        except us.UnitError as e:
            self.error.emit(f"{tr('gen.column', n=col + 1)}: " + tr(
                "units.err.typed", unit=str(e), expected=self.vm.columns[col]["units"].label or "—"))
        return None

    def retranslate(self) -> None:
        self.path_label.setText(tr("gen.path"))
        self.path.toggle.setToolTip(tr("gen.path.all"))
        self.path.toggle.setAccessibleName(tr("gen.path.all"))
        self.rel_grouped.setText(tr("gen.rel.grouped"))
        self.rel_combine.setText(tr("gen.rel.combination"))
        self.match_cb.setText(tr("gen.match"))
        self.match_key.setPlaceholderText(tr("gen.match.key"))
        self.match_value.setPlaceholderText(tr("gen.match.value"))
        self.match_btn.setText(tr("gen.match.search"))
        self.match_all.setText(tr("gen.match.all"))
        self.seq_toggle.setText(tr("gen.seq"))
        self._seq_toggled(self.seq_toggle.isChecked())
        for k, e in self.seq.items():
            e.setPlaceholderText(tr("gen.seq." + k))
        self.seq_btn.setText(tr("gen.seq.fill"))
        self.seq_hint.setText(tr("gen.seq.hint"))
        self.setTitle(tr("gen.column", n=self.col + 1))
