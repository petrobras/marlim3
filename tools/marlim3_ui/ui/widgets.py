"""Small reusable widgets: panels, banner, help card, schema tooltips."""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QPainter, QPalette
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QMenu, QScrollArea, QSizePolicy, QSplitter, QStyle,
    QStackedWidget, QStyleOptionComboBox, QStylePainter, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from .live import Retranslatable, say
from ..core import jsonpointer as jp
from ..core import unit_system as us
from ..core import units as un
from ..core.i18n import tr
from ..core.presentation import format_cell
from ..core.schema import PropertyHelp


def unit_text(unit: str, pointer: str) -> str:
    """The engine's unit of a field, and the unit the interface shows it in when they differ."""
    shown = us.current().shown(unit, us.key_of(pointer))
    if shown == un.label(unit) or shown == unit:
        return unit
    return f"{unit} ({tr('help.shownIn', unit=shown)})"


def engine_unit(docs, pointer: str) -> str | None:
    """The engine's unit of the value (or of the list's values) at ``pointer``."""
    info = docs.help_for(pointer)
    return info.unit if info is not None else None


def shown_value(docs, pointer: str, value: Any) -> str:
    """``value`` (stored at ``pointer``) as a cell shows it, in the unit chosen in Preferências › Unidades."""
    unit = engine_unit(docs, pointer)
    return us.display_text(value, unit, us.key_of(pointer)) if unit else format_cell(value)


def typed_value(docs, pointer: str, text: str) -> str | None:
    """``text`` typed for ``pointer`` as the engine's text; ``None``, with the reason told, for a unit of
    another quantity."""
    unit = engine_unit(docs, pointer)
    doc = getattr(docs, "doc", None)
    node = doc.node(pointer) if doc is not None and doc.visual_ok else None
    try:
        return us.engine_text(text, unit, us.key_of(pointer), previous=node.to_python() if node is not None else None)
    except us.UnitError as e:
        shown = us.current().shown(unit, us.key_of(pointer)) if unit else "—"
        docs.error.emit(tr("units.err.typed", unit=str(e), expected=shown))
        return None


def help_tooltip(help: PropertyHelp | None, pointer: str) -> str:
    """Rich tooltip with the same metadata as the help card."""
    rows = [(tr("help.path"), jp.display(pointer))]
    if help is not None and help.known:
        rows.append((tr("help.unit"), unit_text(help.unit, pointer) if help.unit else tr("help.notInformed")))
        rows.append((tr("help.default"), help.default_text if help.has_default else tr("help.notInformed")))
        desc = help.description or tr("help.noDescription")
    else:
        rows.append((tr("help.unit"), tr("help.notInformed")))
        rows.append((tr("help.default"), tr("help.notInformed")))
        desc = tr("help.noDescription")
    body = "".join(
        f"<tr><td style='padding-right:10px;opacity:.7'>{html.escape(k)}</td><td>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    return f"<qt><table>{body}</table><p style='max-width:420px'>{html.escape(desc)}</p></qt>"


def _height_at(item, width: int) -> int:
    """The height of a layout item: one that wraps itself (a row of chips) is as high as ``width`` makes it."""
    return item.heightForWidth(width) if item.hasHeightForWidth() else item.sizeHint().height()


class FlowLayout(QLayout):
    """Left-to-right row that wraps onto more lines instead of widening the window.

    Its minimum width is that of the widest item, so a row of controls never
    makes the window wider than the screen (a Wayland compositor kills a client
    whose window outgrows its maximised size). ``trailing`` items are pushed to
    the right end of the last line, like a button after a stretch.
    """

    def __init__(self, parent: QWidget | None = None, spacing: int = 8):
        super().__init__(parent)
        self._items: list = []
        self._trailing: set[int] = set()
        self.setSpacing(spacing)

    def addItem(self, item) -> None:  # noqa: N802 - Qt API
        self._items.append(item)

    def add_trailing(self, w: QWidget) -> None:
        self.addWidget(w)
        self._trailing.add(id(self._items[-1]))

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802 - Qt API
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802 - Qt API
        if 0 <= i < len(self._items):
            item = self._items.pop(i)
            self._trailing.discard(id(item))
            return item
        return None

    def expandingDirections(self):  # noqa: N802 - Qt API
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt API
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        m = self.contentsMargins()
        visible = [i for i in self._items if not i.isEmpty()]
        w = sum(i.sizeHint().width() for i in visible) + self.spacing() * max(0, len(visible) - 1)
        h = max((i.sizeHint().height() for i in visible), default=0)
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt API
        m = self.contentsMargins()
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        gap = self.spacing()
        lines: list[list] = [[]]
        x = 0
        for item in self._items:
            if item.isEmpty():
                continue
            w = item.sizeHint().width()
            if lines[-1] and x + w > area.width():
                lines.append([])
                x = 0
            lines[-1].append(item)
            x += w + gap
        y = area.y()
        for line in lines:
            if not line:
                continue
            widths = [min(i.sizeHint().width(), area.width()) for i in line]
            heights = [_height_at(i, w) for i, w in zip(line, widths)]
            height = max(heights)
            if apply:
                trailing = [i for i in line if id(i) in self._trailing]
                x = area.x()
                for item, w, h in zip(line, widths, heights):
                    if item is (trailing[0] if trailing else None):
                        rest = sum(widths[line.index(item):]) + gap * (len(line) - line.index(item) - 1)
                        x = max(x, area.right() + 1 - rest)
                    item.setGeometry(QRect(QPoint(x, y + (height - h) // 2), QSize(w, h)))
                    x += w + gap
            y += height + gap
        return y - gap - rect.y() + m.bottom()


class ElidedLabel(QLabel):
    """One-line label that elides the middle of long text (paths) instead of widening its parent.

    ``text()`` keeps the full text; set a tooltip to show it on hover.
    """

    MIN_WIDTH = 80

    def __init__(self, text: str = "", parent: QWidget | None = None, **kw):
        super().__init__(text, parent, **kw)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.MIN_WIDTH, super().minimumSizeHint().height())

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        p = QPainter(self)
        r = self.contentsRect()
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(r, int(self.alignment()),
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, r.width()))


MIN_SCROLL_BODY = 64  # a scrollable pane's body never gets shorter than this


class Panel(QFrame):
    """Rounded surface with a header (title + actions) and a body."""

    # Set by ``PaneSplitter.add_pane`` on the panels it holds.
    collapse_btn: QToolButton
    collapsed: bool
    rail: QToolButton  # the small button that shows the pane again once hidden

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QFrame(objectName="panelHeader")
        h = QHBoxLayout(self.header)
        h.setContentsMargins(12, 8, 8, 8)
        h.setSpacing(8)
        self.raw_title = title
        self.title = QLabel(title, objectName="panelTitle")
        h.addWidget(self.title)
        h.addStretch(1)
        self.actions = h
        outer.addWidget(self.header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        outer.addWidget(self.body, 1)
        self.frame = self.body  # what is shown below the header: the body, or the scroll area around it

    def make_scrollable(self) -> None:
        """Put the body in a vertical scroll area: the pane can then be shorter than its content
        (a short window scrolls the pane instead of growing past the screen)."""
        if self.frame is not self.body:
            return
        outer = self.layout()
        outer.removeWidget(self.body)
        scroll = QScrollArea(objectName="panelScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.body)
        scroll.setMinimumHeight(MIN_SCROLL_BODY)
        outer.addWidget(scroll, 1)
        self.frame = scroll

    def make_inline(self) -> None:
        """One row: the title, the body and the actions side by side (a strip such as the timeline)."""
        outer, h = self.layout(), self.header.layout()
        if self.frame is not self.body or outer is None or not isinstance(h, QHBoxLayout):
            return
        outer.removeWidget(self.body)
        h.takeAt(1)  # the stretch between the title and the actions: the body fills it
        h.insertWidget(1, self.body, 1)
        h.setContentsMargins(12, 0, 6, 0)
        self.header.setObjectName("panelInline")

    def add_action(self, w: QWidget) -> None:
        self.actions.addWidget(w)

    def set_title(self, title: str) -> None:
        self.raw_title = title
        self.title.setText(title)


class ElidingComboBox(QComboBox):
    """A combo box that can be narrower than its items: the current text ends in "…" and the tooltip shows it whole.

    Its minimum width is ``chars`` characters, whatever the length of the items, so a narrow pane
    never needs a horizontal scroll bar.
    """

    def __init__(self, parent: QWidget | None = None, chars: int = 10):
        super().__init__(parent)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(chars)
        self.currentTextChanged.connect(lambda _t: self._update_tip())

    def _label_width(self, opt: QStyleOptionComboBox) -> int:
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        icon = self.iconSize().width() + 4 if not opt.currentIcon.isNull() else 0
        return max(0, field.width() - icon - 2)

    def elided_text(self) -> str:
        """The current text as it is shown (ending in "…" when it does not fit)."""
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        return self.fontMetrics().elidedText(opt.currentText, Qt.TextElideMode.ElideRight, self._label_width(opt))

    def _update_tip(self) -> None:
        text = self.currentText()
        self.setToolTip(plain_tip(text) if not self.isEditable() and self.elided_text() != text else "")

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self._update_tip()

    def paintEvent(self, _e) -> None:  # noqa: N802 - Qt API
        painter = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        if self.currentIndex() < 0 and self.placeholderText():
            palette = QPalette(opt.palette)  # the option's palette may be a copy: change one and set it back
            palette.setBrush(QPalette.ColorRole.ButtonText, palette.placeholderText())
            opt.palette = palette
            opt.currentText = self.placeholderText()
        if not self.isEditable():
            opt.currentText = self.fontMetrics().elidedText(opt.currentText, Qt.TextElideMode.ElideRight,
                                                            self._label_width(opt))
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)


def alive(obj) -> bool:
    """False once the Qt object behind ``obj`` was deleted (late background answers check this)."""
    from shiboken6 import isValid

    return obj is not None and isValid(obj)


def connect_while(owner: QObject, signal, fn) -> None:
    """``signal.connect(fn)`` until ``owner`` is destroyed: an app-wide signal (``services()``) must not
    call a lambda that holds a closed window (Qt drops bound methods by itself, not lambdas)."""
    signal.connect(fn)

    def gone(*_a) -> None:  # holds the signal and fn only, never owner
        try:
            signal.disconnect(fn)
        except (RuntimeError, TypeError):
            pass

    owner.destroyed.connect(gone)


def context_menu(widget: QWidget, builder) -> None:
    """Right-click on ``widget`` shows ``builder(pos)`` (a QMenu, or None for nothing).

    For scroll areas (lists, tables, trees, editors) ``pos`` is in viewport coordinates.
    """
    target = widget.viewport() if hasattr(widget, "viewport") else widget
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def show(pos) -> None:
        menu = builder(pos)
        if menu is not None and not menu.isEmpty():
            menu.exec(target.mapToGlobal(pos))

    widget.customContextMenuRequested.connect(show)


def _chevron(name: str):
    from . import icons

    return icons.icon(name, "muted", active="text")


def plain(label: QLabel) -> QLabel:
    """``label`` shows texts of files or of the model: as they are, never read as HTML (Qt guesses otherwise, and
    an ``<img>`` there would load a file, or ask a server for it)."""
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def plain_tip(text: str) -> str:
    """``text`` of a file or of the model as a tooltip, which has no format to set."""
    return f"<qt>{html.escape(text)}</qt>".replace("\n", "<br>") if "<" in text else text


def icon_button(name: str, tooltip: str = "", accessible: str | None = None, color: str = "muted",
                size: int = 16, key: str = "") -> QToolButton:
    """A borderless button showing only icon ``name`` (``icons.SEMANTIC``); the tooltip names it and is its
    accessible name too, since there is no text. ``key``: the tooltip by its key, which follows the language."""
    from . import icons

    b = ghost_button("", tooltip, accessible or tooltip)
    b.setIcon(icons.icon(name, color, active="text"))
    b.setIconSize(icons.icon_size(size))
    b.setProperty("icon", name)
    return say(b, setToolTip=key, setAccessibleName=key) if key else b


def ghost_button(text: str, tooltip: str = "", accessible: str | None = None) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setProperty("role", "ghost")
    b.setToolTip(tooltip)
    b.setAccessibleName(accessible or tooltip or text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return b


class Banner(QFrame):
    """Visible, dismissible message area. An error stays until dismissed, or until what it is ``about`` is put
    right (``settle``): a message must not outlive the error it tells."""

    dismissed = Signal(str)  # closed by the user: what the message was about

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        from .components.icon_label import IconView

        self.icon = IconView(size=18)
        self.text = plain(QLabel())
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.extra = QHBoxLayout()
        self.close_btn = icon_button("close", key="app.dismiss")
        self.close_btn.clicked.connect(self._dismiss)
        self.about = ""
        self._told = QTimer(self, singleShot=True, interval=0)  # active during the event that told the message
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.text, 1)
        lay.addLayout(self.extra)
        lay.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.hide()

    def show_message(self, kind: str, message: str, actions: list[QWidget] | None = None, about: str = "") -> None:
        from . import icons

        while self.extra.count():
            w = self.extra.takeAt(0).widget()
            if w:
                w.deleteLater()
        for a in actions or []:
            self.extra.addWidget(a)
        self.setProperty("kind", kind)
        self.icon.setIcon(icons.status_icon(kind))
        self.kind, self.about = kind, about
        self.text.setText(message)
        self.style().unpolish(self)
        self.style().polish(self)
        self.show()
        self._told.start()

    def tells(self, *about: str) -> bool:
        """The message shown is about one of these."""
        return not self.isHidden() and self.about in about

    @property
    def just_told(self) -> bool:
        return self._told.isActive()

    def settle(self, about: str, left: str = "") -> None:
        """What a message is about was put right: it goes, or says what is ``left``. A message about something
        else stays, and so does one told in this same event: a click may commit a cell, which is refused, and
        then make an edit of its own."""
        if self.tells(about) and not self.just_told:
            self.text.setText(left)
            self.setHidden(not left)

    def _dismiss(self) -> None:
        self.hide()
        self.dismissed.emit(self.about)


class BannerSlot(QWidget):
    """Holds a ``Banner`` with margins around it, and takes no room while the banner is hidden."""

    def __init__(self, banner: Banner, margins: tuple[int, int, int, int] = (12, 8, 12, 0),
                 parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*margins)
        lay.addWidget(banner)
        self.banner = banner
        banner.installEventFilter(self)
        self.setVisible(not banner.isHidden())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if obj is self.banner and event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.ShowToParent,
                                                   QEvent.Type.HideToParent):
            self.setVisible(not self.banner.isHidden())
        return False


class HelpCard(Retranslatable, QFrame):
    """Compact help for the selected object/cell."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("helpCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.title = QLabel(tr("help.title"), objectName="panelTitle")
        self.toggle = icon_button("collapse", tr("help.collapse"))
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.toggle)
        lay.addLayout(head)
        self.content = QWidget()
        grid = QGridLayout(self.content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        self.labels: dict[str, QLabel] = {}
        self.values: dict[str, QLabel] = {}
        for row, key in enumerate(("path", "unit", "default")):
            lab = QLabel(objectName="helpLabel")
            val = QLabel()
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            val.setWordWrap(True)
            grid.addWidget(lab, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(val, row, 1)
            self.labels[key], self.values[key] = lab, val
        grid.setColumnStretch(1, 1)
        self.description = QTextBrowser()
        self.description.setOpenLinks(False)
        self.description.setMaximumHeight(96)
        self.description.setMinimumHeight(40)
        self.description.setFrameShape(QFrame.Shape.NoFrame)
        grid.addWidget(self.description, 3, 0, 1, 2)
        lay.addWidget(self.content)
        self._collapsed = False
        self.retranslate()

    def _toggle(self) -> None:
        self._collapsed = not self._collapsed
        self.content.setVisible(not self._collapsed)
        self.toggle.setIcon(_chevron("expand" if self._collapsed else "collapse"))
        name = tr("help.expand") if self._collapsed else tr("help.collapse")
        self.toggle.setToolTip(name)
        self.toggle.setAccessibleName(name)

    def retranslate(self) -> None:
        self.title.setText(tr("help.title"))
        self.labels["path"].setText(tr("help.path"))
        self.labels["unit"].setText(tr("help.unit"))
        self.labels["default"].setText(tr("help.default"))
        name = tr("help.expand") if self._collapsed else tr("help.collapse")
        self.toggle.setToolTip(name)
        self.toggle.setAccessibleName(name)

    def show_help(self, pointer: str, help: PropertyHelp | None) -> None:
        self.values["path"].setText(jp.display(pointer))
        known = help is not None and help.known
        self.values["unit"].setText(unit_text(help.unit, pointer) if known and help.unit else "-")
        self.values["default"].setText(help.default_text if known and help.has_default else "-")
        desc = help.description if known and help.description else tr("help.noDescription")
        extras = []
        if known and help.type:
            extras.append(f"{tr('help.type')}: {help.type}")
        if known and help.enum:
            extras.append(f"{tr('help.options')}: " + ", ".join(str(v) for v in help.enum))
        self.description.setPlainText(desc + ("\n\n" + "\n".join(extras) if extras else ""))


class WhenShown(QObject):
    """Runs work for a widget now when it is visible, otherwise once, the next time it is shown: pages
    that are not on screen do not recompute on every change of the model (switching tabs stays fast)."""

    def __init__(self, widget: QWidget, fn: Callable[[], None]):
        super().__init__(widget)
        self.widget, self.fn, self.pending = widget, fn, False
        widget.installEventFilter(self)

    def __call__(self, *_a) -> None:
        if self.widget.isVisible():
            self.pending = False
            self.fn()
        else:
            self.pending = True

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if obj is self.widget and event.type() == QEvent.Type.Show and self.pending:
            self.pending = False
            self.fn()
        return False


class LazyRefresh:
    """Mixin: ``request_refresh`` redraws now when visible, otherwise on the next show."""

    _stale = False

    def request_refresh(self, *_a) -> None:
        if self.isVisible():
            self._stale = False
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        if self._stale:
            self._stale = False
            self.refresh()


def swap_in(stack: QStackedWidget, index: int, widget: QWidget) -> None:
    """Put ``widget``, built on first use, in the place of the placeholder at ``index`` in ``stack`` (shown if
    it was). No ``currentChanged``: for whoever listens, the page or view shown is the same one."""
    placeholder = stack.widget(index)
    shown = stack.currentIndex() == index
    blocked = stack.blockSignals(True)
    stack.insertWidget(index, widget)
    if shown:
        stack.setCurrentIndex(index)
    if placeholder is not None:
        stack.removeWidget(placeholder)
        placeholder.deleteLater()
    stack.blockSignals(blocked)


# ---------------------------------------------------------------- collapsible panes

QWIDGETSIZE_MAX = (1 << 24) - 1
REVEAL_SIZE = 22  # the button that shows a hidden pane again
REVEAL_GAP = 4


class _Reveal(QToolButton):
    """A hidden pane: a small round button over the edge of the pane that took its place; a click shows
    the pane again. It lives on that neighbour (never in the splitter, which would take it as a pane)."""

    def __init__(self, pane: QWidget) -> None:
        super().__init__(pane)  # goes with its pane until a neighbour takes it
        self.setObjectName("paneReveal")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(REVEAL_SIZE, REVEAL_SIZE)
        self.setIconSize(QSize(14, 14))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.hide()


def _shown(splitter: QSplitter, indices: range | None = None) -> list[QWidget]:
    """The widgets of ``splitter`` that are not hidden, in order (or those at ``indices``)."""
    out = []
    for j in indices if indices is not None else range(splitter.count()):
        w = splitter.widget(j)
        if w is not None and not w.isHidden():
            out.append(w)
    return out


def _visible_children(w: QWidget, besides: QWidget | None = None) -> list[QWidget]:
    return [c for c in w.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if c is not besides and not c.isHidden() and not c.isWindow() and not isinstance(c, _Reveal)]


class PaneSplitter(QSplitter):
    """Splitter whose :class:`Panel` children hide and come back.

    Each pane gets a chevron in its header. A hidden pane gives its space to the other panes, and a
    small button over the edge of its neighbour shows it again (with the size it had). When every
    pane of the splitter is hidden, the splitter hides too, with the widgets around it that held
    nothing else, up to a splitter that gives the space to its other side. ``state``/``restore``
    save sizes and hidden panes (sizes of hidden panes are the remembered ones).
    """

    collapsedChanged = Signal(str, bool)

    def __init__(self, orientation, parent: QWidget | None = None):
        super().__init__(orientation, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(6)
        self.panes: dict[str, Panel] = {}
        self._saved: dict[str, int] = {}
        self._detached: dict[str, tuple[int, list[int], bool]] = {}  # key -> index, sizes, collapsed
        self._gone: list[QWidget] = []  # what this splitter hid because all its panes are: itself first
        self._hosts: set[QWidget] = set()  # widgets carrying reveal buttons (resizes move the buttons)

    @property
    def horizontal(self) -> bool:
        return self.orientation() == Qt.Orientation.Horizontal

    def add_pane(self, key: str, panel: Panel, stretch: int = 0, scroll: bool | None = None) -> None:
        """``scroll``: the body scrolls when the pane is shorter than its content; by default in a
        vertical splitter, so stacked panes never add up to more than the screen."""
        if scroll if scroll is not None else not self.horizontal:
            panel.make_scrollable()
        self.addWidget(panel)
        self.setStretchFactor(self.count() - 1, stretch)
        btn = ghost_button("", "")
        btn.setObjectName("paneToggle")
        btn.clicked.connect(lambda: self.set_collapsed(key, not self.is_collapsed(key)))
        panel.add_action(btn)
        panel.collapse_btn = btn
        reveal = _Reveal(panel)
        reveal.clicked.connect(lambda: self.set_collapsed(key, False))
        panel.rail = reveal
        panel.collapsed = False
        self.panes[key] = panel
        self.refresh_labels()

    def is_collapsed(self, key: str) -> bool:
        return self.panes[key].collapsed

    # ---- a pane shown elsewhere (a drawer)

    def is_detached(self, key: str) -> bool:
        return key in self._detached

    def detach(self, key: str) -> Panel:
        """Take pane ``key`` out (to show it elsewhere, closed at first). It stays in ``panes``:
        ``set_collapsed`` then only records the state and emits ``collapsedChanged``, so the
        menus and toggles keep working; ``attach`` puts it back as it was."""
        p = self.panes[key]
        if key not in self._detached:
            self._detached[key] = (self.indexOf(p), self.state()["sizes"], p.collapsed)
            if p.collapsed:  # shown elsewhere, it is open or hidden as a whole
                self.set_collapsed(key, False)
                self._detached[key] = (*self._detached[key][:2], True)
            p.setParent(None)
            p.collapsed = True
            p.rail.hide()
            self.refresh_labels()  # its toggle now closes the drawer
            self._reflow()
        return p

    def attach(self, key: str) -> None:
        if key not in self._detached:
            return
        index, sizes, collapsed = self._detached.pop(key)
        p = self.panes[key]
        p.collapsed = False
        self.insertWidget(index, p)
        p.show()
        self._reflow()
        self.restore(sizes, [k for k, q in self.panes.items() if q.collapsed] + ([key] if collapsed else []))
        self.collapsedChanged.emit(key, p.collapsed)  # the drawer's state is gone: tell the toggles

    def set_collapsed(self, key: str, on: bool) -> None:
        p = self.panes[key]
        if p.collapsed == on:
            return
        p.collapsed = on
        if key in self._detached:
            self.collapsedChanged.emit(key, on)
            return
        i = self.indexOf(p)
        if on:
            sizes = self.sizes()
            if sizes[i] > 0:
                self._saved[key] = sizes[i]
            p.hide()  # the other panes take the space
            self._reflow()
        else:
            p.show()
            self._reflow()
            self._give_back(i, self._saved.get(key))
        self.refresh_labels()
        self.collapsedChanged.emit(key, on)

    def _open_others(self, i: int) -> list[int]:
        return [j for j in range(self.count()) if j != i and (w := self.widget(j)) is not None and not w.isHidden()]

    def _give_back(self, i: int, want: int | None) -> None:
        sizes = self.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        want = want or total // max(1, self.count())
        others = self._open_others(i)
        if not others:
            return
        need = max(0, want - sizes[i])
        for j in sorted(others, key=lambda j: -sizes[j]):
            take = min(need, max(0, sizes[j] - 80))
            sizes[j] -= take
            sizes[i] += take
            need -= take
            if need <= 0:
                break
        self.setSizes(sizes)

    # ---- hiding the splitter itself, and the reveal buttons

    def _reflow(self) -> None:
        """Hide this splitter when nothing in it is shown (and show it back), then place the buttons."""
        empty = self.count() > 0 and not _shown(self)
        if empty and not self._gone:
            chain: list[QWidget] = [self]
            w: QWidget = self
            parent = w.parentWidget()
            while (parent is not None and not isinstance(parent, (QSplitter, QStackedWidget))
                   and not parent.isWindow() and not _visible_children(parent, besides=w)):
                w, parent = parent, parent.parentWidget()
                chain.append(w)
            if not isinstance(parent, QSplitter):  # no splitter to take the space: hide only this one
                chain = [self]
            for g in chain:
                g.hide()
            self._gone = chain
        elif not empty and self._gone:
            for g in reversed(self._gone):
                g.show()
            self._gone = []
        outer = self.parentWidget()
        if isinstance(outer, PaneSplitter):
            outer._reflow()
        self.place_reveals()

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ParentChange and self._gone:  # moved (Tramo ↔ Tabela): start again there
            for g in self._gone[1:]:
                g.show()
            self._gone = [self]
            QTimer.singleShot(0, self._reflow)
        return super().event(e)

    def _beside(self, splitter: QSplitter, w: QWidget) -> tuple[QWidget | None, str]:
        """The shown widget of ``splitter`` next to ``w``, and which of its edges faces ``w``."""
        i = splitter.indexOf(w)
        after = _shown(splitter, range(i + 1, splitter.count()))
        if after:
            return after[0], "start"
        before = _shown(splitter, range(i - 1, -1, -1))
        return (before[0], "end") if before else (None, "start")

    @staticmethod
    def _leaf(w: QWidget, edge: str) -> QWidget:
        """A widget that can carry the button: not a splitter (it would take the button as a pane)."""
        while isinstance(w, QSplitter):
            shown = _shown(w)
            if not shown:
                break
            w = shown[0] if edge == "start" else shown[-1]
        return w

    def place_reveals(self) -> None:
        """Each hidden pane's button over the edge of the widget that took its place."""
        groups: dict[tuple[int, str, bool], tuple[QWidget, list[QToolButton]]] = {}
        for key, p in self.panes.items():
            reveal = p.rail
            if not p.collapsed or key in self._detached:
                reveal.hide()
                continue
            splitter: QSplitter = self
            w: QWidget = p
            if self._gone:  # the whole splitter is hidden: the edge of what took its space
                w = self._gone[-1]
                parent = w.parentWidget()
                splitter = parent if isinstance(parent, QSplitter) else self
            beside, edge = self._beside(splitter, w) if splitter.indexOf(w) >= 0 else (None, "start")
            if beside is None and self._gone:
                beside = w.parentWidget()
            if beside is None:
                reveal.hide()
                continue
            host = self._leaf(beside, edge)
            if reveal.parentWidget() is not host:
                reveal.setParent(host)
            if host not in self._hosts:
                host.installEventFilter(self)
                self._hosts.add(host)
            horizontal = splitter.orientation() == Qt.Orientation.Horizontal
            groups.setdefault((id(host), edge, horizontal), (host, []))[1].append(reveal)
            icon = ("collapsed" if edge == "start" else "collapse-left") if horizontal else (
                "expand" if edge == "start" else "collapse")
            reveal.setIcon(_chevron(icon))
            reveal.setProperty("icon", icon)
        for (_h, edge, horizontal), (host, buttons) in groups.items():
            span = len(buttons) * REVEAL_SIZE + (len(buttons) - 1) * REVEAL_GAP
            for n, reveal in enumerate(buttons):
                along = n * (REVEAL_SIZE + REVEAL_GAP)
                if horizontal:
                    x = 0 if edge == "start" else host.width() - REVEAL_SIZE
                    y = (host.height() - span) // 2 + along
                else:
                    x = (host.width() - span) // 2 + along
                    y = 0 if edge == "start" else host.height() - REVEAL_SIZE
                reveal.move(x, y)
                reveal.show()
                reveal.raise_()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 - Qt API
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Show) and obj in self._hosts:
            self.place_reveals()
        return False

    def refresh_labels(self) -> None:
        for p in self.panes.values():
            name = p.raw_title
            first = self.indexOf(p) == 0
            p.rail.setToolTip(tr("panel.expand", name=name))
            p.rail.setAccessibleName(tr("panel.expand", name=name))
            if any(q is p for k, q in self.panes.items() if k in self._detached):
                p.collapse_btn.setIcon(_chevron("close"))
                p.collapse_btn.setProperty("icon", "close")
                p.collapse_btn.setToolTip(tr("panel.collapse", name=name))
                p.collapse_btn.setAccessibleName(tr("panel.collapse", name=name))
                continue
            if self.horizontal:
                name_ = "collapse-left" if first else "collapse-right"
            else:
                name_ = "collapse"
            p.collapse_btn.setIcon(_chevron(name_))
            p.collapse_btn.setProperty("icon", name_)
            tip = tr("panel.collapse", name=name)
            p.collapse_btn.setToolTip(tip)
            p.collapse_btn.setAccessibleName(tip)

    def state(self) -> dict:
        if self._detached:  # what it was before, so a detached pane changes nothing saved
            return {"sizes": next(iter(self._detached.values()))[1],
                    "collapsed": [k for k, p in self.panes.items() if p.collapsed and k not in self._detached]
                    + [k for k, v in self._detached.items() if v[2]]}
        sizes = self.sizes()
        for key, p in self.panes.items():
            if p.collapsed and key in self._saved:
                sizes[self.indexOf(p)] = self._saved[key]
        return {"sizes": sizes, "collapsed": [k for k, p in self.panes.items() if p.collapsed]}

    def restore(self, sizes, collapsed) -> bool:
        """Apply saved sizes and hidden panes; True when the sizes were usable."""
        try:
            sizes = [int(s) for s in (sizes or [])]
        except (TypeError, ValueError):
            sizes = []
        usable = len(sizes) == self.count() and sum(sizes) > 0
        if usable:
            for key, p in self.panes.items():
                self._saved[key] = sizes[self.indexOf(p)]
        for key in self.panes:
            if key not in self._detached:  # a pane in a drawer keeps its own state
                self.set_collapsed(key, key in (collapsed or []))
        if usable:
            self.setSizes(sizes)
        return usable

    def fit(self, key: str, size: int) -> None:
        """Grow pane ``key`` towards ``size`` px; the other open panes share the rest, never below their minimum."""
        p = self.panes[key]
        i = self.indexOf(p)
        others = self._open_others(i)
        sizes = self.sizes()
        if p.collapsed or not others or sum(sizes) <= 0:
            return

        def minimum(w: QWidget) -> int:
            hint, least = w.minimumSizeHint(), w.minimumSize()
            return max(hint.width(), least.width()) if self.horizontal else max(hint.height(), least.height())

        free = sizes[i] + sum(sizes[j] for j in others)
        sizes[i] = max(sizes[i], min(size, free - sum(minimum(self.widget(j)) for j in others)))
        share, extra = divmod(free - sizes[i], len(others))
        for n, j in enumerate(others):
            sizes[j] = share + (1 if n < extra else 0)
        self.setSizes(sizes)


# ---------------------------------------------------------------- ▥: the panes of a window

PaneRef = tuple[PaneSplitter, str]


class PanesButton(Retranslatable, QToolButton):
    """▥: a menu with every pane of the window shown now (checked when visible) and *Mostrar todos*.

    ``panes`` gives the (splitter, pane key) pairs to offer, asked each time the menu opens (they
    follow the view shown). ``before_hide`` runs before a pane is hidden (drafts to apply)."""

    def __init__(self, panes: Callable[[], list[PaneRef]], before_hide: Callable[[], None] | None = None,
                 parent: QWidget | None = None):
        from . import icons

        super().__init__(parent)
        self.panes = panes
        self.before_hide = before_hide
        self.setObjectName("panelsButton")
        self.setProperty("role", "ghost")
        self.setProperty("icon", "panes")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setIconSize(icons.icon_size(18))
        self.setIcon(icons.icon("panes", "muted", active="text"))
        self.menu_ = QMenu(self)
        self._show_all: QAction | None = None
        self.menu_.aboutToShow.connect(self.fill)
        self.setMenu(self.menu_)
        self.retranslate()

    def retranslate(self) -> None:
        self.setToolTip(tr("panel.choose"))
        self.setAccessibleName(tr("panel.choose"))

    def fill(self) -> None:
        menu = self.menu_
        menu.clear()
        panes = self.panes()
        for sp, key in panes:
            act = menu.addAction(sp.panes[key].raw_title)
            act.setCheckable(True)
            act.setChecked(not sp.is_collapsed(key))
            act.toggled.connect(lambda on, sp=sp, key=key: self.set_visible(sp, key, on))
        self._show_all = None
        if panes:
            menu.addSeparator()
            self._show_all = menu.addAction(tr("panel.showAll"), self.show_all)
            self._show_all.setEnabled(any(sp.is_collapsed(key) for sp, key in panes))

    def set_visible(self, sp: PaneSplitter, key: str, visible: bool) -> None:
        if not visible and self.before_hide is not None:
            self.before_hide()
        sp.set_collapsed(key, not visible)
        if self._show_all is not None:  # the menu may still be open
            self._show_all.setEnabled(any(s.is_collapsed(k) for s, k in self.panes()))

    def show_all(self) -> None:
        for sp, key in self.panes():
            sp.set_collapsed(key, False)


def remember_panes(splitter: PaneSplitter, prefs, key: str, hidden: tuple[str, ...] = ()) -> None:
    """Restore ``splitter``'s sizes and hidden panes from ``prefs`` (``hidden`` before anything was
    saved) and keep them there as they change."""
    from ..app import preferences as pref

    saved = pref.PANE_COLLAPSED.of(key)
    splitter.restore(prefs.get(pref.PANE_SIZES.of(key)), prefs.get(saved) if prefs.contains(saved) else list(hidden))

    def save(*_a) -> None:
        st = splitter.state()
        prefs.set(pref.PANE_SIZES.of(key), st["sizes"])
        prefs.set(saved, st["collapsed"])

    splitter.splitterMoved.connect(save)
    splitter.collapsedChanged.connect(save)
