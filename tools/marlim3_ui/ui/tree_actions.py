"""Tree context menu: schema additions, activate, copy/cut/paste, go to object."""

from __future__ import annotations

import html
import json
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QVBoxLayout, QWidget,
)

from ..core import jsonpointer as jp
from ..core import schema_defaults
from ..core.editing import EditRejected, copy_payload, plan_paste
from ..core.i18n import tr
from ..core.network import is_network
from .components.empty_state import EmptyState
from .components.search_field import SearchField
from .edit.equipment_dialog import open_equipment
from ..app.services import services


class PropertyChooser(QDialog):
    """Filterable list of schema properties (name/description) with explanatory tooltips."""

    def __init__(self, title: str, options: list[schema_defaults.PropertyOption], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 460)
        lay = QVBoxLayout(self)
        self.filter = SearchField(tr("tree.schema.filter"))
        lay.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        for o in options:
            text = f"{o.key}  ·  {o.type or '?'}" + (f"  [{o.unit}]" if o.unit else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, o.key)
            item.setData(Qt.ItemDataRole.UserRole + 1, f"{o.key} {o.description}".lower())
            about = html.escape(o.description or tr('help.noDescription'))
            item.setToolTip(f"<qt><b>{html.escape(o.key)}</b><br>{about}</qt>")
            self.list.addItem(item)
        lay.addWidget(self.list, 1)
        self.empty = EmptyState("info", tr("tree.schema.none"), compact=True)
        self.empty.setVisible(not options)
        lay.addWidget(self.empty)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setEnabled(bool(options))
        self.filter.textChanged.connect(self._apply)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        if options:
            self.list.setCurrentRow(0)

    def _apply(self, text: str) -> None:
        t = text.strip().lower()
        first = None
        for i in range(self.list.count()):
            item = self.list.item(i)
            hidden = bool(t) and t not in item.data(Qt.ItemDataRole.UserRole + 1)
            item.setHidden(hidden)
            if not hidden and first is None:
                first = item
        if first:
            self.list.setCurrentItem(first)
        self.ok_btn.setEnabled(first is not None)

    def selected_key(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item and not item.isHidden() else None


def _schema_value(controller, pointer: str):
    sub = controller.schema.subschema(pointer) if controller.schema else None
    try:
        return schema_defaults.initial_value(sub)
    except schema_defaults.NoInitialValue:
        raise EditRejected(tr("tree.schema.noInit", pointer=jp.display(pointer))) from None


def add_from_schema(widget: QWidget, controller, parent: str, root_objects: bool) -> None:
    node = controller.doc.node(parent)
    if node is None or node.kind != "object":
        return
    sub = controller.schema.subschema(parent) if controller.schema else None
    present = {m.key for m in node.members or []}
    options = schema_defaults.missing_properties(sub, present, root_objects_only=root_objects)
    title = tr("tree.addRoot") if root_objects else tr("tree.addKey")
    dlg = PropertyChooser(title, options, widget)
    if not dlg.exec():
        return
    key = dlg.selected_key()
    if not key:
        return
    pointer = jp.child(parent, key)
    try:
        value = _schema_value(controller, pointer)
    except EditRejected as e:
        controller.error.emit(str(e))
        return
    if controller.insert(parent, key, value):
        controller.select(pointer)


def copy_item(controller, pointer: str) -> None:
    controller.flush()
    try:
        text, key = copy_payload(controller.doc, pointer)
    except EditRejected as e:
        controller.error.emit(str(e))
        return
    QGuiApplication.clipboard().setText(text)
    services().clipboard.remember(text, key)
    controller.notice.emit(tr("tree.copied", pointer=jp.display(pointer)))


def cut_item(controller, pointer: str) -> None:
    copy_item(controller, pointer)
    controller.remove(pointer)


def paste_item(widget: QWidget, controller, target: str) -> None:
    controller.flush()
    text = QGuiApplication.clipboard().text()
    if not text.strip():
        controller.error.emit(tr("tree.paste.empty"))
        return
    try:
        value = json.loads(text)
    except ValueError as e:
        controller.error.emit(tr("tree.paste.invalid", error=e))
        return
    key = services().clipboard.key_for(text)
    try:
        action, where, k = plan_paste(controller.doc, target, key)
    except EditRejected as e:
        controller.error.emit(str(e))
        return

    def confirm(message: str) -> bool:
        return QMessageBox.question(widget, tr("tree.paste"), message) == QMessageBox.StandardButton.Yes

    if action == "replace-same":
        if confirm(tr("tree.paste.replace", pointer=jp.display(where))):
            controller.replace(where, value)
    elif action == "append":
        if controller.insert(where, None, value):
            node = controller.doc.node(where)
            controller.select(jp.child(where, len(node.items) - 1) if node else where)
    elif action in ("insert", "ask-key"):
        if action == "ask-key":
            k, ok = QInputDialog.getText(widget, tr("tree.paste"), tr("tree.paste.keyName"))
            k = k.strip()
            if not ok or not k:
                return
        if controller.doc.node(jp.child(where, k)) is not None and \
                not confirm(tr("tree.paste.exists", key=k, pointer=jp.display(where))):
            return
        if controller.insert(where, k, value):
            controller.select(jp.child(where, k))
    elif action == "replace":
        if confirm(tr("tree.paste.replaceOther", pointer=jp.display(where))):
            controller.replace(where, value)


def build_menu(widget: QWidget, controller, pointer: str, overview: bool,
               goto_text: Callable[[str], None] | None = None) -> QMenu:
    menu = QMenu(widget)
    doc = controller.doc
    node = doc.node(pointer) if doc and doc.visual_ok else None

    def add(text: str, slot, enabled: bool = True, tip: str = "") -> QAction:
        a = QAction(text, menu)
        a.setEnabled(enabled)
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    if node is None:
        add(tr("table.invalidDoc"), lambda: None, False)
        return menu
    menu.setToolTipsVisible(True)
    if not is_network(controller.value):
        add(tr("equip.title"), lambda: open_equipment(controller, widget), controller.schema is not None)
    if pointer == "":
        add(tr("tree.addRoot"), lambda: add_from_schema(widget, controller, "", True),
            controller.schema is not None)
    if node.kind == "object":
        add(tr("tree.addKey"), lambda: add_from_schema(widget, controller, pointer, False),
            controller.schema is not None)
    if controller.editor and controller.editor.can_toggle(pointer):
        active = node.child("ativo").value
        add(tr("tree.deactivate") if active else tr("tree.activate"), lambda: controller.toggle_active(pointer))
    menu.addSeparator()
    copy_label = tr("tree.copyBetween") if overview else tr("tree.copy")
    paste_label = tr("tree.pasteBetween") if overview else tr("tree.paste")
    add(copy_label, lambda: copy_item(controller, pointer), pointer != "", tr("tree.copyBetween.tip"))
    add(tr("tree.cut"), lambda: cut_item(controller, pointer), pointer != "")
    add(paste_label, lambda: paste_item(widget, controller, pointer), True, tr("tree.pasteBetween.tip"))
    if goto_text is not None:
        menu.addSeparator()
        add(tr("tree.goto"), lambda: goto_text(pointer))
    return menu
