"""Two indicators of the open model in the command bar, each with a menu to change it:
*Transiente / Permanente* and *BlackOil / Tabela / Composicional* (rules in ``core/run_mode.py``).

A change is one edit of the model (one undo step); choosing Transiente adds a ``tempo`` object when
the model has none, and says so.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget

from ...core import run_mode as rm
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable

LABELS = {"transient": "mode.regime.transient", "steady": "mode.regime.steady",
          "blackoil": "mode.fluid.blackoil", "table": "mode.fluid.table", "compositional": "mode.fluid.compositional"}


def _button(name: str) -> QToolButton:
    b = QToolButton(objectName="modeButton")
    b.setProperty("mode", name)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setIcon(icons.icon(name, "muted", active="text"))  # a clock for the regime, a droplet for the fluid
    b.setIconSize(QSize(16, 16))
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setAutoRaise(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMenu(QMenu(b))
    return b


class ModelMode(Retranslatable, QWidget):
    """[Transiente ▾] [BlackOil ▾] for the window's active model."""

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.window_ = window
        self.action: QAction | None = None  # in a toolbar: shown and hidden through its action
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 2, 0)
        lay.setSpacing(4)
        self.regime_btn = _button("regime")
        self.fluid_btn = _button("fluid")
        for b, kind in ((self.regime_btn, "regime"), (self.fluid_btn, "fluid")):
            menu = b.menu()
            if menu is not None:
                menu.aboutToShow.connect(lambda kind=kind: self._fill(kind))
            lay.addWidget(b)
        docs = window.docs
        docs.changed.connect(self.refresh)
        docs.activeChanged.connect(self.refresh)
        self.retranslate()

    def _value(self) -> Any:
        docs = self.window_.docs
        if not docs.has_document or not docs.doc.visual_ok:
            return None
        value = docs.model  # an English document is read with Portuguese keys; writes are mapped back
        return value if isinstance(value, dict) else None

    def current(self, kind: str) -> str | None:
        value = self._value()
        return rm.regime(value) if kind == "regime" else rm.fluid(value)

    def refresh(self) -> None:
        docs = self.window_.docs
        if self.action is not None:
            self.action.setVisible(bool(docs.has_document))
        for kind, b in (("regime", self.regime_btn), ("fluid", self.fluid_btn)):
            name = tr("mode." + kind)
            value = self.current(kind)
            b.setText(tr(LABELS[value]) if value else "—")
            b.setEnabled(value is not None)
            why = (tr("mode.injector") if value is None and kind == "fluid" and self._value() is not None
                   else tr("mode.unavailable") if value is None else tr("mode.change"))
            b.setToolTip(f"{name}: {b.text()}\n{why}")
            b.setAccessibleName(f"{name}: {b.text()}")

    def _fill(self, kind: str) -> None:
        b = self.regime_btn if kind == "regime" else self.fluid_btn
        menu = b.menu()
        if menu is None:
            return
        menu.clear()
        title = menu.addAction(tr("mode." + kind))
        title.setEnabled(False)
        group = QActionGroup(menu)
        now = self.current(kind)
        for value in (rm.REGIMES if kind == "regime" else rm.FLUIDS):
            act = menu.addAction(tr(LABELS[value]))
            act.setCheckable(True)
            act.setChecked(value == now)
            act.setData(value)
            act.triggered.connect(lambda _c=False, kind=kind, value=value: self.choose(kind, value))
            group.addAction(act)
        menu.addSeparator()
        edit = menu.addAction(tr("mode.edit." + kind))

        def go(_checked: bool = False, kind: str = kind) -> None:
            self.edit(kind)

        edit.triggered.connect(go)
        edit.setEnabled(self.window_.current_tab() is not None and self._value() is not None)

    def edit(self, kind: str) -> bool:
        """Regime: the time settings (``/tempo``) in Tabela; fluid: the Fluidos view of the tab."""
        tab = self.window_.current_tab()
        value = self._value()
        if tab is None or value is None:
            return False
        self.window_.show_page("models")
        if kind == "fluid":
            tab.show_view("fluids")
            return True
        # Portuguese pointers: the controller maps them to an English document's own keys
        tab.open_table(f"/{rm.TIME}" if isinstance(value.get(rm.TIME), dict) else f"/{rm.CONFIG}/{rm.TRANSIENT}")
        return True

    def choose(self, kind: str, value: str) -> bool:
        """Write the choice into the active model (one undo step). False when nothing was written."""
        doc = self._value()
        tab = self.window_.current_tab()
        if doc is None or tab is None:
            return False
        changes = rm.regime_changes(doc, value) if kind == "regime" else rm.fluid_changes(doc, value)
        if not changes:
            return False
        if not tab.docs.set_values(changes):
            return False
        if any(p == "/" + rm.TIME for p, _v in changes):
            self.window_.svc.notice.emit(tr("mode.timeAdded", final=rm.DEFAULT_TIME["tempoFinal"]))
        return True

    def retranslate(self) -> None:
        self.refresh()
