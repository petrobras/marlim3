"""Parametrização: a page of its own beside Simulação and Resultados, in three tabs: **Gerador de casos**
(cases from a base model and a grid of values, ``generator/page.py``), **AP** (the parametric analysis input
file, ``generator/ap_page.py``) and **VFP** (the same file as VFP tables, ``generator/vfp_page.py``)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from ..core.i18n import tr
from .generator import GeneratorPage
from .generator.ap_page import APPage
from .generator.vfp_page import VFPPage
from .live import Retranslatable

TABS = ("cases", "ap", "vfp")


class GeneratorWindow(Retranslatable, QWidget):
    tabChanged = Signal()
    editorChanged = Signal()  # another tab, or the AP or VFP file it edits

    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.cases = GeneratorPage(docs, window)
        self.ap = APPage(docs, window)
        self.vfp = VFPPage(docs, window)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        for page in (self.cases, self.ap, self.vfp):
            self.tabs.addTab(page, "")
        self.tabs.currentChanged.connect(lambda _i: self.tabChanged.emit())
        for changed in (self.tabs.currentChanged, self.ap.edited, self.vfp.edited):
            changed.connect(lambda *_: self.editorChanged.emit())
        lay.addWidget(self.tabs, 1)
        self.retranslate()

    def show_tab(self, name: str) -> None:
        self.tabs.setCurrentIndex(TABS.index(name))

    def current_tab(self) -> str:
        return TABS[self.tabs.currentIndex()]

    def tab_title(self, name: str) -> str:
        return self.tabs.tabText(TABS.index(name))

    def maybe_close(self) -> bool:
        """True when the files being edited may go: saved, discarded, or without changes."""
        return self.ap.maybe_close() and self.vfp.maybe_close()

    def retranslate(self) -> None:
        for i, (text, tip) in enumerate((("gen.tab.cases", ""), ("ap.tab", "ap.tabTip"), ("vfp.tab", "vfp.tabTip"))):
            self.tabs.setTabText(i, tr(text))
            self.tabs.setTabToolTip(i, tr(tip) if tip else "")
