"""``EmptyState``: what a view shows when it has nothing to show, and the way forward."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import icons
from .icon_label import IconView


class EmptyState(QWidget):
    """An icon, a title (what is missing), a hint (why, or what to do) and optional action buttons."""

    def __init__(self, icon: str = "info", title: str = "", hint: str = "", actions=(),
                 parent: QWidget | None = None, compact: bool = False):
        super().__init__(parent)
        self.setObjectName("emptyState")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(8)
        lay.addStretch(1)
        self.icon_view = IconView(icons.icon(icon, "text_subtle"), 24 if compact else 40)
        self.title = QLabel(title, objectName="emptyTitle" if not compact else "sectionTitle")
        self.hint = QLabel(hint, objectName="emptyHint")
        for w in (self.title, self.hint):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.icon_view, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.title)
        lay.addWidget(self.hint)
        self.actions_row = QHBoxLayout()
        self.actions_row.addStretch(1)
        for a in actions:
            self.actions_row.addWidget(a)
        self.actions_row.addStretch(1)
        lay.addSpacing(4)
        lay.addLayout(self.actions_row)
        lay.addStretch(1)
        self.set_text(title, hint)

    def set_text(self, title: str, hint: str = "") -> None:
        self.title.setText(title)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self.setAccessibleName(title)
        self.setAccessibleDescription(hint)

    def set_icon(self, name: str) -> None:
        self.icon_view.setIcon(icons.icon(name, "text_subtle"))
