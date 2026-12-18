"""Gerar: the run row of the generator (button, progress, cancel) and the generation in the background."""

from __future__ import annotations

import copy

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QToolButton, QWidget

from ...core import study as st
from ...core.i18n import tr
from .. import icons, tasks
from ..live import Retranslatable
from ..widgets import icon_button

TOOL = "study"


class RunRow(Retranslatable, QWidget):
    """[Gerar] [progress ……] [Cancelar]                      [⋯ Salvar / Abrir configuração]"""

    def __init__(self, page):
        super().__init__()
        self.page, self.svc = page, page.svc
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.generate_btn = QPushButton(icons.icon("run", "accent_text"), "", clicked=self.generate)
        self.generate_btn.setProperty("role", "primary")
        self.bar = QProgressBar(textVisible=False, maximumWidth=160)
        self.bar.hide()
        self.progress = QLabel(objectName="muted")
        self.cancel_btn = QPushButton(clicked=lambda: self.svc.cancel_tool(TOOL))
        self.cancel_btn.hide()
        self.config_menu = QMenu(self)
        self.save_action = self.config_menu.addAction("", page.save_config)
        self.open_action = self.config_menu.addAction("", page.open_config)
        self.more_btn = icon_button("more")
        self.more_btn.setMenu(self.config_menu)
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        lay.addWidget(self.generate_btn)
        lay.addWidget(self.bar)
        lay.addWidget(self.progress, 1)
        lay.addWidget(self.cancel_btn)
        lay.addWidget(self.more_btn)
        self.svc.toolStateChanged.connect(self.tool_state)
        self.retranslate()

    def tool_state(self) -> None:
        busy = self.svc.tool_busy(TOOL)
        self.generate_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.bar.setVisible(busy)
        self.more_btn.setEnabled(not busy)
        self.page.set_busy(busy)

    def _report(self, i: int, n: int, name: str) -> None:
        self.bar.setRange(0, max(1, n))
        self.bar.setValue(i)
        self.progress.setText(tr("gen.progress", i=i, n=n, name=name))

    def generate(self) -> None:
        """No generic confirmation before generating."""
        page = self.page
        page.docs.flush()
        doc = page.docs.doc
        if doc is None or doc.path is None or not doc.visual_ok:
            self.svc.error.emit(tr("gen.noBasePath"))
            return
        try:
            cfg = page.build_config()
            st.plan(cfg, doc.value, doc.path.name)
            cancel = self.svc.begin_tool(TOOL)
        except (st.StudyError, RuntimeError) as e:
            self.svc.error.emit(str(e))
            return
        base, text, path, schema = copy.deepcopy(doc.value), doc.text, doc.path, page.docs.schema

        def progress(i: int, n: int, name: str) -> None:
            tasks.call_soon(lambda: self._report(i, n, name))

        def done(res: st.GenerationResult) -> None:
            self.svc.end_tool(TOOL)
            if res.files:
                self.svc.add_to_batch([res.destination / f for f in res.files])
            msg = tr("gen.result." + res.state, count=len(res.files), path=res.destination, error=res.error or "")
            self.progress.setText(msg)
            (self.svc.error if res.state == "failed" else self.svc.notice).emit(msg)

        def failed(e: BaseException) -> None:
            self.svc.end_tool(TOOL)
            self.progress.setText(str(e))
            self.svc.error.emit(str(e))

        tasks.run(lambda: st.generate(cfg, base, text, path, schema, cancel, progress), done, failed)

    def retranslate(self) -> None:
        self.generate_btn.setText(tr("gen.generate"))
        self.cancel_btn.setText(tr("common.cancel"))
        self.save_action.setText(tr("gen.saveConfig"))
        self.open_action.setText(tr("gen.openConfig"))
        self.more_btn.setToolTip(tr("doc.more"))
        self.more_btn.setAccessibleName(tr("doc.more"))
