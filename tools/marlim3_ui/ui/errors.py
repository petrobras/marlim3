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


class ErrorDialog(Retranslatable, QDialog):
    """The errors of this session, latest summary on top. Closing it clears the list."""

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
        self.errors: list[tuple[str, str]] = []
        self.retranslate()

    def add(self, summary: str, details: str) -> None:
        self.errors.append((summary, details))
        self.summary.setText(summary)
        self.count.setText(tr("error.count", count=len(self.errors)))
        self.count.setVisible(len(self.errors) > 1)
        separator = "\n" + "─" * 60 + "\n" if self.details.toPlainText() else ""
        self.details.appendPlainText(f"{separator}{details.rstrip()}")

    def report_text(self) -> str:
        """Diagnostic information followed by every traceback shown, for a bug report."""
        return f"{diagnostic_text()}\n\n{self.details.toPlainText()}\n"

    def copy_details(self) -> None:
        QApplication.clipboard().setText(self.report_text())

    def closeEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.errors.clear()
        self.details.clear()
        super().closeEvent(e)

    def retranslate(self) -> None:
        self.setWindowTitle(tr("error.title"))
        self.explanation.setText(tr("error.text"))
        self.copy_btn.setText(tr("error.copy"))
        self.logs_btn.setText(tr("menu.openLogs").replace("&", ""))
        self.close_btn.setText(tr("common.close"))
        if self.errors:
            self.count.setText(tr("error.count", count=len(self.errors)))


class ErrorReporter(QObject):
    """Receives errors from any thread; shows them on the GUI thread in an ``ErrorDialog``."""

    reported = Signal(str, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.dialog: ErrorDialog | None = None
        # Emitted from a worker thread, the queued connection runs ``_show`` on this object's (GUI) thread.
        self.reported.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def report(self, summary: str, details: str) -> None:
        """Safe from any thread (the ``report`` callback of ``diagnostics.install_hooks``)."""
        if alive(self):
            self.reported.emit(summary, details)

    @Slot(str, str)
    def _show(self, summary: str, details: str) -> None:
        try:
            if self.dialog is None or not alive(self.dialog):
                self.dialog = ErrorDialog(QApplication.activeWindow())
            self.dialog.add(summary, details)
            self.dialog.show()
            self.dialog.raise_()
        except Exception:  # noqa: BLE001 - reported, the dialog's own error would come back here, in a loop
            log.exception("could not show the error dialog for: %s", summary)
