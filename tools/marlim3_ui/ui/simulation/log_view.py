"""``LogView``: a log file as text; the engine's own ``simulacao.log``, which is JSON, as a report of it.

The report (``core/run_log.py``) says how the run ended, then its failures, its warnings and the steps it
completed. A property it names opens the model there. ``raw_cb``, which the panel puts among its tools, shows
the JSON instead. Used by Logs, in Simulação, and by Log, in the bottom panel.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from html import escape
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QCheckBox, QPlainTextEdit, QStackedWidget, QTextBrowser, QWidget

from ...app.viewmodels.simulation import SimulationViewModel
from ...core import jsonpointer as jp
from ...core import run_log
from ...core.i18n import tr
from ...core.results import LOG_TAIL_BYTES
from ..controller import nearest
from ..live import Retranslatable, Themed
from ..theme import mono_font, tokens, type_font

MAX_ENTRIES = 500  # messages of a kind shown in the report


class _Report(QTextBrowser):
    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        at = self.verticalScrollBar().value()
        super().showEvent(e)
        self.verticalScrollBar().setValue(at)  # Qt scrolls to the text cursor on the first show


class LogView(Retranslatable, Themed, QStackedWidget):
    located = Signal(str, int)  # clicked in the report: a property (its pointer, or "") and a line of the model's file
    reportShown = Signal(bool)  # a report, or a text

    def __init__(self, follow: Callable[[], bool] = lambda: False, limit: int = LOG_TAIL_BYTES,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.follow, self.limit = follow, limit  # whether a text stays at its end as it grows; how much of it is read
        self.report = _Report()
        self.report.setOpenLinks(False)
        self.report.document().setIndentWidth(18)  # of the bullets
        self.report.anchorClicked.connect(self._clicked)
        self.plain = QPlainTextEdit(readOnly=True)
        self.plain.setFont(mono_font())
        self.plain.setMaximumBlockCount(20000)
        self.raw_cb = QCheckBox()
        self.raw_cb.toggled.connect(self._show)
        self.addWidget(self.plain)
        self.addWidget(self.report)
        self.path: Path | None = None
        self.contains, self.none = "", ""
        self.log: run_log.RunLog | None = None  # the engine's log, when the file is one
        self._links: list[tuple[str, int]] = []
        self._seen: tuple | None = None
        self.retranslate()

    def show_file(self, path: str | Path | None, contains: str = "", none: str = "") -> None:
        """Show the file, or the lines and messages of it that have ``contains``; ``none`` when there is no
        file. Read again only when it changes: a timer may call this (a network drive stays quiet)."""
        seen = (str(path or ""), contains.strip(), none, _stamp(path))
        if seen == self._seen:
            return
        other = self._seen is None or self._seen[0] != seen[0]
        self._seen = seen
        self.path, self.contains, self.none = Path(path) if path else None, contains.strip(), none
        self.log = run_log.read(self.path) if self.path is not None else None
        self._show()
        if other:  # another file's report starts at its top
            self.report.verticalScrollBar().setValue(0)

    def toPlainText(self) -> str:  # noqa: N802 - Qt naming, as the text it stands for
        return self.report.toPlainText() if self.currentWidget() is self.report else self.plain.toPlainText()

    def _show(self, *_a) -> None:
        self.raw_cb.setVisible(self.log is not None)
        report = self.log if not self.raw_cb.isChecked() else None
        if report is not None:
            bar = self.report.verticalScrollBar()
            keep = bar.value()
            self.report.setHtml(self._html(report))
            bar.setValue(keep)
        else:
            self._show_text(self.none if self.path is None
                            else SimulationViewModel.log_text(self.path, self.contains, self.limit))
        self.setCurrentWidget(self.plain if report is None else self.report)
        self.reportShown.emit(report is not None)

    def _show_text(self, text: str) -> None:
        if text == self.plain.toPlainText():
            return
        bar = self.plain.verticalScrollBar()
        at_end, keep = bar.value() >= bar.maximum() - 2, bar.value()
        self.plain.setPlainText(text)
        if self.follow() or at_end:
            self.plain.moveCursor(QTextCursor.MoveOperation.End)
        else:
            bar.setValue(keep)

    # ---- the report

    def _html(self, log: run_log.RunLog) -> str:
        t = tokens()
        self._links = []
        kind, title = (("error", "logs.failed") if log.failed else
                       ("warning", "logs.doneWarnings") if log.count(run_log.WARNING) else ("success", "logs.done"))
        run = " · ".join(escape(s) for s in (log.file, log.date, log.version) if s)
        out = [f'<p style="margin:4px 0 0 0; color:{getattr(t, kind)}; {type_font("title")}">{escape(tr(title))}</p>',
               f'<p style="margin:2px 0 0 0; color:{t.muted};">{run}</p>']
        some = False
        for section, colour in ((run_log.ERROR, t.error), (run_log.WARNING, t.warning), (run_log.INFO, t.muted)):
            found = [e for e in log.entries if e.kind == section and self._matches(e)]
            if not found:
                continue
            some = True
            head = tr(f"logs.section.{section}", count=sum(e.times for e in found))
            out.append(f'<p style="margin:12px 0 2px 0; color:{colour}; {type_font("strong")}">{escape(head)}</p>')
            out.append("<ul style='margin:0; -qt-list-indent:1;'>"
                       + "".join(self._item(e) for e in found[:MAX_ENTRIES]) + "</ul>")
            if len(found) > MAX_ENTRIES:
                out.append(f"<p>{escape(tr('logs.more', count=len(found) - MAX_ENTRIES))}</p>")
        if self.contains and not some:
            out.append(f'<p style="margin:12px 0 0 0;">{escape(tr("logs.noMatch", text=self.contains))}</p>')
        return "".join(out)

    def _matches(self, e: run_log.Entry) -> bool:
        return self.contains.lower() in f"{e.message}\n{e.where}\n{e.about}".lower()

    def _item(self, e: run_log.Entry) -> str:
        """The message, with what it is about, where it is and how many times it came below it."""
        line = tr("logs.line", line=e.line) if e.line else ""
        if line and not run_log.pointers(e.where):  # the only place told
            line = self._link(line, "", e.line)
        elif line:
            line = escape(line)
        notes = [self._linked(e.where, e.line), line, escape(e.about),
                 escape(tr("logs.times", count=e.times)) if e.times > 1 else ""]
        below = " · ".join(n for n in notes if n)
        style = f"color:{tokens().muted}; {type_font('caption')}"
        return (f'<li style="margin:0 0 4px 0;">{self._linked(e.message, e.line)}'
                + (f'<br/><span style="{style}">{below}</span>' if below else "") + "</li>")

    def _linked(self, text: str, line: int) -> str:
        """``text`` with the properties it names as links to them in the model."""
        out, at = [], 0
        for start, end, pointer in run_log.pointers(text):
            out += [escape(text[at:start]), self._link(jp.display(pointer), pointer, line)]
            at = end
        return "".join(out) + escape(text[at:])

    def _link(self, text: str, pointer: str, line: int) -> str:
        self._links.append((pointer, line))
        return (f'<a href="{len(self._links) - 1}" title="{escape(tr("logs.goto"))}" '
                f'style="color:{tokens().accent};">{escape(text)}</a>')

    def _clicked(self, url: QUrl) -> None:
        self.located.emit(*self._links[int(url.toString())])

    def retranslate(self) -> None:
        self.raw_cb.setText(tr("logs.raw"))
        self.raw_cb.setToolTip(tr("logs.raw.tip"))
        self.apply_theme()

    def apply_theme(self) -> None:
        """The report is written again, in the language and the colours of now."""
        if self.log is not None:
            self._show()


def open_at(window, path: str, pointer: str, line: int) -> None:
    """The model at ``path`` in Texto, at the property the engine names (the closest there is: it may name one
    that is missing), else at ``line`` of the file."""
    tab = window.open_path(path)
    if tab is None:
        return  # the window says why
    doc = tab.docs.doc
    found = nearest(tab.docs, pointer)
    tab.goto_issue(found, _line_start(doc.text, line) if line and not found else None)


def _line_start(text: str, line: int) -> int:
    start = 0
    for _ in range(line - 1):
        end = text.find("\n", start)
        if end < 0:
            break
        start = end + 1
    return start


def _stamp(path: str | Path | None) -> tuple[int, int] | None:
    """Size and time of a log file: read again only when they change."""
    try:
        st = os.stat(path) if path else None
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns) if st else None
