"""``IconView`` paints a ``QIcon``; ``IconLabel`` is an icon and a message (status lines, notes, results).

Both paint the icon when shown, so a theme switch recolours it with no extra code (the Lucide
engine reads the token colours at paint time).
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from .. import icons


class IconView(QWidget):
    """A ``QIcon`` at ``size`` px (16 by default), centred; nothing when the icon is null."""

    def __init__(self, icon: QIcon | None = None, size: int = 16, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon = icon or QIcon()
        self._size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def setIcon(self, icon: QIcon | None) -> None:  # noqa: N802 - Qt naming, like QAbstractButton
        self._icon = icon or QIcon()
        self.update()

    def icon(self) -> QIcon:
        return self._icon

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self._size, self._size)

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        if self._icon.isNull():
            return
        p = QPainter(self)
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self._icon.paint(p, self.rect(), Qt.AlignmentFlag.AlignCenter, mode)
        p.end()


class IconLabel(QWidget):
    """An icon in a status colour followed by text. ``set_message(kind, text)`` with ``kind`` one of
    ``error``, ``warning``, ``info``, ``success`` (or ``None``: text only). ``setText``/``text`` work as on
    a ``QLabel`` (text only), so it can replace one."""

    def __init__(self, text: str = "", kind: str | None = None, parent: QWidget | None = None,
                 objectName: str | None = None, wrap: bool = False):  # noqa: N803 - Qt keyword style
        super().__init__(parent)
        if objectName:
            self.setObjectName(objectName)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.icon_view = IconView(size=16)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)  # texts of files too: never read as HTML
        self.label.setWordWrap(wrap)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.label.setSizePolicy(QSizePolicy.Policy.Preferred if not wrap else QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Preferred)
        lay.addWidget(self.icon_view, 0, Qt.AlignmentFlag.AlignTop if wrap else Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.label, 1)
        self._kind: str | None = None
        self.set_message(kind, text)

    def set_message(self, kind: str | None, text: str) -> None:
        self._kind = kind if text else None
        self.icon_view.setIcon(icons.status_icon(kind) if self._kind else None)
        self.icon_view.setVisible(self._kind is not None)
        self.label.setText(text)
        self.setAccessibleName(text)

    def kind(self) -> str | None:
        return self._kind

    def setText(self, text: str) -> None:  # noqa: N802 - QLabel API
        self.set_message(None, text)

    def text(self) -> str:
        return self.label.text()

    def setWordWrap(self, on: bool) -> None:  # noqa: N802 - QLabel API
        self.label.setWordWrap(on)

    def clear(self) -> None:
        self.set_message(None, "")
