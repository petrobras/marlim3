"""F6 / Shift+F6: move the keyboard focus between the window's regions.

The regions, in order: the activity bar, the command bar, the page (for a model: its tree, its view
and the inspector), the bottom panel and the status bar; hidden ones are skipped.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QGraphicsView, QLineEdit, QPlainTextEdit, QTextEdit, QWidget,
)

CONTENT = (QAbstractItemView, QPlainTextEdit, QTextEdit, QGraphicsView, QLineEdit)  # preferred over buttons


def regions(window: Any) -> list[QWidget]:
    """The visible regions of ``window`` (a ``MainWindow``), in F6 order."""
    out: list[QWidget | None] = [window.activity, window.command_bar]
    page = window.pages.currentWidget()
    tab = window.current_tab() if page is window.models else None
    if tab is not None:
        out += [tab.tree, tab.__dict__.get("text_tree"), tab.views, tab.inspector]  # Texto's tree once built
    else:
        out.append(page)
    out += [window.bottom, window.statusBar()]
    return [w for w in out if w is not None and w.isVisible()]


def focus_target(region: QWidget, nested: Sequence[QWidget] = ()) -> QWidget | None:
    """The widget that takes the focus in ``region``: its first content widget (tree, table, editor, chart),
    else its first focusable one; widgets inside the ``nested`` regions belong to those."""
    inner = [r for r in nested if r is not region and region.isAncestorOf(r)]
    usable = [w for w in [region, *region.findChildren(QWidget)]
              if w.isVisible() and w.isEnabled() and w.focusPolicy() & Qt.FocusPolicy.TabFocus
              and not any(r is w or r.isAncestorOf(w) for r in inner)]
    return next((w for w in usable if isinstance(w, CONTENT)), usable[0] if usable else None)


def current(found: list[QWidget], focused: QWidget | None) -> int:
    """The index of the innermost region holding ``focused``, or -1."""
    best, depth = -1, -1
    for i, r in enumerate(found):
        if focused is not None and (r is focused or r.isAncestorOf(focused)):
            d = 0
            w: QWidget | None = focused
            while w is not None and w is not r:
                w, d = w.parentWidget(), d + 1
            if best < 0 or d < depth:
                best, depth = i, d
    return best


def move(window: Any, step: int) -> QWidget | None:
    """Focus the next (``step`` 1) or previous (-1) region with something focusable; the widget focused."""
    found = regions(window)
    if not found:
        return None
    start = current(found, QApplication.focusWidget())
    if start < 0:  # focus outside every region: F6 starts at the first, Shift+F6 at the last
        start = -1 if step > 0 else len(found)
    for k in range(1, len(found) + 1):
        target = focus_target(found[(start + step * k) % len(found)], found)
        if target is not None:
            target.setFocus(Qt.FocusReason.TabFocusReason)
            return target
    return None
