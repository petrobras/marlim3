"""The open models above the other pages (Simulação, Resultados, Parametrização/VFP, Múltiplos resultados): the
same tabs as Modelos, so the active case can be changed from anywhere. A click makes that model the active
one (what Resultados follows, what Rodar runs) and the page stays; Modelos shows its own tabs, Ferramentas
none. They behave as Modelos' tabs: × (or a middle click) closes the model, asking about unsaved changes,
and the right-click menu is the same; only moving and tearing off stay in Modelos."""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QTabBar, QWidget

from ..document_tabs import DocumentTabBar

PAGES = ("simulation", "results", "generator", "library")  # where the strip is shown


class CaseStrip(DocumentTabBar):
    def __init__(self, window, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("caseStrip")
        self.window_ = window
        self.setMovable(False)  # the order is Modelos'
        self.setDrawBase(False)
        self.setIconSize(QSize(8, 8))
        self.closeRequested.connect(lambda i: window.close_tab(window.documents.entry(i)))
        self.menuRequested.connect(window._tab_menu)
        self._syncing = False
        docs = window.documents
        docs.tabsChanged.connect(self.sync)
        docs.currentChanged.connect(lambda _i: self.sync())
        self.currentChanged.connect(self._chosen)
        self.sync()

    def sync(self) -> None:
        """The same tabs, names, unsaved marks and current one as Modelos."""
        docs = self.window_.documents
        self._syncing = True
        while self.count() > docs.count():
            self.removeTab(self.count() - 1)
        while self.count() < docs.count():
            self.addTab("")
        for i in range(docs.count()):
            self.setTabText(i, docs.tabText(i))
            self.setTabIcon(i, docs.tabIcon(i))
            self.setTabToolTip(i, docs.tabToolTip(i))
        self.setCurrentIndex(docs.currentIndex())
        self._syncing = False
        self.update_visible()

    def _chosen(self, index: int) -> None:
        if not self._syncing and 0 <= index < self.window_.documents.count():
            self.window_.documents.setCurrentIndex(index)  # the active case; the page stays

    def mouseMoveEvent(self, e) -> None:  # noqa: N802 - Qt API
        QTabBar.mouseMoveEvent(self, e)  # no tearing off from here

    def update_visible(self) -> None:
        page = self.window_.current_page() if hasattr(self.window_, "pages") else ""
        self.setVisible(page in PAGES and self.count() > 0)
