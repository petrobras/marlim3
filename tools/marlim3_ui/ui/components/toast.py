"""``Toast``: a short confirmation that floats over the bottom-right of a window and goes away by itself.

Only for notices that need no action (copied, saved, exported). Errors stay in the window's
banner until dismissed, so they are never missed.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from .. import icons
from .icon_label import IconView

DURATION_MS = 4000
MARGIN = 16


class Toast(QFrame):
    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 14, 8)
        lay.setSpacing(8)
        self.icon_view = IconView(size=16)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(420)
        lay.addWidget(self.icon_view, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.label, 1)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)
        self.kind = "info"
        host.installEventFilter(self)
        self.hide()

    @classmethod
    def for_window(cls, window: QWidget) -> Toast:
        """The window's toast (made on first use)."""
        toast = window.findChild(Toast, "toast", Qt.FindChildOption.FindDirectChildrenOnly)
        return toast or cls(window)

    def show_message(self, text: str, kind: str = "success", duration: int = DURATION_MS) -> None:
        self.kind = kind
        self.icon_view.setIcon(icons.status_icon(kind))
        self.label.setText(text)
        self.setAccessibleName(text)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def text(self) -> str:
        return self.label.text()

    def _place(self) -> None:
        host = self.parentWidget()
        if host is not None:
            self.move(host.width() - self.width() - MARGIN, host.height() - self.height() - MARGIN - 24)

    def eventFilter(self, obj: QObject, e: QEvent) -> bool:  # noqa: N802 - Qt API: follow the window's size
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt API: a click dismisses it
        self.hide()
        super().mousePressEvent(e)
