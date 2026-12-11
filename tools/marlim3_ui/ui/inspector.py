"""Ajuda Contextual: the help for the selected property and the schema property list.

Sits under Árvore and Edição (Tramo and Tabela): the card of the selected
property on the left, the property table (with descriptions) on the right.
Both parts follow ``helpChanged``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QWidget

from .live import Retranslatable
from ..core.i18n import tr
from .edit.full_help import FullHelpPanel
from .widgets import HelpCard, Panel


class InspectorPanel(Retranslatable, Panel):
    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(tr("inspector.title"), parent)
        self.controller = controller
        self.card = HelpCard()
        self.card.title.hide()  # the panel header already says what this is
        self.card.toggle.hide()
        self.properties = FullHelpPanel(controller, compact=True)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)
        split.addWidget(self.card)
        split.addWidget(self.properties)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        self.card.setMinimumWidth(200)
        self.split = split
        self.body_layout.setContentsMargins(8, 8, 8, 8)
        self.body_layout.addWidget(split)
        controller.helpChanged.connect(self._show)
        controller.pathChanged.connect(lambda: self._show(controller.help_pointer))
        self._show(controller.help_pointer)

    def _show(self, pointer: str) -> None:
        self.card.show_help(pointer, self.controller.help_for(pointer))

    def retranslate(self) -> None:
        self.set_title(tr("inspector.title"))
        self._show(self.controller.help_pointer)
