"""A widget seen through a camera that the pointer and the keyboard move.

The left button turns the scene, the right or the middle one (or Shift) moves it, the wheel comes closer to the
pointer, and a double click goes to what is there. The keyboard does the same: arrows, Shift and arrows, + and −,
Home for the whole scene.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QMenu, QWidget

from ...core.i18n import tr
from .camera import Camera

REST_MS = 180  # without a movement of the camera, for it to be at rest
CLICK = 4.0  # pixels: a shorter drag is a click
TURN, STEP = 6.0, 40.0  # of an arrow key: degrees, pixels
_KEYBOARD = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
_ARROWS = {int(Qt.Key.Key_Left): (-1, 0), int(Qt.Key.Key_Right): (1, 0), int(Qt.Key.Key_Up): (0, 1),
           int(Qt.Key.Key_Down): (0, -1)}


@dataclass
class _Drag:
    moves: bool  # the scene goes with the pointer; else it turns
    last: QPointF = field(default_factory=QPointF)
    way: float = 0.0  # pixels gone since the button was pressed


class Steered(QWidget):
    playPressed = Signal()  # Space
    menuFilled = Signal(QMenu)  # about to be shown: more entries can go in

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.camera = Camera((0.0, 0.0, 0.0))
        self.whole = True  # it shows the whole scene, also once the scene or the window changes
        self.steering = False  # the camera moves
        self.drag: _Drag | None = None
        self.pointer: QPointF | None = None  # over the picture
        self.keyboard = False  # the focus came with the keyboard: it is shown
        self.rest = QTimer(self, singleShot=True, interval=REST_MS)
        self.rest.timeout.connect(self._rested)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)  # the right button also drags

    # ---- what the scene is

    def redraw(self) -> None:
        raise NotImplementedError

    def whole_view(self) -> Camera | None:
        """The camera that shows the whole scene, if there is one."""
        raise NotImplementedError

    def view_at(self, x: float, y: float) -> Camera | None:
        """The camera that shows closely what is at a pixel, if there is something."""
        raise NotImplementedError

    # ---- the camera

    def look(self, camera: Camera | None) -> None:
        """See the scene from ``camera``; ``None``: all of it."""
        self.whole = camera is None
        found = self.whole_view() if camera is None else camera
        if found is not None:
            self.camera = found
        self.redraw()

    def steer(self, camera: Camera) -> None:
        self.camera, self.whole, self.steering = camera, False, True
        self.rest.start()
        self.redraw()

    def _rested(self) -> None:
        self.steering = False
        self.redraw()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.look(None if self.whole else self.camera)

    # ---- the pointer

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        shifted = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.drag = _Drag(shifted or e.button() != Qt.MouseButton.LeftButton, e.position())
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        self.pointer = e.position()
        drag = self.drag
        if drag is None:
            self.update()
            return
        gone = e.position() - drag.last
        drag.last = e.position()
        drag.way += math.hypot(gone.x(), gone.y())
        if drag.moves:
            self.steer(self.camera.moved(gone.x(), gone.y(), self.height()))
        else:
            self.steer(self.camera.turned(-0.3 * gone.x(), 0.3 * gone.y()))

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        clicked = self.drag is not None and self.drag.way < CLICK
        self.drag = None
        self.unsetCursor()
        self.update()
        if clicked and e.button() == Qt.MouseButton.RightButton:
            self.build_menu().exec(e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if e.button() == Qt.MouseButton.LeftButton:
            self.look(self.view_at(e.position().x(), e.position().y()))

    def wheelEvent(self, e: QWheelEvent) -> None:  # noqa: N802 - Qt API
        turned = e.angleDelta().y() or e.angleDelta().x()  # Alt turns the wheel sideways
        x, y = e.position().x() - self.width() / 2, e.position().y() - self.height() / 2
        self.steer(self.camera.zoomed(1.0015**turned, x, y, self.height()))
        e.accept()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().leaveEvent(event)
        self.pointer = None
        self.update()

    # ---- the keyboard

    def focusInEvent(self, e: QFocusEvent) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(e)
        self.keyboard = e.reason() in _KEYBOARD

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802 - Qt API
        key = e.key()
        if key in _ARROWS:
            x, y = _ARROWS[key]
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.steer(self.camera.moved(-STEP * x, STEP * y, self.height()))
            else:
                self.steer(self.camera.turned(TURN * x, TURN * y))
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.steer(self.camera.zoomed(1 / 1.25 if key == Qt.Key.Key_Minus else 1.25))
        elif key == Qt.Key.Key_Home:
            self.look(None)
        elif key == Qt.Key.Key_Space:
            self.playPressed.emit()
        elif key == Qt.Key.Key_Menu:
            self.build_menu().exec(self.mapToGlobal(self.rect().center()))
        else:
            super().keyPressEvent(e)

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("results.scene.view.overview"), lambda: self.look(None))
        self.menuFilled.emit(menu)
        return menu
