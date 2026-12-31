"""A plain-text code editor: line numbers and fold markers in a gutter, the current line, matching brackets,
find/replace (Ctrl+F / Ctrl+H) and go to line (Ctrl+G).

Extra selections come in named layers (issues, current line, brackets, find) so each feature sets its own.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTextEdit, QWidget,
)

from ...core import text_tools as tt
from ...core.i18n import tr
from .. import icons
from ..live import Retranslatable, Themed
from ..theme import tokens
from ..widgets import icon_button

ANALYSE_MS = 200  # brackets and folds are recomputed this long after the last edit
LAYERS = ("line", "find", "brackets", "issues")  # later layers paint over earlier ones


class Gutter(QWidget):
    """Line numbers, and a fold marker on lines that open an object or array closed further down."""

    def __init__(self, editor: CodeEditor):
        super().__init__(editor)
        self.editor = editor
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, e) -> None:  # noqa: N802 - Qt API
        ed, t = self.editor, tokens()
        p = QPainter(self)
        p.fillRect(e.rect(), QColor(t.surface))
        current = ed.textCursor().blockNumber()
        fm = ed.fontMetrics()
        marker = fm.height()
        block = ed.firstVisibleBlock()
        top = int(ed.blockBoundingGeometry(block).translated(ed.contentOffset()).top())
        while block.isValid() and top <= e.rect().bottom():
            height = int(ed.blockBoundingRect(block).height())
            if block.isVisible() and top + height >= e.rect().top():
                n = block.blockNumber()
                p.setPen(QColor(t.text if n == current else t.muted))
                p.drawText(QRect(0, top, self.width() - marker - 6, fm.height()), Qt.AlignmentFlag.AlignRight, str(n + 1))
                if n in ed.folds:
                    name = "collapsed" if n in ed.folded else "expand"
                    icons.icon(name, "muted").paint(p, QRect(self.width() - marker - 2, top, marker, marker))
            block = block.next()
            top += height

    def mousePressEvent(self, e) -> None:  # noqa: N802 - Qt API
        block = self.editor.cursorForPosition(e.position().toPoint()).block()
        if block.blockNumber() in self.editor.folds:
            self.editor.toggle_fold(block.blockNumber())


class CodeEditor(QPlainTextEdit):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.gutter = Gutter(self)
        self.layers: dict[str, list] = {k: [] for k in LAYERS}
        self.pairs: dict[int, int] = {}
        self.folds: dict[int, int] = {}  # first line -> last line
        self.folded: set[int] = set()
        self._analyse = QTimer(self, singleShot=True, interval=ANALYSE_MS)
        self._analyse.timeout.connect(self.analyse)
        self.blockCountChanged.connect(self._margins)
        self.updateRequest.connect(self._scroll_gutter)
        self.cursorPositionChanged.connect(self._cursor_moved)
        self.textChanged.connect(self._analyse.start)
        self._positions: tuple[int, tt.Positions] | None = None  # of a revision of the text
        self._margins()

    # ---- gutter

    def gutter_width(self) -> int:
        digits = len(str(max(1, self.blockCount())))
        fm = self.fontMetrics()
        return 10 + fm.horizontalAdvance("9") * max(3, digits) + fm.height() + 4

    def _margins(self, *_a) -> None:
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _scroll_gutter(self, rect, dy: int) -> None:
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    # ---- offsets of ``toPlainText()``, which Qt counts otherwise (``text_tools.Positions``)

    def positions(self) -> tt.Positions:
        revision = self.document().revision()
        if self._positions is None or self._positions[0] != revision:
            self._positions = (revision, tt.Positions(self.toPlainText()))
        return self._positions[1]

    def cursor_offset(self) -> int:
        return self.positions().offset(self.textCursor().position())

    def cursor_over(self, start: int, end: int) -> QTextCursor:
        """A cursor that selects the text from ``start`` to ``end``."""
        at = self.positions()
        c = self.textCursor()
        c.setPosition(at.shown(start))
        c.setPosition(at.shown(end), QTextCursor.MoveMode.KeepAnchor)
        return c

    # ---- layers of extra selections

    def set_layer(self, name: str, selections: list) -> None:
        self.layers[name] = selections
        self.setExtraSelections([s for k in LAYERS for s in self.layers[k]])

    def _selection(self, start: int, end: int, background: str, full_width: bool = False):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(background))
        if full_width:
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.cursor_over(start, end)
        return sel

    def _cursor_moved(self) -> None:
        t = tokens()
        pos = self.cursor_offset()
        self.set_layer("line", [] if self.isReadOnly() else [self._selection(pos, pos, t.raised, full_width=True)])
        found = tt.bracket_at(self.pairs, self.toPlainText(), pos) if self.pairs else None
        sels = []
        if found is not None:
            a, b = found
            if b >= 0:
                sels = [self._selection(x, x + 1, t.selection) for x in (a, b)]
            else:  # no match: the bracket in the error colour, faint
                unmatched = QColor(t.error)
                unmatched.setAlpha(70)
                sels = [self._selection(a, a + 1, unmatched.name(QColor.NameFormat.HexArgb))]
        self.set_layer("brackets", sels)
        self.gutter.update()

    # ---- brackets and folding

    def analyse(self) -> None:
        text = self.toPlainText()
        self.pairs = tt.bracket_pairs(text)
        self.folds = tt.fold_ranges(text, self.pairs)
        for line in list(self.folded):
            if line not in self.folds:
                self.toggle_fold(line)
        self._cursor_moved()

    def toggle_fold(self, line: int) -> None:
        last = self.folds.get(line)
        if last is None and line not in self.folded:
            return
        fold = line not in self.folded
        if fold:
            self.folded.add(line)
        else:
            self.folded.discard(line)
            last = self.folds.get(line, line)
        doc = self.document()
        block = doc.findBlockByNumber(line + 1)
        while block.isValid() and block.blockNumber() <= (last or line):
            # unfolding shows a line unless an inner fold still hides it
            hidden = fold or any(f < block.blockNumber() <= self.folds.get(f, -1) for f in self.folded)
            block.setVisible(not hidden)
            block = block.next()
        if fold and self.textCursor().blockNumber() in range(line + 1, (last or line) + 1):
            c = self.textCursor()
            c.setPosition(doc.findBlockByNumber(line).position())
            self.setTextCursor(c)
        doc.markContentsDirty(0, doc.characterCount())
        self.viewport().update()
        self.gutter.update()
        self._margins()

    def unfold_all(self) -> None:
        for line in sorted(self.folded):
            self.toggle_fold(line)

    def go_to_line(self, line: int) -> None:
        block = self.document().findBlockByNumber(max(0, line - 1))
        if block.isValid():
            for f in sorted(self.folded):
                if f < block.blockNumber() <= self.folds.get(f, -1):
                    self.toggle_fold(f)
            c = self.textCursor()
            c.setPosition(block.position())
            self.setTextCursor(c)
            self.centerCursor()


class FindBar(Retranslatable, Themed, QWidget):
    """Find (Ctrl+F) and replace (Ctrl+H) in ``editor``: every match highlighted, Enter for the next one."""

    closed = Signal()

    def __init__(self, editor: CodeEditor, host: QWidget):
        super().__init__()
        self.setObjectName("findBar")
        self.editor = editor
        self.matches: list[int] = []
        self.index = -1
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.textChanged.connect(self.search)
        self.query.returnPressed.connect(lambda: self.step(1))
        self.case = QCheckBox("Aa", toggled=lambda _on: self.search())
        self.count = QLabel(objectName="muted")
        self.prev_btn = icon_button("previous")
        self.next_btn = icon_button("next")
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.replacement = QLineEdit()
        self.replacement.returnPressed.connect(self.replace)
        self.replace_btn = QPushButton(clicked=self.replace)
        self.replace_all_btn = QPushButton(clicked=self.replace_all)
        self.close_btn = icon_button("close")
        self.close_btn.clicked.connect(self.close_bar)
        for w, stretch in ((self.query, 2), (self.case, 0), (self.count, 0), (self.prev_btn, 0),
                           (self.next_btn, 0), (self.replacement, 2), (self.replace_btn, 0),
                           (self.replace_all_btn, 0), (self.close_btn, 0)):
            lay.addWidget(w, stretch)
        self.replace_widgets = (self.replacement, self.replace_btn, self.replace_all_btn)
        self.hide()
        for keys, slot in ((QKeySequence.StandardKey.Find, lambda: self.open_bar(False)),
                           ("Ctrl+H", lambda: self.open_bar(True)),
                           ("Ctrl+G", self.ask_line), (QKeySequence.StandardKey.FindNext, lambda: self.step(1)),
                           (QKeySequence.StandardKey.FindPrevious, lambda: self.step(-1))):
            QShortcut(QKeySequence(keys), host, slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self.close_bar, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        editor.textChanged.connect(lambda: self.isVisible() and self.search(keep=True))
        self.retranslate()

    def open_bar(self, replace: bool) -> None:
        selected = self.editor.textCursor().selectedText()
        if selected and " " not in selected:
            self.query.setText(selected)
        for w in self.replace_widgets:
            w.setVisible(replace and not self.editor.isReadOnly())
        self.show()
        self.query.setFocus()
        self.query.selectAll()
        self.search()

    def close_bar(self) -> None:
        self.hide()
        self.editor.set_layer("find", [])
        self.editor.setFocus()
        self.closed.emit()

    def search(self, *_a, keep: bool = False) -> None:
        text = self.editor.toPlainText()
        self.matches = tt.find_all(text, self.query.text(), self.case.isChecked())
        if not keep or self.index >= len(self.matches):
            self._nearest(self.editor.textCursor().selectionStart())
        self._paint()

    def _nearest(self, position: int) -> None:
        """The first match from the editor's ``position`` on, else the first one."""
        offset = self.editor.positions().offset(position)
        self.index = next((i for i, m in enumerate(self.matches) if m >= offset), 0 if self.matches else -1)

    def _paint(self) -> None:
        n = len(self.query.text())
        t = tokens()
        self.editor.set_layer("find", [self.editor._selection(m, m + n, t.selection if i == self.index else t.raised)
                                       for i, m in enumerate(self.matches[:2000])])
        self.query.setProperty("invalid", bool(self.query.text()) and not self.matches)
        self.query.style().polish(self.query)
        self.count.setText(tr("find.count", i=self.index + 1, n=len(self.matches)) if self.matches
                           else (tr("find.none") if self.query.text() else ""))
        for w in (self.replace_btn, self.replace_all_btn, self.prev_btn, self.next_btn):
            w.setEnabled(bool(self.matches))

    def step(self, delta: int) -> None:
        if not self.matches:
            return
        self.index = (self.index + delta) % len(self.matches)
        start = self.matches[self.index]
        self.editor.setTextCursor(self.editor.cursor_over(start, start + len(self.query.text())))
        self.editor.centerCursor()
        self._paint()

    def replace(self) -> None:
        if not self.matches or self.editor.isReadOnly():
            return
        if self.index < 0:
            self.index = 0
        start, n = self.matches[self.index], len(self.query.text())
        c = self.editor.cursor_over(start, start + n)
        c.insertText(self.replacement.text())
        self.search(keep=True)
        if self.matches:
            self._nearest(c.position())  # past the new text, which may have what is looked for (10 → 100)
            self.step(0)

    def replace_all(self) -> None:
        if not self.matches or self.editor.isReadOnly():
            return
        n, new = len(self.query.text()), self.replacement.text()
        c = self.editor.textCursor()
        c.beginEditBlock()  # one undo step
        at = self.editor.positions()  # from the end back: what is before a match keeps its place
        for start in reversed(self.matches):
            c.setPosition(at.shown(start))
            c.setPosition(at.shown(start + n), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new)
        c.endEditBlock()
        self.search()

    def ask_line(self) -> None:
        current = self.editor.textCursor().blockNumber() + 1
        line, ok = QInputDialog.getInt(self.editor, tr("find.goto"), tr("find.goto.prompt", n=self.editor.blockCount()),
                                       current, 1, max(1, self.editor.blockCount()))
        if ok:
            self.editor.go_to_line(line)
            self.editor.setFocus()

    def apply_theme(self) -> None:
        self._paint() if self.isVisible() else None

    def retranslate(self) -> None:
        self.query.setPlaceholderText(tr("find.placeholder"))
        self.replacement.setPlaceholderText(tr("find.replace.placeholder"))
        self.case.setToolTip(tr("find.case"))
        self.prev_btn.setToolTip(tr("find.prev"))
        self.next_btn.setToolTip(tr("find.next"))
        self.close_btn.setToolTip(tr("common.close"))
        self.replace_btn.setText(tr("find.replace"))
        self.replace_all_btn.setText(tr("find.replaceAll"))
