"""``SegmentedControl``: mutually exclusive choices shown side by side.

Two to five fit anywhere. With more (``foldable``), ``fit(width)`` folds the choices that do not fit into a
menu button at the end, as the view bar of a model tab does; the choice made is always shown.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QMenu, QToolButton, QWidget

from ...core.i18n import tr
from .. import icons


class SegmentedControl(QWidget):
    """``options`` are ``(key, text)`` or ``(key, text, icon)``; ``changed(key)`` fires on a user choice."""

    changed = Signal(str)

    def __init__(self, options, value: str | None = None, parent: QWidget | None = None, accessible: str = "",
                 foldable: bool = False):
        super().__init__(parent)
        self.folded: list[str] = []
        self.fit_width = 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        options = list(options)
        for i, option in enumerate(options):
            key, text, *rest = option
            b = QToolButton(objectName="segment")
            b.setText(text)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAccessibleName(f"{accessible}: {text}" if accessible else text)
            if rest and rest[0]:
                b.setIcon(icons.icon(rest[0], "muted", active="text"))
                b.setIconSize(QSize(16, 16))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text
                                     else Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setProperty("position", "first" if i == 0 else "last" if i == len(options) - 1 else "middle")
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
        self.overflow: QToolButton | None = None
        if foldable:
            self.overflow = QToolButton(objectName="segment")
            self.overflow.setIcon(icons.icon("menu", "muted", active="text"))
            self.overflow.setProperty("position", "last")
            self.overflow.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(self.overflow)
            menu.aboutToShow.connect(lambda: self._fill_overflow(menu))
            self.overflow.setMenu(menu)
            self.overflow.hide()
            lay.addWidget(self.overflow)
            self.set_overflow_text()
        if options:
            self.set_value(value if value in self.buttons else options[0][0])

    def value(self) -> str | None:
        return next((k for k, b in self.buttons.items() if b.isChecked()), None)

    def set_value(self, key: str) -> None:
        """Select ``key`` without emitting ``changed``."""
        if key in self.buttons:
            self.buttons[key].setChecked(True)
            if key in self.folded:
                self.fit(self.fit_width)  # the choice made is always among the buttons shown

    def fit(self, width: int) -> None:
        """Fold, in order, the choices that do not fit in ``width`` (foldable controls only)."""
        if self.overflow is None:
            return
        self.fit_width = width
        current = self.value()
        widths = {k: b.sizeHint().width() for k, b in self.buttons.items()}
        folded: list[str] = []
        if sum(widths.values()) > width:
            used = widths.get(current, 0) if current else 0
            room = width - self.overflow.sizeHint().width()
            for key, w in widths.items():
                if key == current:
                    continue
                if used + w <= room:
                    used += w
                else:
                    folded.append(key)
        self.folded = folded
        keys = list(self.buttons)
        shown = [k for k in keys if k not in folded]
        for key, b in self.buttons.items():
            b.setVisible(key not in folded)
            b.setProperty("position", "first" if key == shown[0] else
                          "last" if key == shown[-1] and not folded else "middle")
            b.style().unpolish(b)
            b.style().polish(b)
        self.overflow.setVisible(bool(folded))

    def _fill_overflow(self, menu: QMenu) -> None:
        menu.clear()
        for key in self.folded:
            action = menu.addAction(self.buttons[key].text())
            action.triggered.connect(lambda _c=False, k=key: self._choose(k))

    def _choose(self, key: str) -> None:
        self.set_value(key)
        self.changed.emit(key)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        hint = super().minimumSizeHint()
        if self.overflow is None or not self.buttons:
            return hint
        widest = max(b.sizeHint().width() for b in self.buttons.values())  # the current choice and the menu
        hint.setWidth(min(hint.width(), widest + self.overflow.sizeHint().width()))
        return hint

    def set_overflow_text(self) -> None:
        """The menu button's name (the owner calls it again when the language changes)."""
        if self.overflow is not None:
            self.overflow.setToolTip(tr("doc.moreViews"))
            self.overflow.setAccessibleName(tr("doc.moreViews"))

    def set_text(self, key: str, text: str) -> None:
        self.buttons[key].setText(text)
        self.buttons[key].setAccessibleName(text)
