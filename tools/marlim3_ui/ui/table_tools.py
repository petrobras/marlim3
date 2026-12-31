"""Shared table behaviour for every table and multi-column tree of the application.

``TableTools(view, key)`` gives a ``QTableView``/``QTreeView`` (and their
widget subclasses):

* a header that wraps long titles over up to three lines (``WrapHeader``),
  so a narrow column still shows its whole title;
* a right-click menu on the header: show/hide each column, show all,
  *Ajustar à largura* (columns share the visible width instead of scrolling;
  below a minimum width per column the table scrolls again), *Ajustar ao
  conteúdo*, *Quebrar linha no cabeçalho*, and for read-only tables
  *Copiar tabela* (TSV with the headers);
* Ctrl+C on read-only tables copies the selected cells as TSV, which pastes
  as cells into external spreadsheets. Editable tables (Edição, Gerador de
  casos) keep their own copy/paste, which also accepts cells copied from
  spreadsheets;
* the choices (hidden columns, fit, wrap) remembered per table in the
  preferences. Tables whose columns depend on the data remember hidden
  columns by title, the others by position.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QKeySequence, QShortcut, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QMenu, QStyle, QStyleOptionHeader, QTableView, QToolTip, QTreeView,
)
from shiboken6 import isValid

from ..app import preferences as pref
from ..core.i18n import tr
from .theme import tokens

MIN_COLUMN = 56      # fit to width never makes a column narrower than this; the table scrolls instead
MAX_TITLE = 160      # nor wider than this for one long word of its title (a unit is never broken)
SAMPLE_ROWS = 60  # rows measured to fit a column to its content (each costs every column a measure)
MAX_SHARE = 420      # a very long column (descriptions, paths) counts at most this much when sharing


def _prefs():
    from ..app.services import services

    return services().prefs


# ---------------------------------------------------------------- header


class WrapHeader(QHeaderView):
    """Horizontal header whose titles wrap (up to ``MAX_LINES`` lines) instead of being cut."""

    MAX_LINES = 3
    PAD_X, PAD_Y = 8, 5  # the theme's section padding

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.wrap = True
        self._height: int | None = None
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.sectionResized.connect(self._relayout)
        self.sectionCountChanged.connect(self._relayout)

    def _text(self, logical: int) -> str:
        m = self.model()
        value = m.headerData(logical, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) if m is not None else None
        return "" if value is None else str(value)

    def _font(self) -> QFont:
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold)  # the theme draws header titles semi-bold
        return f

    def title_lines(self, logical: int, width: int | None = None) -> list[str]:
        """The title broken into at most ``MAX_LINES`` lines for the section width (last one elided)."""
        if width is None:
            width = self.sectionSize(logical) - 2 * self.PAD_X
        return wrap_lines(self._text(logical), self._font(), max(10, width), self.MAX_LINES)

    def lines_needed(self, logical: int) -> int:
        return max(1, len(self.title_lines(logical)))

    def wrapped_height(self) -> int:
        lines = 1
        for i in range(self.count()):
            if not self.isSectionHidden(i):
                lines = max(lines, self.lines_needed(i))
        return lines * QFontMetrics(self._font()).lineSpacing() + 2 * self.PAD_Y + 2

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        s = super().sizeHint()
        if self.wrap:
            s.setHeight(max(s.height(), self.wrapped_height()))
        return s

    def _relayout(self, *_a) -> None:
        h = self.wrapped_height() if self.wrap else None
        if h != self._height:
            self._height = h
            self.updateGeometry()
            self.geometriesChanged.emit()  # the view lays the header out again

    def set_wrap(self, on: bool) -> None:
        self.wrap = on
        self._height = -1
        self._relayout()
        self.viewport().update()

    def paintSection(self, painter, rect, logical) -> None:  # noqa: N802 - Qt API
        if not self.wrap or not rect.isValid():
            super().paintSection(painter, rect, logical)
            return
        opt = QStyleOptionHeader()
        self.initStyleOptionForIndex(opt, logical)
        opt.rect = rect
        text = opt.text
        opt.text = ""
        painter.save()
        self.style().drawControl(QStyle.ControlElement.CE_Header, opt, painter, self)  # background, borders, sort arrow
        painter.restore()
        painter.save()
        font = self._font()
        painter.setFont(font)
        painter.setPen(QColor(tokens().muted))
        r = rect.adjusted(self.PAD_X, self.PAD_Y, -self.PAD_X, -self.PAD_Y)
        if opt.sortIndicator != QStyleOptionHeader.SortIndicator.None_:
            r.adjust(0, 0, -12, 0)
        painter.setClipRect(rect)
        lines = wrap_lines(text, font, max(10, r.width()), self.MAX_LINES)
        step = QFontMetrics(font).lineSpacing()
        top = r.top() + max(0, (r.height() - step * len(lines)) // 2)
        for i, line in enumerate(lines):
            painter.drawText(QRect(r.left(), top + i * step, r.width(), step),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), line)
        painter.restore()

    def viewportEvent(self, e) -> bool:  # noqa: N802 - Qt API
        if e.type() == QEvent.Type.ToolTip:  # the whole title when it had to be shortened
            logical = self.logicalIndexAt(e.pos())
            if logical >= 0:
                m = self.model()
                tip = m.headerData(logical, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole) if m is not None else None
                text = self._text(logical)
                shown = "".join(self.title_lines(logical)).replace(ZWSP, "")
                tip = tip or (text if shown.replace(" ", "") != text.replace(" ", "") else None)
                if tip:
                    QToolTip.showText(e.globalPos(), str(tip), self)
                    return True
        return super().viewportEvent(e)


ZWSP, JOINER = "\u200b", "\u2060"  # a place to break a line, and one where it must not break
_BREAKS = re.compile(r"(?<=[a-zà-ú0-9])(?=[A-ZÀ-Ú])|(?<=[_/])")  # camelCase, snake_case, a/b
_UNIT = re.compile(r"(?<=\s)\((?:[^()\s]|\([^()\s]*\))+\)$")  # "(kgf/cm2)", "((Sm3/d)/(kgf/cm2))" ending a title
_WORDS = re.compile(r"(?<=[a-zà-ú0-9])(?=[A-ZÀ-Ú])|(?<=_)")  # words kept whole when fitting (units stay whole)


def wrap_lines(text: str, font: QFont, width: int, max_lines: int) -> list[str]:
    """Lines of ``text`` for ``width``: break at spaces, then at camelCase/_ boundaries, then anywhere. A unit
    at the end stays whole: ``(kgf/cm2)`` goes to the next line rather than break after its slash.

    More than ``max_lines`` lines: the last one ends with "…".
    """
    if not text:
        return [""]
    unit = _UNIT.search(text)
    name = text[:unit.start()] if unit else text
    soft = _BREAKS.sub(ZWSP, name) + (JOINER.join(unit.group()) if unit else "")
    layout = QTextLayout(soft, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    lines: list[str] = []
    layout.beginLayout()
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        lines.append(soft[line.textStart():line.textStart() + line.textLength()])
    layout.endLayout()
    lines = [ln.replace(ZWSP, "").replace(JOINER, "").strip() for ln in lines] or [""]
    if len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [QFontMetrics(font).elidedText(rest, Qt.TextElideMode.ElideRight, width)]
    return lines


# ---------------------------------------------------------------- copy


def _quote(text: str) -> str:
    """A spreadsheet cell: tabs/newlines/quotes inside it are quoted, like Excel does."""
    if any(ch in text for ch in "\t\n\r\""):
        return '"' + text.replace('"', '""') + '"'
    return text


def _cell(index) -> str:
    v = index.data(Qt.ItemDataRole.DisplayRole)
    return "" if v is None else str(v)


def visible_columns(view) -> list[int]:
    header = _header(view)
    cols = [c for c in range(header.count()) if not header.isSectionHidden(c)]
    return sorted(cols, key=header.visualIndex)


def span_columns(view, selected: set[int]) -> list[int]:
    """The columns on the screen from the first to the last of ``selected``: what a block copied from it holds."""
    visible = visible_columns(view)
    at = [n for n, c in enumerate(visible) if c in selected]
    return visible[at[0]:at[-1] + 1] if at else []


def paste_columns(view, width: int, first: int) -> list[int] | None:
    """The ``width`` columns a pasted block goes to: those on the screen from ``first`` on, in their
    order there (a hidden one gets nothing); None when they are not enough."""
    header = _header(view)
    cols = [c for c in visible_columns(view) if header.visualIndex(c) >= header.visualIndex(first)][:width]
    return cols if len(cols) == width else None


def selection_tsv(view, with_headers: bool = False) -> str:
    """Selected cells as TSV (rows in screen order, visible columns only)."""
    return _tree_tsv(view, with_headers) if isinstance(view, QTreeView) else _table_tsv(view, with_headers)


def _table_tsv(view, with_headers: bool) -> str:
    """From the blocks selected, not cell by cell: thousands of rows are copied at once."""
    sm, model = view.selectionModel(), view.model()
    current = view.currentIndex()
    blocks = [(r.top(), r.bottom(), r.left(), r.right()) for r in sm.selection()] if sm is not None else []
    if not blocks and current.isValid():
        blocks = [(current.row(), current.row(), current.column(), current.column())]
    cols = [c for c in visible_columns(view) if any(left <= c <= right for _t, _b, left, right in blocks)]
    picked: dict[int, set[int]] = {}  # row: its columns
    for top, bottom, left, right in blocks:
        across = [c for c in cols if left <= c <= right]
        for row in range(top, bottom + 1):
            picked.setdefault(row, set()).update(across)
    header = view.verticalHeader()
    rows = sorted((r for r in picked if not header.isSectionHidden(r)), key=header.visualIndex)
    if not cols or not rows:
        return ""
    lines = ["\t".join(_quote(_header_text(view, c)) for c in cols)] if with_headers else []
    for row in rows:
        chosen = picked[row]
        lines.append("\t".join(_quote(_cell(model.index(row, c, view.rootIndex()))) if c in chosen else ""
                               for c in cols))
    return "\n".join(lines)


def _tree_tsv(view, with_headers: bool) -> str:
    """The rows that hold the selection."""
    sm = view.selectionModel()
    indexes = sm.selectedIndexes() if sm is not None else []
    if not indexes and view.currentIndex().isValid():
        indexes = [view.currentIndex()]
    if not indexes:
        return ""
    visible = visible_columns(view)
    cols = [c for c in visible if any(i.column() == c for i in indexes)]
    if all(i.column() == indexes[0].column() for i in indexes):
        cols = visible  # a tree row selection copies the whole row
    rows: dict[tuple, object] = {}
    for i in indexes:
        first = i.siblingAtColumn(0)
        rows.setdefault((view.visualRect(first).top(), first.row(), id(first.internalPointer())), first)
    lines = []
    if with_headers:
        lines.append("\t".join(_quote(_header_text(view, c)) for c in cols))
    for _k, first in sorted(rows.items(), key=lambda kv: kv[0][:2]):
        lines.append("\t".join(_quote(_cell(first.siblingAtColumn(c))) for c in cols))
    return "\n".join(lines)


def table_tsv(view) -> str:
    """The whole table (top-level rows, visible columns) with its headers."""
    model = view.model()
    cols = visible_columns(view)
    lines = ["\t".join(_quote(_header_text(view, c)) for c in cols)]
    for r in range(model.rowCount()):
        lines.append("\t".join(_quote(_cell(model.index(r, c))) for c in cols))
    return "\n".join(lines)


def _header(view) -> QHeaderView:
    return view.horizontalHeader() if isinstance(view, QTableView) else view.header()


def _header_text(view, col: int) -> str:
    v = view.model().headerData(col, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
    return "" if v is None else str(v)


# ---------------------------------------------------------------- the tools


class ColumnWidths:
    """Column widths of one view: fit to the visible width, or to the contents (measured once per data state)."""

    def __init__(self, view, header: WrapHeader, fixed: set[int]):
        self.view, self.header, self.fixed = view, header, fixed
        self.cache: dict[tuple[int, float], int] = {}

    def forget(self, *_a) -> None:
        self.cache.clear()

    def title_floor(self, c: int) -> int:
        """Width that shows the longest title word whole (camelCase parts count as words)."""
        fm = QFontMetrics(self.header._font())
        words = _WORDS.sub(" ", _header_text(self.view, c)).split() or [""]
        word = max(fm.horizontalAdvance(w) for w in words) + 2 * WrapHeader.PAD_X + 4
        return max(self.unit_floor(c), min(MAX_TITLE, word))

    def unit_floor(self, c: int) -> int:
        """Width that shows the title's unit whole: ``(kgf/cm2)`` is not broken, however narrow the table."""
        unit = _UNIT.search(_header_text(self.view, c))
        width = QFontMetrics(self.header._font()).horizontalAdvance(unit.group()) if unit else 0
        return max(MIN_COLUMN, width + 2 * WrapHeader.PAD_X + 4)

    def content(self, c: int) -> int:
        key = (c, self.view.font().pointSizeF())
        if key not in self.cache:
            # Qt reads up to 1000 rows per column by default: sample fewer, and only when the data changed. A
            # column's rows are counted by the horizontal header's precision (QTableView and QTreeView alike).
            headers = (self.header, self.view.verticalHeader()) if hasattr(self.view, "verticalHeader") else (self.header,)
            for header in headers:
                if header.resizeContentsPrecision() != SAMPLE_ROWS:
                    header.setResizeContentsPrecision(SAMPLE_ROWS)
            self.cache[key] = max(self.title_floor(c), min(MAX_SHARE, self.view.sizeHintForColumn(c)))
        return self.cache[key]

    def fit_width(self) -> None:
        """Columns share the visible width: first every title word whole, then the rest by content."""
        cols = [c for c in visible_columns(self.view) if c not in self.fixed]
        avail = self.view.viewport().width() - sum(self.header.sectionSize(c) for c in self.fixed
                                                   if not self.header.isSectionHidden(c))
        if not cols or avail < MIN_COLUMN:
            return
        self.header.setStretchLastSection(False)
        narrowest = {c: self.unit_floor(c) for c in cols}
        if sum(narrowest.values()) > avail:  # too many columns for the width: minimum widths, scroll
            for c in cols:
                self.header.resizeSection(c, max(narrowest[c], min(self.content(c), MAX_TITLE)))
            return
        floor = {c: self.title_floor(c) for c in cols}
        want = {c: self.content(c) for c in cols}
        if sum(floor.values()) > avail:  # titles must wrap inside words: share by title width
            base = narrowest
            extra = avail - sum(narrowest.values())
            need = {c: floor[c] - narrowest[c] for c in cols}
        else:
            base = floor
            extra = avail - sum(floor.values())
            need = {c: want[c] - floor[c] for c in cols}
        total_need = sum(need.values())
        if total_need <= extra:  # everything fits: the leftover goes by content width
            spare = extra - total_need
            weight = sum(want.values()) or 1
            sizes = {c: base[c] + need[c] + int(spare * want[c] / weight) for c in cols}
        else:
            sizes = {c: base[c] + int(need[c] * extra / total_need) for c in cols}
        sizes[cols[-1]] += avail - sum(sizes.values())  # rounding: the last column takes the leftover pixels
        for c in cols:
            if self.header.sectionSize(c) != sizes[c]:
                self.header.resizeSection(c, sizes[c])

    def fit_contents(self, fit: bool) -> None:
        for c in visible_columns(self.view):
            if c not in self.fixed:
                self.header.resizeSection(c, self.content(c) if fit else
                                          max(MIN_COLUMN, self.view.sizeHintForColumn(c),
                                              self.header.sectionSizeHint(c)))


class TableTools(QObject):
    """Column chooser, fit to width, wrapped header and TSV copy for one view (see the module doc)."""

    def __init__(self, view: QAbstractItemView, key: str, *, dynamic: bool = False,
                 default_hidden: tuple[int, ...] = (), fit: bool = True, wrap: bool = True,
                 copy: bool = True, fixed: tuple[int, ...] = (), context: Callable[[], str] | None = None,
                 header_menu: Callable | None = None):
        super().__init__(view)
        self.view = view
        self.key = key
        self.dynamic = dynamic
        self.default_hidden = set(default_hidden)
        self.fixed = set(fixed)  # columns with a fixed width (icon buttons): never resized
        self.context = context
        self.header_menu = header_menu  # callable(pos) -> QMenu | None: the table's own header items first
        self.copy_enabled = copy
        self._install_header()
        self.widths = ColumnWidths(view, self.header, self.fixed)
        p = _prefs()
        saved_fit, saved_wrap = p.get(pref.TABLE_FIT.of(self.key)), p.get(pref.TABLE_WRAP.of(self.key))
        self.fit = fit if saved_fit is None else saved_fit
        self.header.set_wrap(wrap if saved_wrap is None else saved_wrap)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(self._menu)
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self.apply)
        self._model = None
        self._watch_model()
        view.viewport().installEventFilter(self)
        if copy:
            sc = QShortcut(QKeySequence.StandardKey.Copy, view, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(self.copy_selection)
            self.shortcut = sc
        self.apply()  # hidden columns at once; widths again once the view has its size

    # ---- setup

    def _install_header(self) -> None:
        old = _header(self.view)
        if isinstance(old, WrapHeader):
            self.header = old
            return
        # Order and widths set up before the tools were installed carry over (Qt deletes the old header).
        order = [old.logicalIndex(v) for v in range(old.count())]
        widths = [old.sectionSize(i) for i in range(old.count())]
        new = WrapHeader(self.view)
        new.setStretchLastSection(old.stretchLastSection())
        new.setDefaultSectionSize(old.defaultSectionSize())
        new.setMinimumSectionSize(min(old.minimumSectionSize(), MIN_COLUMN // 2))
        new.setSortIndicatorShown(old.isSortIndicatorShown())
        new.setSectionsMovable(old.sectionsMovable())
        if isinstance(self.view, QTableView):
            self.view.setHorizontalHeader(new)
        else:
            self.view.setHeader(new)
        new.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i, w in enumerate(widths[:new.count()]):
            new.resizeSection(i, w)
        for v, logical in enumerate(order[:new.count()]):
            if new.visualIndex(logical) != v:
                new.moveSection(new.visualIndex(logical), v)
        self.header = new

    def _watch_model(self) -> None:
        model = self.view.model()
        if model is self._model or model is None:
            return
        self._model = model
        # Columns changed: hidden columns at once (no flash of a hidden column); widths on the next pass.
        for sig in (model.modelReset, model.headerDataChanged, model.columnsInserted, model.columnsRemoved):
            sig.connect(self._columns_changed)
        for sig in (model.layoutChanged, model.rowsInserted, model.rowsRemoved):
            sig.connect(self.schedule)
        # Content widths are measured once per data state (fitting runs on every resize).
        for sig in (model.modelReset, model.layoutChanged, model.rowsInserted, model.rowsRemoved,
                    model.columnsInserted, model.columnsRemoved, model.headerDataChanged):  # not dataChanged: highlights
            sig.connect(self.widths.forget)

    def _hidden_key(self):
        ctx = self.context() if self.context else ""
        return pref.TABLE_HIDDEN_IN.of(self.key, ctx) if ctx else pref.TABLE_HIDDEN.of(self.key)

    def schedule(self, *_a) -> None:
        if self._alive():
            self._timer.start()

    def _alive(self) -> bool:
        return isValid(self) and isValid(self.view)  # models still signal while their view is destroyed

    def _columns_changed(self, *_a) -> None:
        if self._alive():
            self.apply_hidden()
            self.schedule()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.Resize and self.fit:
            self.schedule()
        return False

    # ---- columns

    def _column_ids(self) -> list[str]:
        return [self._col_id(c) for c in range(self.header.count())]

    def _col_id(self, c: int) -> str:
        return _header_text(self.view, c) if self.dynamic else f"#{c}"

    def hidden_ids(self) -> set[str]:
        raw = _prefs().get(self._hidden_key())
        if raw is None:
            return {self._col_id(c) for c in self.default_hidden if c < self.header.count()}
        return {str(x) for x in raw}

    def set_hidden(self, col: int, hidden: bool) -> None:
        ids = self.hidden_ids()
        cid = self._col_id(col)
        (ids.add if hidden else ids.discard)(cid)
        if len([c for c in range(self.header.count()) if self._col_id(c) not in ids]) == 0:
            return  # never hide every column
        _prefs().set(self._hidden_key(), sorted(ids))
        self.apply()

    def show_all(self) -> None:
        _prefs().set(self._hidden_key(), [])
        self.apply()

    def set_fit(self, on: bool) -> None:
        self.fit = on
        _prefs().set(pref.TABLE_FIT.of(self.key), on)
        if not on:
            self.widths.fit_contents(False)
        self.apply()

    def set_wrap(self, on: bool) -> None:
        _prefs().set(pref.TABLE_WRAP.of(self.key), on)
        self.header.set_wrap(on)

    def apply(self) -> None:
        """Hidden columns from the preferences, then the widths (fit to width when on)."""
        if not self._alive():
            return
        self._watch_model()
        if self.view.model() is None:
            return
        self.apply_hidden()
        for c in self.fixed:
            if c < self.header.count():
                self.header.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        if self.fit:
            self.widths.fit_width()
        self.header._relayout()

    def apply_hidden(self) -> None:
        if self.view.model() is None:
            return
        hidden = self.hidden_ids()
        for c in range(self.header.count()):
            want = self._col_id(c) in hidden
            if self.header.isSectionHidden(c) != want:
                self.header.setSectionHidden(c, want)

    # ---- copy

    def copy_selection(self, with_headers: bool = False) -> None:
        text = selection_tsv(self.view, with_headers)
        if text:
            QGuiApplication.clipboard().setText(text)

    def copy_table(self) -> None:
        QGuiApplication.clipboard().setText(table_tsv(self.view))

    # ---- menu

    def build_menu(self, pos=None) -> QMenu:
        menu = self.header_menu(pos) if self.header_menu is not None and pos is not None else None
        if menu is None:
            menu = QMenu(self.view)
        elif not menu.isEmpty():
            menu.addSeparator()
        title = menu.addAction(tr("tables.columns"))
        title.setEnabled(False)
        hidden = self.hidden_ids()
        shown = [c for c in range(self.header.count()) if self._col_id(c) not in hidden]
        for c in sorted(range(self.header.count()), key=self.header.visualIndex):
            label = _header_text(self.view, c).replace("\n", " ") or f"{tr('tables.column')} {c + 1}"
            a = menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(c in shown)
            a.setEnabled(not (c in shown and len(shown) == 1))  # the last visible column stays
            a.toggled.connect(lambda on, c=c: self.set_hidden(c, not on))
        menu.addAction(tr("tables.showAll"), self.show_all).setEnabled(len(shown) < self.header.count())
        menu.addSeparator()
        fit = menu.addAction(tr("tables.fit"))
        fit.setCheckable(True)
        fit.setChecked(self.fit)
        fit.toggled.connect(self.set_fit)
        menu.addAction(tr("tables.fitContents"), self._contents_action)
        wrap = menu.addAction(tr("tables.wrap"))
        wrap.setCheckable(True)
        wrap.setChecked(self.header.wrap)
        wrap.toggled.connect(self.set_wrap)
        if self.copy_enabled:
            menu.addSeparator()
            menu.addAction(tr("tables.copySelection"), self.copy_selection).setShortcut(QKeySequence.StandardKey.Copy)
            menu.addAction(tr("tables.copySelectionHeaders"), lambda: self.copy_selection(True))
            menu.addAction(tr("tables.copyTable"), self.copy_table)
        return menu

    def _contents_action(self) -> None:
        if self.fit:
            self.set_fit(False)  # widths from the contents: the table may scroll again
        else:
            self.widths.fit_contents(self.fit)

    def _menu(self, pos) -> None:
        self.build_menu(pos).exec(self.header.mapToGlobal(pos))
