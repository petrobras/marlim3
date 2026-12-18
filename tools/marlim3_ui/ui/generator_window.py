"""Parametrização/VFP: a page of its own beside Simulação and Resultados, in two tabs:
**Casos** (cases from a base model and a grid of values, ``generator/page.py``) and **AP / VFP**
(the parametric analysis input file, ``generator/ap_page.py``)."""

from __future__ import annotations

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from ..core.i18n import tr
from .generator import GeneratorPage
from .generator.ap_page import APPage
from .live import Retranslatable


class GeneratorWindow(Retranslatable, QWidget):
    def __init__(self, docs, window, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 12)
        self.cases = GeneratorPage(docs, window)
        self.ap = APPage(docs, window)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.cases, "")
        self.tabs.addTab(self.ap, "")
        lay.addWidget(self.tabs, 1)
        self.retranslate()

    def show_tab(self, name: str) -> None:
        self.tabs.setCurrentWidget(self.ap if name == "ap" else self.cases)

    def retranslate(self) -> None:
        self.tabs.setTabText(0, tr("gen.tab.cases"))
        self.tabs.setTabText(1, tr("ap.tab"))
        self.tabs.setTabToolTip(1, tr("ap.tabTip"))
