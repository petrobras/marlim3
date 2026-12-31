"""Edição › Texto: JSON editor with highlighting, validation, schema hover, go-to-object.

Typing is consolidated into the document about 350 ms after the last key and
immediately before any explicit operation (``flush``). External changes
never replace pending typing silently: the user chooses.
"""

from __future__ import annotations

import bisect
import json

from PySide6.QtCore import QRegularExpression, QTimer
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextFormat
from PySide6.QtWidgets import (
    QHBoxLayout, QMenu, QPlainTextEdit, QPushButton, QTextEdit, QToolTip, QVBoxLayout, QWidget,
)

from ..live import Retranslatable, Themed, say
from ...core import jsonpointer as jp
from ...core.i18n import tr
from ...core import text_tools
from ...core.jsondoc import Node, parse
from ..theme import mono_font, tokens
from ..components.icon_label import IconLabel
from ..widgets import context_menu, help_tooltip
from .code_editor import CodeEditor, FindBar

CONSOLIDATE_MS = 350


def editor_text(edit) -> str:
    """The editor's text as typed: non-breaking spaces and line separators kept (``toPlainText`` turns
    them into spaces and line ends, which would change a string's value)."""
    return edit.document().toRawText().replace("\u2029", "\n")


class JsonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self.apply_theme()

    def apply_theme(self) -> None:
        t = tokens()

        def fmt(color: str, bold: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.DemiBold)
            return f

        self._rules = [
            (QRegularExpression(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), fmt(t.accent)),          # keys
            (QRegularExpression(r':\s*\K"(?:[^"\\]|\\.)*"'), fmt(t.success)),           # string values
            (QRegularExpression(r'(?<=[\[,\s])"(?:[^"\\]|\\.)*"(?=\s*[,\]])'), fmt(t.success)),
            (QRegularExpression(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), fmt(t.warning)),
            (QRegularExpression(r"\b(?:true|false|null)\b"), fmt(t.service, True)),
        ]
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        for rx, f in self._rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)


class _Editor(CodeEditor):
    def __init__(self, view: TextView):
        super().__init__()
        self.view = view
        self.setMouseTracking(True)

    def event(self, e):
        if e.type() == e.Type.ToolTip:
            self.view.hover(self.viewport().mapFrom(self, e.pos()), e.globalPos())  # without the line numbers
            return True
        return super().event(e)


def node_at(root: Node | None, offset: int) -> Node | None:
    """Innermost node (or member key) spanning ``offset``."""
    if root is None or not root.start <= offset <= root.end:
        return None
    node = root
    while True:
        nxt = None
        for m in node.members or []:
            if m.key_start <= offset < m.key_end:
                return m.value
            if m.value.start <= offset <= m.value.end:
                nxt = m.value
                break
        if nxt is None:
            for item in node.items or []:
                if item.start <= offset <= item.end:
                    nxt = item
                    break
        if nxt is None:
            return node
        node = nxt


class TextView(Retranslatable, Themed, QWidget):
    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self._pending = False
        self._loading = False
        self._base_revision = -1
        self._conflict = False
        self._shown: str | None = None  # the editor's text the document last matched
        self._map_of: tuple[int, int] | None = None
        self._map_value: tuple[str, list[int]] = ("", [0])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.bar = QWidget()
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(8, 4, 8, 0)
        self.status = IconLabel(objectName="muted", wrap=True)
        bar.addWidget(self.status, 1)
        self.take_btn = say(QPushButton(), setText="text.conflict.take")
        self.keep_btn = say(QPushButton(), setText="text.conflict.keep")
        self.take_btn.clicked.connect(self._take_external)
        self.keep_btn.clicked.connect(self._keep_mine)
        for b in (self.take_btn, self.keep_btn):
            b.hide()
            bar.addWidget(b)
        lay.addWidget(self.bar)

        self.edit = _Editor(self)
        self.edit.setFont(mono_font())
        self.edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.edit.setTabChangesFocus(False)
        say(self.edit, setAccessibleName="edit.tab.text")
        self.highlighter = JsonHighlighter(self.edit.document())
        self.find_bar = FindBar(self.edit, self)  # Ctrl+F, Ctrl+H, Ctrl+G
        lay.addWidget(self.find_bar)
        lay.addWidget(self.edit, 1)
        self.reveal_in_tree = None  # callable(pointer), set by the document tab
        context_menu(self.edit, self.build_context_menu)

        self._timer = QTimer(self, singleShot=True, interval=CONSOLIDATE_MS)
        self._timer.timeout.connect(self.flush)
        self.edit.textChanged.connect(self._typed)
        controller.register_flusher(self.flush)
        controller.changed.connect(self._doc_changed)
        controller.pathChanged.connect(self._load)
        self._load()

    # ---- context menu

    def pointer_at(self, pos) -> str | None:
        """Pointer of the innermost JSON node under the viewport position ``pos``."""
        doc = self.controller.doc
        if doc is None or not doc.parsed.ok or self.has_pending:
            return None
        where = self._map(doc)[1]
        node = node_at(doc.parsed.root, where[min(self._offset_at(pos), len(where) - 1)])  # the file's offset
        return node.pointer if node is not None else None

    def _offset_at(self, pos) -> int:
        return self.edit.positions().offset(self.edit.cursorForPosition(pos).position())

    def build_context_menu(self, pos) -> QMenu:
        menu = self.edit.createStandardContextMenu(pos)
        menu.addSeparator()
        doc = self.controller.doc
        menu.addAction(tr("text.format"), self.format_json).setEnabled(bool(doc and doc.visual_ok))
        pointer = self.pointer_at(pos)
        if self.reveal_in_tree is not None:
            menu.addAction(tr("text.reveal"), lambda: self.reveal_in_tree(pointer)).setEnabled(pointer is not None)
        return menu

    def format_json(self) -> bool:
        """Re-indent the whole document (2 spaces). An explicit, undoable edit."""
        self.flush()
        doc = self.controller.doc
        if doc is None or not doc.visual_ok:
            return False
        text = json.dumps(doc.value, indent=2, ensure_ascii=False) + "\n"
        return self.controller.set_document_text(text)

    def retranslate(self) -> None:
        """The buttons follow by themselves; what the line below the text says is said again."""
        if self._conflict:
            self.status.set_message("warning", tr("text.conflict"))
        elif not self._pending:
            self._mark_issues()

    def apply_theme(self) -> None:
        self.highlighter.apply_theme()
        self._mark_issues()

    # ---- document -> editor

    def _load(self) -> None:
        doc = self.controller.doc
        self._loading = True
        try:
            self.edit.setPlainText(doc.text if doc else "")
        finally:
            self._loading = False
        self._shown = editor_text(self.edit)
        self._pending = False
        self._conflict = False
        self._base_revision = doc.revision if doc else -1
        self._show_conflict(False)
        self._mark_issues()

    def _doc_changed(self) -> None:
        doc = self.controller.doc
        if doc is None or self._map(doc)[0] == editor_text(self.edit):
            self._base_revision = doc.revision if doc else -1
            self._shown = editor_text(self.edit)
            self._mark_issues()
            return
        if self._pending:
            self._conflict = True  # never replace pending typing silently
            self._show_conflict(True)
            return
        cursor = self.edit.textCursor()
        pos, scroll = cursor.position(), self.edit.verticalScrollBar().value()
        self._loading = True
        try:
            self.edit.setPlainText(doc.text)
        finally:
            self._loading = False
        self._shown = editor_text(self.edit)
        cursor = self.edit.textCursor()
        cursor.setPosition(min(pos, self.edit.document().characterCount() - 1))
        self.edit.setTextCursor(cursor)
        self.edit.verticalScrollBar().setValue(scroll)
        self._base_revision = doc.revision
        self._mark_issues()

    def _show_conflict(self, on: bool) -> None:
        self.take_btn.setVisible(on)
        self.keep_btn.setVisible(on)
        if on:
            self.status.set_message("warning", tr("text.conflict"))
        else:
            self._mark_issues()

    def _take_external(self) -> None:
        self._timer.stop()
        self._load()

    def _keep_mine(self) -> None:
        """Apply my text on top of the current revision (explicit choice)."""
        self._conflict = False
        self._show_conflict(False)
        self._base_revision = self.controller.doc.revision
        self.flush()

    # ---- editor -> document

    def _typed(self) -> None:
        if self._loading:
            return
        self._pending = True
        self._timer.start()

    def flush(self) -> None:
        self._timer.stop()
        if not self._pending or self._conflict or self.controller.doc is None:
            return
        after = editor_text(self.edit)
        doc = self.controller.doc
        # only the range changed goes into the file: its line ends, byte-order mark and other lines stay
        text = text_tools.splice(doc.text, self._shown if self._shown is not None else after, after)
        self._pending = False
        if not self.controller.set_document_text(text, self._base_revision):
            self._pending = True
            self._conflict = True
            self._show_conflict(True)
            return
        self._base_revision = self.controller.doc.revision
        self._shown = after

    def _map(self, doc) -> tuple[str, list[int]]:
        """The document's text as the editor shows it, and where each of its positions is in the file."""
        if self._map_of != (id(doc), doc.revision):
            self._map_of, self._map_value = (id(doc), doc.revision), text_tools.shown_text(doc.text)
        return self._map_value

    def _same_text(self, doc) -> bool:
        """The editor shows exactly the document (offsets of ``doc.parsed`` are offsets in the editor)."""
        return doc.text == editor_text(self.edit)

    @property
    def has_pending(self) -> bool:
        return self._pending

    # ---- validation marks

    def _mark_issues(self) -> None:
        doc = self.controller.doc
        selections = []
        if doc is None:
            self.status.setText("")
            self.edit.set_layer("issues", [])
            return
        parsed = doc.parsed if self._same_text(doc) else parse(editor_text(self.edit))  # editor offsets
        issues = [i for i in parsed.issues if i.offset is not None]
        t = tokens()
        for issue in issues[:200]:
            sel = QTextEdit.ExtraSelection()
            sel.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            sel.format.setUnderlineColor(QColor(t.error))
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, False)
            sel.cursor = self.edit.cursor_over(
                issue.offset, min(len(self.edit.toPlainText()), issue.offset + max(1, issue.length or 1)))
            selections.append(sel)
        self.edit.set_layer("issues", selections)
        if self._conflict:
            return
        if not parsed.ok or not parsed.visual_ok:
            first = parsed.issues[0]
            text = self.edit.toPlainText()
            where = ""
            if first.offset is not None:
                line = text.count("\n", 0, first.offset) + 1
                col = first.offset - (text.rfind("\n", 0, first.offset) + 1) + 1
                where = f" ({line}:{col})"
            self.status.set_message("error", f"{first.message}{where} — {tr('text.visualSuspended')}")
        else:
            self.status.set_message("success", tr("text.valid"))

    # ---- hover help and navigation

    def hover(self, pos, global_pos) -> None:
        pointer = self.pointer_at(pos)
        if not pointer:  # none, or the whole model
            QToolTip.hideText()
            return
        QToolTip.showText(global_pos, help_tooltip(self.controller.help_for(pointer), pointer), self.edit)

    def reveal(self, pointer: str) -> None:
        """Move the cursor to the node at ``pointer`` (its key when it is an object member)."""
        self.flush()
        doc = self.controller.doc
        node = doc.node(pointer) if doc and doc.parsed.ok else None
        if node is None:
            return
        start = node.start
        parent = doc.node(jp.parent(pointer)) if pointer else None
        if parent is not None and parent.kind == "object":
            for m in parent.members or []:
                if m.value is node:
                    start = m.key_start
        _shown, where = self._map(doc)

        def at(offset: int) -> int:  # the file's offset in the editor (a \r\n is one character there)
            return bisect.bisect_left(where, offset)

        end = min(node.end, start + 400) if node.kind not in ("object", "array") else start + 1
        self.edit.setTextCursor(self.edit.cursor_over(at(start), at(end)))
        self.edit.centerCursor()
        self.edit.setFocus()

    def reveal_offset(self, offset: int) -> None:
        """Move the cursor to ``offset`` of the file (a \r\n is one character in the editor)."""
        doc = self.controller.doc
        if doc is not None and not self._pending:
            offset = bisect.bisect_left(self._map(doc)[1], offset)
        offset = max(0, min(offset, len(editor_text(self.edit))))
        self.edit.setTextCursor(self.edit.cursor_over(offset, offset))
        self.edit.centerCursor()
        self.edit.setFocus()
