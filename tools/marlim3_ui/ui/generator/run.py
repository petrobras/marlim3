"""Gerar: the run row of the generator (button, progress, cancel) and the generation in the background."""

from __future__ import annotations

import copy

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QMessageBox, QProgressBar, QPushButton, QToolButton, QWidget

from ...app.services import INPUT, TOOL, to_trash
from ...core import study as st
from ...core.i18n import tr
from ...core.presentation import file_size
from .. import icons, tasks
from ..live import Retranslatable
from ..widgets import alive, icon_button, plain

ASK_ABOVE = 500  # cases
STUDY = "study"  # the task-lock name of a generation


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
        self.progress = plain(QLabel(objectName="muted"))
        self.cancel_btn = QPushButton(clicked=lambda: self.svc.cancel_tool(STUDY))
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
        busy = self.svc.tool_busy(STUDY)
        self.generate_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.bar.setVisible(busy)
        self.more_btn.setEnabled(not busy)
        self.page.set_busy(busy)

    def _report(self, i: int, n: int, name: str) -> None:
        self.bar.setRange(0, max(1, n))
        self.bar.setValue(i)
        self.progress.setText(tr("gen.progress", i=i, n=n, name=name))

    def _many(self, total: int, size: int) -> bool:
        """Whether to write so many files (five keys with 20 values each are three million)."""
        text = tr("gen.many", count=f"{total:,}".replace(",", " "), size=file_size(total * size))
        return QMessageBox.question(self, tr("gen.generate"), text) == QMessageBox.StandardButton.Yes

    def _taken(self, e: st.StudyExists) -> str:
        """The folder already has these cases: ``replace``, ``new`` (another folder) or "" (cancel)."""
        text = str(e) + "\n\n" + tr("gen.taken.replace" if e.replaceable else "gen.taken.foreign")
        box = QMessageBox(QMessageBox.Icon.Question, tr("gen.generate"), text, parent=self)
        new = box.addButton(tr("gen.taken.newFolder"), QMessageBox.ButtonRole.AcceptRole)
        replace = box.addButton(tr("gen.taken.replaceButton"), QMessageBox.ButtonRole.DestructiveRole) \
            if e.replaceable else None
        box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(new)
        box.exec()
        clicked = box.clickedButton()
        return "new" if clicked is new else "replace" if replace is not None and clicked is replace else ""

    def generate(self, _checked: bool = False, *, replace: bool = False) -> None:
        """No confirmation before generating, except for very many cases or a folder that has them already."""
        page = self.page
        page.docs.flush()
        doc = page.docs.doc
        if doc is None or doc.path is None or not doc.visual_ok:
            self.svc.problem.emit(INPUT, tr("gen.noBasePath"))
            return
        try:
            cfg = page.build_config()
            total = st.plan(cfg, doc.value, doc.path.name).total
            if total > ASK_ABOVE and not replace and not self._many(total, len(doc.text.encode("utf-8"))):
                return
            cancel = self.svc.begin_tool(STUDY)
        except (st.StudyError, RuntimeError) as e:
            self.svc.problem.emit(TOOL, str(e))
            return
        base, text, path, schema = copy.deepcopy(doc.value), doc.text, doc.path, page.docs.schema

        def progress(i: int, n: int, name: str) -> None:
            tasks.call_soon(lambda: self._report(i, n, name) if alive(self) else None)

        def done(res: st.GenerationResult) -> None:
            self.svc.end_tool(STUDY)
            if res.files:
                self.svc.add_to_batch([res.destination / f for f in res.files])
            msg = tr("gen.result." + res.state, count=len(res.files), path=res.destination, error=res.error or "")
            if alive(self):  # its window may have closed meanwhile
                self.progress.setText(msg)
            if res.state == "failed":
                self.svc.problem.emit(TOOL, msg)
            else:
                self.svc.notice.emit(msg)

        def failed(e: BaseException) -> None:
            self.svc.end_tool(STUDY)
            if not alive(self):
                self.svc.problem.emit(TOOL, str(e))
                return
            if isinstance(e, st.StudyExists):
                self.progress.setText("")
                answer = self._taken(e)
                if answer == "new":
                    page.directory.setText(st.free_directory(path, cfg.directory))
                if answer:
                    self.generate(replace=answer == "replace")
                return
            self.progress.setText(str(e))
            self.svc.problem.emit(TOOL, str(e))

        tasks.run(lambda: st.generate(cfg, base, text, path, schema, cancel, progress, replace, to_trash), done, failed)

    def retranslate(self) -> None:
        self.generate_btn.setText(tr("gen.generate"))
        self.cancel_btn.setText(tr("common.cancel"))
        self.save_action.setText(tr("gen.saveConfig"))
        self.open_action.setText(tr("gen.openConfig"))
        self.more_btn.setToolTip(tr("doc.more"))
        self.more_btn.setAccessibleName(tr("doc.more"))
