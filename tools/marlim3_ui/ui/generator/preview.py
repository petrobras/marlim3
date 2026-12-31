"""The generator's preview: how many cases, a page of their names and values, and paging."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton

from ...app.viewmodels.generator import page_count
from ...core.i18n import tr
from .. import icons
from ..components.icon_label import IconLabel
from ..live import Retranslatable
from ..widgets import Panel, context_menu, plain_tip


class PreviewPanel(Retranslatable, Panel):
    pageRequested = Signal(int)  # +1 / -1

    def __init__(self, vm):
        super().__init__(tr("gen.preview"))
        self.vm = vm
        self.total_label = IconLabel(wrap=True)
        self.body_layout.addWidget(self.total_label)
        self.list = QListWidget()  # its own scroll
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        context_menu(self.list, self.build_menu)
        self.body_layout.addWidget(self.list, 1)
        nav = QHBoxLayout()
        self.page_label = QLabel(objectName="muted")
        self.prev_btn = QPushButton(icons.icon("collapse-left"), "", clicked=lambda: self.pageRequested.emit(-1))
        self.next_btn = QPushButton(icons.icon("collapse-right"), "", clicked=lambda: self.pageRequested.emit(1))
        self.next_btn.setLayoutDirection(Qt.RightToLeft)  # the arrow after the word
        nav.addWidget(self.page_label, 1)
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.next_btn)
        self.body_layout.addLayout(nav)
        self.retranslate()

    def show_error(self, message: str, kind: str = "error") -> None:
        self.list.clear()
        if kind == "error":
            self.total_label.set_message("error", message)
        else:
            self.total_label.setText(message)
        self.show_pages(0)

    def show_plan(self, plan, cases) -> None:
        self.list.clear()
        self.total_label.setText(tr("gen.total", total=f"{plan.total:,}".replace(",", "\u202f")))
        for case in cases:
            text, summary = self.vm.case_text(plan, case)
            item = QListWidgetItem(text)
            item.setToolTip(plain_tip(summary))
            self.list.addItem(item)
        self.show_pages(plan.total)

    def show_pages(self, total: int) -> None:
        pages, index = page_count(total), self.vm.page_index
        self.page_label.setText(tr("table.page", page=index + 1, pages=pages) if pages > 1 else "")
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index < pages - 1)

    def build_menu(self, pos) -> QMenu | None:
        item = self.list.itemAt(pos)
        if item is None:
            return None
        clip = QGuiApplication.clipboard()
        menu = QMenu(self)
        menu.addAction(tr("gen.menu.copyName"), lambda: clip.setText(item.text().split("\n", 1)[0].split(". ", 1)[-1]))
        menu.addAction(tr("gen.menu.copyAll"), lambda: clip.setText(
            "\n".join(self.list.item(i).text() for i in range(self.list.count()))))
        return menu

    def retranslate(self) -> None:
        self.set_title(tr("gen.preview"))
        self.prev_btn.setText(tr("table.prev"))
        self.next_btn.setText(tr("table.next"))
