"""The diagram of a network: a card per branch, an arrow per connection, the flow from left to right.

It only draws and tells: what the cards say comes from ``NetworkView``, and every edit is a signal it answers
with a write of the document. A card is dragged by its body to move it and by the round handle at its outlet to
connect it; the arrow keys go from one card to the next, Enter opens one, Delete removes what is selected.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QIcon, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPainterPathStroker,
    QPen, QPolygonF, QResizeEvent, QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem, QWidget,
)

from ..live import Themed
from ..theme import tokens

WIDTH, HEIGHT = 276.0, 104.0  # a card
STEP_X, STEP_Y = 372.0, 140.0  # between cards of the next column and row
HANDLE = 6.0  # radius of the outlet's handle
MIN_ZOOM, MAX_ZOOM = 0.2, 2.5
OK, DROPPED, OFF, MISSING = "ok", "dropped", "off", "missing"  # what a card is: its colours

Position = tuple[float, float]


@dataclass(frozen=True)
class Card:
    index: int
    title: str
    subtitle: str = ""
    lines: tuple[str, ...] = ()  # the results
    state: str = OK
    note: str = ""  # over the results: why it is not like the others
    tooltip: str = ""


def _elided(p: QPainter, rect: QRectF, text: str, flags: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft) -> None:
    p.drawText(rect, flags | Qt.AlignmentFlag.AlignVCenter,
               QFontMetricsF(p.font()).elidedText(text, Qt.TextElideMode.ElideMiddle, rect.width()))


class BranchItem(QGraphicsItem):
    """A branch: its icon, name and kind, and what the last run gave."""

    def __init__(self, card: Card, icon: QIcon, diagram: NetworkDiagram):
        super().__init__()
        self.card, self.icon, self.diagram = card, icon, diagram
        self.links: list[LinkItem] = []
        self.target = False  # what is being connected can go here
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setToolTip(card.tooltip)
        self.setZValue(1)

    @property
    def inlet(self) -> QPointF:
        return self.pos() + QPointF(0, HEIGHT / 2)

    @property
    def outlet(self) -> QPointF:
        return self.pos() + QPointF(WIDTH, HEIGHT / 2)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt API
        return QRectF(-2, -2, WIDTH + HANDLE + 4, HEIGHT + 4)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(QRectF(0, 0, WIDTH, HEIGHT))
        path.addEllipse(QPointF(WIDTH, HEIGHT / 2), HANDLE + 3, HANDLE + 3)
        return path

    def on_handle(self, at: QPointF) -> bool:
        """Whether ``at``, of the scene, is over the handle that connects the branch."""
        away = at - self.outlet
        return bool(away.x() ** 2 + away.y() ** 2 <= (HANDLE + 4) ** 2)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: object) -> object:  # noqa: N802 - Qt API
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for link in self.links:
                link.follow()
        return super().itemChange(change, value)

    def _colours(self) -> tuple[str, str]:
        """The edge, and what is written on the note."""
        t = tokens()
        return {DROPPED: (t.error, t.error), MISSING: (t.warning, t.warning),
                OFF: (t.border_strong, t.muted)}.get(self.card.state, (t.control_border, t.muted))

    def paint(self, p: QPainter, _option: QStyleOptionGraphicsItem, _widget: QWidget | None = None) -> None:
        t, card = tokens(), self.card
        edge, noted = self._colours()
        off = card.state == OFF
        pen = QPen(QColor(t.accent if self.isSelected() or self.target else edge),
                   2 if self.isSelected() or self.target or card.state == DROPPED else 1)
        if off or card.state == MISSING:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(pen)
        p.setBrush(QColor(t.selection if self.isSelected() and not t.high_contrast else t.raised))
        p.drawRoundedRect(QRectF(0, 0, WIDTH, HEIGHT), 8, 8)
        self.icon.paint(p, 10, 10, 24, 24, mode=QIcon.Mode.Disabled if off else QIcon.Mode.Normal)
        base = QFont(p.font())
        bold = QFont(base)
        bold.setWeight(QFont.Weight.DemiBold)
        p.setFont(bold)
        p.setPen(QColor(t.muted if off else t.text))
        line = min(19.0, QFontMetricsF(bold).height())
        _elided(p, QRectF(44, 7, WIDTH - 54, line), card.title)
        p.setFont(base)
        p.setPen(QColor(t.muted))
        _elided(p, QRectF(44, 7 + line, WIDTH - 54, line), card.subtitle)
        lines = [(card.note, noted)] if card.note else []
        lines += [(text, t.text) for text in card.lines]
        for k, (text, colour) in enumerate(lines[:3]):
            p.setPen(QColor(colour))
            _elided(p, QRectF(12, 14 + (2 + k) * line, WIDTH - 24, line), text)
        p.setPen(QPen(QColor(t.accent if self.isSelected() else t.control_border), 1.5))
        p.setBrush(QColor(t.surface))
        p.drawEllipse(QPointF(WIDTH, HEIGHT / 2), HANDLE, HANDLE)


def _way(a: QPointF, b: QPointF) -> QPainterPath:
    path = QPainterPath(a)
    bend = max(40.0, abs(b.x() - a.x()) / 2)
    path.cubicTo(a + QPointF(bend, 0), b - QPointF(bend, 0), b)
    return path


class LinkItem(QGraphicsPathItem):
    """An arrow from a branch to the one it flows into."""

    def __init__(self, source: BranchItem, target: BranchItem, state: str = OK):
        super().__init__()
        self.source, self.target, self.state = source, target, state
        source.links.append(self)
        target.links.append(self)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.follow()

    @property
    def ends(self) -> tuple[int, int]:
        return self.source.card.index, self.target.card.index

    def follow(self) -> None:
        self.setPath(_way(self.source.outlet + QPointF(HANDLE, 0), self.target.inlet - QPointF(8, 0)))

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt API
        return super().boundingRect().adjusted(-8, -8, 12, 8)

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(12)  # easier to click than the line is wide
        return stroker.createStroke(self.path())

    def paint(self, p: QPainter, _option: QStyleOptionGraphicsItem, _widget: QWidget | None = None) -> None:
        t = tokens()
        colour = QColor(t.accent if self.isSelected() else {DROPPED: t.error, OFF: t.border_strong}.get(
            self.state, t.production))
        pen = QPen(colour, 3.0 if self.isSelected() else 2.0)
        if self.state == OFF:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self.path())
        tip = self.target.inlet - QPointF(1, 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(colour))
        p.drawPolygon(QPolygonF([tip, tip + QPointF(-10, -5), tip + QPointF(-10, 5)]))


class NetworkDiagram(Themed, QGraphicsView):
    chosen = Signal(object)  # the branches selected (a list of their numbers), or the connection (a pair)
    opened = Signal(int)
    connected = Signal(int, int)
    moved = Signal(object)  # {branch: (column, row)}
    removeAsked = Signal()  # noqa: N815 - Qt naming

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMinimumSize(240, 160)
        self.setMouseTracking(True)
        self.items_: dict[int, BranchItem] = {}
        self.can_connect: Callable[[int, int], bool] = lambda _a, _b: True
        self._from: BranchItem | None = None  # what is being connected
        self._line: QGraphicsPathItem | None = None
        self._before: dict[int, QPointF] = {}  # where the cards were when the button went down
        self._filling = False
        self._own_zoom = False  # the user zoomed: a refresh leaves the zoom alone
        self.scene_.selectionChanged.connect(self._selection)

    # ---- what it shows

    def show_network(self, cards: Iterable[Card], icons: Iterable[QIcon], places: Iterable[Position],
                     links: Iterable[tuple[int, int]]) -> None:
        """Draw it all again, with the same selection as long as it exists."""
        count, kept = len(self.items_), self.selection()
        self._filling = True
        self._from = self._line = None
        self.scene_.clear()
        self.items_ = {}
        for card, icon, (x, y) in zip(cards, icons, places):
            item = BranchItem(card, icon, self)
            self.scene_.addItem(item)
            item.setPos(x * STEP_X, y * STEP_Y)
            self.items_[card.index] = item
        for a, b in links:
            states = {self.items_[a].card.state, self.items_[b].card.state}
            self.scene_.addItem(LinkItem(self.items_[a], self.items_[b],
                                         DROPPED if self.items_[a].card.state == DROPPED else OFF if OFF in states else OK))
        self.scene_.setSceneRect(self.scene_.itemsBoundingRect().adjusted(-60, -60, 60, 60))
        self.select(kept)
        self._filling = False
        if count != len(self.items_) or not self._own_zoom:
            self.fit()

    def fit(self) -> None:
        """All of it in the view, no larger than 1:1."""
        self._own_zoom = False
        rect = self.scene_.itemsBoundingRect().adjusted(-24, -24, 24, 24)
        if not self.items_ or self.viewport().width() < 10:
            return
        self.resetTransform()
        room = self.viewport().rect()
        scale = min(1.0, room.width() / rect.width(), room.height() / rect.height())
        self.scale(max(MIN_ZOOM, scale), max(MIN_ZOOM, scale))
        self.centerOn(rect.center())

    def selection(self) -> list[int] | tuple[int, int]:
        items = self.scene_.selectedItems()
        branches = sorted(i.card.index for i in items if isinstance(i, BranchItem))
        links = [i.ends for i in items if isinstance(i, LinkItem)]
        return links[0] if links and not branches else branches

    def select(self, what: list[int] | tuple[int, int]) -> None:
        """Branches by their numbers (a list), or a connection by its ends (a pair)."""
        blocked = self.scene_.blockSignals(True)
        for item in self.scene_.items():
            item.setSelected(item.card.index in what if isinstance(item, BranchItem) and isinstance(what, list)
                             else isinstance(item, LinkItem) and item.ends == what)
        self.scene_.blockSignals(blocked)

    def _selection(self) -> None:
        if not self._filling:
            self.chosen.emit(self.selection())

    def apply_theme(self) -> None:
        self.viewport().update()

    # ---- the mouse

    def _branch_at(self, pos: QPointF) -> BranchItem | None:
        at = self.mapToScene(pos.toPoint())
        return next((i for i in self.items_.values() if i.contains(i.mapFromScene(at))), None)

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        item = self._branch_at(e.position())
        if e.button() == Qt.MouseButton.LeftButton and item is not None \
                and item.on_handle(self.mapToScene(e.position().toPoint())):
            self._from = item
            self._line = QGraphicsPathItem()
            self._line.setPen(QPen(QColor(tokens().accent), 2, Qt.PenStyle.DashLine))
            self.scene_.addItem(self._line)
            return
        self._before = {i: b.pos() for i, b in self.items_.items()}
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        at = self.mapToScene(e.position().toPoint())
        over = self._branch_at(e.position())
        if self._from is None or self._line is None:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor if over is not None and over.on_handle(at)
                                      else Qt.CursorShape.ArrowCursor)
            super().mouseMoveEvent(e)
            return
        self._aim(over)
        self._line.setPath(_way(self._from.outlet, at))

    def _aim(self, over: BranchItem | None) -> None:
        for item in self.items_.values():
            on = item is over and self._from is not None and self.can_connect(self._from.card.index, item.card.index)
            if item.target != on:
                item.target = on
                item.update()

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if self._from is not None:
            source, over = self._from, self._branch_at(e.position())
            self._stop_connecting()
            if over is not None and over is not source:
                self.connected.emit(source.card.index, over.card.index)
            return
        super().mouseReleaseEvent(e)
        moved = {i: (b.pos().x() / STEP_X, b.pos().y() / STEP_Y) for i, b in self.items_.items()
                 if i in self._before and b.pos() != self._before[i]}
        self._before = {}
        if moved:
            self._own_zoom = True  # what was put somewhere stays there on the screen
            self.moved.emit(moved)

    def _stop_connecting(self) -> None:
        self._aim(None)
        if self._line is not None:
            self.scene_.removeItem(self._line)
        self._from = self._line = None

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:  # noqa: N802 - Qt API
        item = self._branch_at(e.position())
        if item is not None:
            self.opened.emit(item.card.index)

    def wheelEvent(self, e: QWheelEvent) -> None:  # noqa: N802 - Qt API
        self.zoom(1.0015 ** e.angleDelta().y())

    def zoom(self, factor: float) -> None:
        now = self.transform().m11()
        factor = min(MAX_ZOOM, max(MIN_ZOOM, now * factor)) / now
        self._own_zoom = True
        self.scale(factor, factor)

    def resizeEvent(self, e: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        if not self._own_zoom:
            self.fit()

    # ---- the keyboard

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802 - Qt API
        now = self.selection()
        steps = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if e.key() in steps and self.items_:
            self._next(now[0] if now else None, *steps[Qt.Key(e.key())])
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(now, list) and now:
            self.opened.emit(now[0])
        elif e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and now:
            self.removeAsked.emit()
        elif e.key() == Qt.Key.Key_Escape and self._from is not None:
            self._stop_connecting()
        else:
            super().keyPressEvent(e)

    def _next(self, index: int | None, dx: int, dy: int) -> None:
        """Select the nearest card in a direction."""
        start = self.items_.get(index) if index is not None else None
        if start is None:
            best: BranchItem | None = self.items_[min(self.items_)]
        else:
            def far(item: BranchItem) -> float:
                d = item.pos() - start.pos()
                along = d.x() / STEP_X * dx + d.y() / STEP_Y * dy
                aside = abs(d.x() / STEP_X * dy) + abs(d.y() / STEP_Y * dx)
                return along + 2 * aside if along > 0.01 else float("inf")

            best = min(self.items_.values(), key=far)
            best = best if far(best) < float("inf") else None
        if best is not None:
            self.select([best.card.index])
            self.ensureVisible(best)
            self._selection()
