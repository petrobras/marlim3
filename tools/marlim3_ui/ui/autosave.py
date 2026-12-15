"""Autosave: a draft of every tab with unsaved edits, once a minute; at the next start after a crash the
drafts are offered back (``core.drafts``)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox

from ..core.drafts import Drafts
from ..core.i18n import tr
from ..core.jobs.common import path_key

INTERVAL_MS = 60_000


class Autosave(QObject):
    def __init__(self, workspace, drafts: Drafts, parent: QObject | None = None):
        super().__init__(parent)
        self.workspace = workspace
        self.drafts = drafts
        self.written: dict[str, tuple[Path, str]] = {}  # drafts of this session: path key -> (path, text)
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL_MS)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def tick(self) -> None:
        dirty: dict[str, tuple[Path, str]] = {}
        for window in list(self.workspace.windows):
            for tab in window.documents.all_tabs():
                doc = tab.docs.doc
                if doc is not None and doc.path is not None and doc.dirty:
                    dirty[path_key(doc.path)] = (doc.path, doc.text)
        for key, (path, text) in dirty.items():
            if self.written.get(key, (None, None))[1] != text:
                try:
                    self.drafts.write(path, text)
                except OSError:
                    continue
                self.written[key] = (path, text)
        for key in [k for k in self.written if k not in dirty]:  # saved, discarded or closed since
            self.drafts.remove(self.written.pop(key)[0])

    def stop(self) -> None:
        """A normal end: every tab was saved or discarded, so no draft of this session is kept."""
        self.timer.stop()
        for path, _text in self.written.values():
            self.drafts.remove(path)
        self.written.clear()


def recover(window, drafts: Drafts) -> int:
    """Offer the drafts a crash left; the ones taken open as unsaved edits. Returns how many."""
    found = [d for d in drafts.entries() if d.path.exists()]
    for d in drafts.entries():
        if not d.path.exists():
            drafts.remove(d.path)  # its model is gone: nothing to put it in
    found = [d for d in found if d.path.read_bytes().decode("utf-8", "replace") != d.text]
    if not found:
        for d in drafts.entries():
            drafts.remove(d.path)
        return 0
    listing = "\n".join(f"• {d.path}" for d in found)
    answer = QMessageBox.question(window, tr("autosave.title"), tr("autosave.text", list=listing))
    taken = 0
    for d in found:
        if answer == QMessageBox.StandardButton.Yes:
            tab = window.open_path(d.path)
            if tab is not None and tab.docs.set_document_text(d.text):
                taken += 1
        drafts.remove(d.path)
    return taken
