"""Caminho of a generator column: a line edit over a filtered list of the base model's paths."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSortFilterProxyModel, QStringListModel, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLineEdit, QListView, QToolButton, QVBoxLayout, QWidget

from ...core.i18n import tr
from .. import icons


class PathField(QWidget):
    """Caminho: a line edit with a filtered list of the base model's paths drawn right below it.

    The list lives inside the panel (no popup window), so filtering does not
    depend on focus or on how the platform shows popups. Typing filters by
    every word (contains, any case); a click, Enter or Tab on an item picks it.
    """

    committed = Signal()

    def __init__(self, model: QStringListModel, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(320)
        self.toggle = QToolButton()
        self.toggle.setIcon(icons.icon("menu", "muted", active="text"))
        self.toggle.setToolTip(tr("gen.path.all"))
        self.toggle.setAccessibleName(tr("gen.path.all"))
        self.toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.toggle.clicked.connect(self._toggle_all)
        row.addWidget(self.edit, 1)
        row.addWidget(self.toggle)
        lay.addLayout(row)
        self.proxy = _WordsFilter(self)
        self.proxy.setSourceModel(model)
        self.list = QListView()
        self.list.setModel(self.proxy)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # clicking the list keeps the focus (and the text) in the edit
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setMaximumHeight(180)
        self.list.setUniformItemSizes(True)
        self.list.clicked.connect(self._pick)
        self.list.hide()
        lay.addWidget(self.list)
        self.edit.textEdited.connect(self._typed)  # only the user's typing, not setText
        self.edit.returnPressed.connect(self._enter)
        self.edit.editingFinished.connect(self._finished)
        self.edit.installEventFilter(self)

    # combo-like API used by the page
    def lineEdit(self) -> QLineEdit:  # noqa: N802 - mirrors QComboBox
        return self.edit

    def currentText(self) -> str:  # noqa: N802
        return self.edit.text()

    def setEditText(self, text: str) -> None:  # noqa: N802
        self.edit.setText(text)
        self.list.hide()

    def matches(self) -> list[str]:
        return [self.proxy.index(r, 0).data() for r in range(self.proxy.rowCount())]

    def _typed(self, text: str) -> None:
        self.proxy.set_words(text)
        self._show_list()

    def _show_list(self) -> None:
        has = self.proxy.rowCount() > 0
        self.list.setVisible(has)
        if has:
            self.list.setCurrentIndex(self.proxy.index(0, 0))

    def _toggle_all(self) -> None:
        if self.list.isVisible():
            self.list.hide()
            return
        self.proxy.set_words("")
        self._show_list()
        self.edit.setFocus()

    def _pick(self, index) -> None:
        if index.isValid():
            self.edit.setText(index.data())
            self.list.hide()
            self.committed.emit()

    def _enter(self) -> None:
        if self.list.isVisible() and self.list.currentIndex().isValid():
            self._pick(self.list.currentIndex())
        else:
            self.committed.emit()

    def _finished(self) -> None:
        if not self.edit.hasFocus():  # focus left for good (not Enter): keep what was typed
            self.list.hide()
            self.committed.emit()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 - Qt API
        if obj is self.edit and e.type() == QEvent.Type.KeyPress and self.list.isVisible():
            key = e.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: 8, Qt.Key.Key_PageUp: -8}[key]
                row = max(0, min(self.proxy.rowCount() - 1, self.list.currentIndex().row() + step))
                self.list.setCurrentIndex(self.proxy.index(row, 0))
                return True
            if key == Qt.Key.Key_Escape:
                self.list.hide()
                return True
            if key == Qt.Key.Key_Tab and self.list.currentIndex().isValid():
                self._pick(self.list.currentIndex())
                return True
        return super().eventFilter(obj, e)


class _WordsFilter(QSortFilterProxyModel):
    """Keeps the rows that contain every typed word (any case)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words: list[str] = []

    def set_words(self, text: str) -> None:
        if hasattr(self, "beginFilterChange"):  # Qt 6.10: invalidateFilter() is deprecated
            self.beginFilterChange()
            self.words = text.casefold().split()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self.words = text.casefold().split()
            self.invalidateFilter()

    def filterAcceptsRow(self, row, parent) -> bool:  # noqa: N802 - Qt API
        text = (self.sourceModel().index(row, 0, parent).data() or "").casefold()
        return all(w in text for w in self.words)
