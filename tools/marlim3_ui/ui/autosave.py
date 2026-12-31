"""Autosave: a draft of every tab with unsaved edits, once a minute; at the next start after a crash the
drafts are offered back (``core.drafts``)."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox, QPushButton

from ..core.drafts import Draft, Drafts
from ..core.i18n import tr
from ..core.jobs.common import path_key

INTERVAL_MS = 60_000

logger = logging.getLogger("marlim3_ui.autosave")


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

    def keeps(self, path: Path, text: str) -> bool:
        """Whether this session has ``text`` drafted for the model at ``path``."""
        return self.written.get(path_key(path), (None, None))[1] == text

    def stop(self) -> None:
        """A normal end: every tab was saved or discarded, so no draft of this session is kept."""
        self.timer.stop()
        for path, _text in self.written.values():
            self.drafts.remove(path)
        self.written.clear()


def _same_as_file(draft: Draft) -> bool:
    """Whether the model already has the draft's text. ``OSError``: it can't be read now."""
    return draft.path.read_bytes().decode("utf-8", "replace") == draft.text


def _names(drafts: list[Draft], sep: str) -> str:
    return sep.join(dict.fromkeys(str(d.path) for d in drafts))


def recover(window, saver: Autosave) -> int:
    """Offer the drafts a crash left; the ones taken open as unsaved edits. Returns how many.

    A draft is erased only when the user discards it, when its model has its text, or once ``saver`` keeps that
    text again; it never keeps the interface from starting."""
    drafts = saver.drafts
    found, unreachable = [], []
    for d in drafts.left():
        try:
            if _same_as_file(d):
                drafts.discard(d)
            else:
                found.append(d)
        except OSError as e:  # a network drive not there yet, a file without permission, a model erased
            logger.warning("the model of a draft can't be read: %s", e)
            if drafts.expired(d):
                drafts.discard(d)
            else:
                unreachable.append(d)
    if unreachable:
        _tell_unreachable(window.banner, drafts, unreachable)
    if not found:
        return 0
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(window, tr("autosave.title"), tr("autosave.text", list="• " + _names(found, "\n• ")),
                                  buttons.Open | buttons.Discard | buttons.Cancel, buttons.Open)
    if answer == buttons.Discard:
        for d in found:
            drafts.discard(d)
    if answer != buttons.Open:
        return 0
    kept, opened = [], set()
    for d in found:  # oldest first: of two drafts of a model, undo goes back to the older one
        if _take(window, saver, d):
            opened.add(path_key(d.path))
        else:
            kept.append(d)
    if kept:
        window.banner.show_message("warning", tr("autosave.kept", list=_names(kept, "; ")))
    return len(opened)


def _tell_unreachable(banner, drafts: Drafts, unreachable: list[Draft]) -> None:
    """Their models may come back, or were erased: only the user knows. After a message about the crash itself,
    which is told once, this one waits for the next start."""
    if not banner.isHidden():
        return

    def discard() -> None:
        for d in unreachable:
            drafts.discard(d)
        banner.hide()

    button = QPushButton(tr("autosave.discard"))
    button.clicked.connect(discard)
    banner.show_message("info", tr("autosave.unreachable", list=_names(unreachable, "; ")), [button])


def _take(window, saver: Autosave, draft: Draft) -> bool:
    """Open the draft's model with its text as an unsaved edit, and hand the draft over to ``saver``."""
    tab = window.open_path(draft.path)
    if tab is None or not tab.docs.set_document_text(draft.text):
        return False
    saver.tick()
    if saver.keeps(draft.path, draft.text) or not tab.docs.doc.dirty:
        saver.drafts.discard(draft)
    return True
