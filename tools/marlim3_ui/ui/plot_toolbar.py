"""The small toolbar inside every chart (``PlotView``): fit to the window, track values, markers, copy as image
and copy as data.

It sits in the chart's top-right corner and shows while the pointer is over the chart or the keyboard focus is
in it, so it never covers the curves otherwise; copies and exports leave it out. The same commands are in the
chart's right-click menu.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton

from ..core.i18n import tr
from .live import Retranslatable
from .widgets import icon_button

#: key, icon (``icons.SEMANTIC``), label key, checkable
TOOLS = (
    ("fit", "fit", "plot.fit", False),
    ("track", "crosshair", "plot.track", True),
    ("markers", "markers", "plot.markers", True),
    ("copy-image", "image", "plot.copyImage", False),
    ("copy-data", "copy-data", "plot.copyData", False),
)
MARGIN = 6  # from the chart's top and right edges


class ChartToolbar(Retranslatable, QFrame):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName("chartToolbar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(1)
        self.buttons: dict[str, QToolButton] = {}
        actions = {"fit": lambda: view.reset_zoom(), "track": view.set_tracking, "markers": view.set_markers,
                   "copy-image": lambda: self._copy(view.copy_image, "plot.copiedImage"),
                   "copy-data": lambda: self._copy(view.copy_data, "plot.copiedData")}
        for key, icon, _label, checkable in TOOLS:
            b = icon_button(icon, size=14)
            b.setCheckable(checkable)
            (b.toggled if checkable else b.clicked).connect(lambda v=False, k=key: self._run(actions[k], k, v))
            b.setProperty("tool", key)
            b.installEventFilter(self)
            lay.addWidget(b)
            self.buttons[key] = b
        self._leave = QTimer(self, singleShot=True, interval=150)  # the pointer may be on its way to a button
        self._leave.timeout.connect(self._maybe_hide)
        view.installEventFilter(self)
        self.hide()
        self.retranslate()

    def has(self, key: str) -> bool:
        return not self.buttons[key].isHidden()

    def set_tool_visible(self, key: str, on: bool) -> None:
        """Leave a tool out of this chart (markers in the XY view, whose curves are drawn in pieces)."""
        self.buttons[key].setVisible(on)
        self.adjustSize()
        self._place()

    def sync(self) -> None:
        """The toggles follow the chart (changed from the menu or by the owner)."""
        for key, on in (("track", self.view.tracker.on), ("markers", self.view.markers)):
            b = self.buttons[key]
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)

    def _run(self, action, key: str, value: bool) -> None:
        if self.buttons[key].isCheckable():
            action(value)
        else:
            action()

    def _copy(self, copy, message: str) -> None:
        from .plotting import report

        copy()
        report(self.view, tr(message))

    def _place(self) -> None:
        self.adjustSize()
        self.move(max(0, self.view.width() - self.width() - MARGIN), MARGIN)

    def _show(self) -> None:
        self._leave.stop()
        self._place()
        self.show()
        self.raise_()

    def _maybe_hide(self) -> None:
        inside = self.view.rect().contains(self.view.mapFromGlobal(QCursor.pos()))
        focused = self.view.hasFocus() or any(b.hasFocus() for b in self.buttons.values())
        if not inside and not focused:
            self.hide()
            self.view.tracker.hide()

    def eventFilter(self, obj: QObject, e: QEvent) -> bool:  # noqa: N802 - Qt API
        kind = e.type()
        if kind in (QEvent.Type.Enter, QEvent.Type.FocusIn):
            self._show()
        elif kind in (QEvent.Type.Leave, QEvent.Type.FocusOut):
            self._leave.start()
        elif kind == QEvent.Type.Resize and obj is self.view:
            self._place()
        return False

    def retranslate(self) -> None:
        for key, _icon, label, _checkable in TOOLS:
            self.buttons[key].setToolTip(tr(label))
            self.buttons[key].setAccessibleName(tr(label))
        self.setAccessibleName(tr("plot.toolbar"))
