"""``SearchField``: a line edit with a search icon, a clear button, Escape to clear and a debounced signal."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLineEdit, QToolButton, QWidget

from ...core.i18n import tr
from .. import icons

DEBOUNCE_MS = 180


class SearchField(QLineEdit):
    """``textChanged`` fires on every key, as on a ``QLineEdit``; ``searched(text)`` fires once typing pauses."""

    searched = Signal(str)

    def __init__(self, placeholder: str = "", parent: QWidget | None = None, debounce: int = DEBOUNCE_MS):
        super().__init__(parent)
        self.setObjectName("searchField")
        self.setClearButtonEnabled(True)
        self.set_placeholder(placeholder)
        self.icon_action = self.addAction(icons.icon("search", "text_subtle"), QLineEdit.ActionPosition.LeadingPosition)
        self._name_buttons()
        self._timer = QTimer(self, singleShot=True, interval=debounce)
        self._timer.timeout.connect(lambda: self.searched.emit(self.text()))
        self.textChanged.connect(lambda _t: self._timer.start())

    def _name_buttons(self) -> None:
        """The icon buttons in the field (the search icon, Qt's clear button): a name and a tooltip each."""
        icon_action = getattr(self, "icon_action", None)
        for action in self.findChildren(QAction):
            if action.objectName() == "_q_qlineeditclearaction":
                action.setText(tr("search.clear"))
        if icon_action is not None:
            icon_action.setText(tr("search.title"))
        for button in self.findChildren(QToolButton):
            action = button.defaultAction()
            name = action.text() if action is not None and action.text() else tr("search.clear")
            button.setAccessibleName(name)
            button.setToolTip(name)

    def set_placeholder(self, text: str) -> None:
        """Placeholder and accessible name in one go (the placeholder is the field's only label)."""
        self.setPlaceholderText(text)
        self.setAccessibleName(text)
        self._name_buttons()  # set again with each language, as the placeholder is

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            e.accept()
            return
        super().keyPressEvent(e)
