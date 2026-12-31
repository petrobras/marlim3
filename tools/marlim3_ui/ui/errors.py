"""Unexpected errors: the dialog that shows them, and diagnostics for bug reports.

``ErrorReporter`` is created on the GUI thread and passed to
``diagnostics.install_hooks``: an unhandled exception on any thread reaches
``report()``, which hands it to the GUI thread through a queued signal. The
errors appear in one non-modal dialog (summary, explanation, details, *Copiar
detalhes*, *Abrir pasta de logs*); errors that arrive while it is open are
appended to it instead of opening more windows.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QtMsgType, QUrl, Signal, Slot, qInstallMessageHandler
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from .live import Retranslatable
from .. import diagnostics
from ..core.i18n import tr
from .theme import mono_font
from .widgets import alive

log = logging.getLogger(__name__)

_QT_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}


def _qt_message(mode, _context, message: str) -> None:
    logging.getLogger("marlim3_ui.qt").log(_QT_LEVELS.get(mode, logging.WARNING), "%s", message)


def install_qt_message_handler() -> None:
    """Send Qt's own messages (warnings, criticals…) to the log instead of the bare console."""
    qInstallMessageHandler(_qt_message)


def log_folder() -> Path:
    from ..app.services import data_dir

    return data_dir() / "logs"


def open_log_folder() -> None:
    current = diagnostics.log_file()
    folder = current.parent if current else log_folder()
    folder.mkdir(parents=True, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def diagnostic_text() -> str:
    """``diagnostics.diagnostic_info`` plus Qt, the screen and the configured engines."""
    import PySide6
    from PySide6.QtCore import qVersion

    from ..app.services import services

    extra = {"PySide6": PySide6.__version__, "Qt": qVersion()}
    app = QApplication.instance()
    screen = app.primaryScreen() if app is not None else None
    if screen is not None:
        size = screen.size()
        extra["Screen"] = f"{size.width()}×{size.height()} at {screen.devicePixelRatio():g}×"
    engines = services().settings.engines
    extra["Engines"] = "; ".join(
        f"{e.name} ({e.kind}, {Path(e.executable).name or '-'}{', default' if e.default else ''}"
        f"{'' if e.enabled else ', disabled'})" for e in engines
    ) or "-"
    return diagnostics.diagnostic_info(extra)


MAX_ERRORS = 50  # different errors with their details; the others are in the log


class ErrorDialog(Retranslatable, QDialog):
    """The errors since it opened, latest summary on top: equal ones once, with how many. Closing it clears the
    list."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("errorDialog")
        self.setModal(False)
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)
        self.summary = QLabel(objectName="errorSummary")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.explanation = QLabel(objectName="muted")
        self.explanation.setWordWrap(True)
        self.count = QLabel(objectName="muted")
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setFont(mono_font())
        self.details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        buttons = QHBoxLayout()
        self.copy_btn = QPushButton()
        self.copy_btn.clicked.connect(self.copy_details)
        self.logs_btn = QPushButton()
        self.logs_btn.clicked.connect(open_log_folder)
        self.close_btn = QPushButton()
        self.close_btn.setProperty("role", "primary")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.close)
        buttons.addWidget(self.copy_btn)
        buttons.addWidget(self.logs_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        lay.addWidget(self.summary)
        lay.addWidget(self.explanation)
        lay.addWidget(self.count)
        lay.addWidget(self.details, 1)
        lay.addLayout(buttons)
        self.errors: list[tuple[str, str]] = []  # the different ones, in the order they came
        self.times: dict[tuple[str, str], int] = {}
        self.total = 0
        self.retranslate()

    def add(self, summary: str, details: str) -> None:
        error = (summary, details)
        self.total += 1
        if error in self.times or len(self.errors) < MAX_ERRORS:
            self.times[error] = self.times.get(error, 0) + 1
        self._tell_count()
        if self.times.get(error) != 1:
            return
        self.errors.append(error)
        self.summary.setText(summary)
        separator = "\n" + "─" * 60 + "\n" if self.details.toPlainText() else ""
        self.details.appendPlainText(f"{separator}{details.rstrip()}")

    def report_text(self) -> str:
        """Diagnostic information followed by every traceback shown, for a bug report."""
        repeated = "".join(f"{n} × {summary}\n" for (summary, _d), n in self.times.items() if n > 1)
        return f"{diagnostic_text()}\n\n{repeated}{self.details.toPlainText()}\n"

    def copy_details(self) -> None:
        QApplication.clipboard().setText(self.report_text())

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.errors.clear()
        self.times.clear()
        self.total = 0
        self.details.clear()
        super().closeEvent(e)

    def retranslate(self) -> None:
        self.setWindowTitle(tr("error.title"))
        self.explanation.setText(tr("error.text"))
        self.copy_btn.setText(tr("error.copy"))
        self.logs_btn.setText(tr("menu.openLogs").replace("&", ""))
        self.close_btn.setText(tr("common.close"))
        self._tell_count()

    def _tell_count(self) -> None:
        self.count.setText(tr("error.count", count=self.total))
        self.count.setVisible(self.total > 1)


class ErrorReporter(QObject):
    """Receives errors from any thread; shows them on the GUI thread in an ``ErrorDialog``."""

    reported = Signal(str, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.dialog: ErrorDialog | None = None
        # Emitted from a worker thread, the queued connection runs ``_show`` on this object's (GUI) thread.
        self.reported.connect(self._show, Qt.ConnectionType.QueuedConnection)
        self.seen: set[int] = set()  # errors shown already: one that repeats does not open the window again

    def report(self, summary: str, details: str) -> None:
        """Safe from any thread (the ``report`` callback of ``diagnostics.install_hooks``)."""
        if alive(self):
            self.reported.emit(summary, details)

    @Slot(str, str)
    def _show(self, summary: str, details: str) -> None:
        try:
            error = hash((summary, details))
            if error in self.seen and (self.dialog is None or not alive(self.dialog) or not self.dialog.isVisible()):
                return  # closed by the user since: the log has it
            again = error in self.seen
            self.seen.add(error)
            if self.dialog is None or not alive(self.dialog):
                self.dialog = ErrorDialog(QApplication.activeWindow())
            self.dialog.add(summary, details)
            if not again:
                self.dialog.show()
                self.dialog.raise_()
        except Exception:  # noqa: BLE001 - reported, the dialog's own error would come back here, in a loop
            log.exception("could not show the error dialog for: %s", summary)
