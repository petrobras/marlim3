"""Pieces of Resultados: the empty state (drop zone and recent folders), case swatches and the Opções drawer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.i18n import tr
from . import icons
from .charts import series_color
from .components.empty_state import EmptyState
from .live import Retranslatable
from .overview.responsive import Drawer

MAX_RECENT_FOLDERS = 5
SWATCH = 12


def swatch(n: int) -> QIcon:
    """A rounded square in the ``n``-th chart colour: the case's colour when cases are compared."""
    pm = QPixmap(SWATCH * 2, SWATCH * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(series_color(n)))
    p.drawRoundedRect(QRectF(1, 1, SWATCH - 2, SWATCH - 2), 3, 3)
    p.end()
    return QIcon(pm)


def dropped(mime) -> tuple[list[Path], list[Path]]:
    """(folders, .dat files) among dropped URLs."""
    paths = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
    return [p for p in paths if p.is_dir()], [p for p in paths if p.is_file() and p.suffix.lower() == ".dat"]


class ResultsEmpty(Retranslatable, EmptyState):
    """No case yet: import buttons, a drop zone for folders and .dat files, and the recent result folders."""

    foldersChosen = Signal(list)
    filesChosen = Signal(list)

    def __init__(self, import_folder, import_files):
        self.folder_btn = QPushButton(icons.icon("open-folder"), "", clicked=import_folder)
        self.folder_btn.setProperty("role", "primary")
        self.files_btn = QPushButton(icons.icon("file"), "", clicked=import_files)
        super().__init__("drop", actions=(self.folder_btn, self.files_btn))
        self.setAcceptDrops(True)
        self.recent_title = QLabel(objectName="sectionTitle", alignment=Qt.AlignHCenter)
        self.recent_box = QWidget()
        self.recent = QVBoxLayout(self.recent_box)
        self.recent.setContentsMargins(0, 0, 0, 0)
        self.recent.setSpacing(2)
        lay = self.layout()
        lay.insertWidget(lay.count() - 1, self.recent_title)
        lay.insertWidget(lay.count() - 1, self.recent_box, 0, Qt.AlignHCenter)
        self.retranslate()

    def set_recent(self, folders: list[str]) -> None:
        while self.recent.count():
            w = self.recent.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        shown = [f for f in folders if Path(f).is_dir()][:MAX_RECENT_FOLDERS]
        for f in shown:
            b = QPushButton(icons.icon("folder"), f, objectName="linkButton")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, p=f: self.foldersChosen.emit([Path(p)]))
            self.recent.addWidget(b)
        self.recent_title.setVisible(bool(shown))

    def dragEnterEvent(self, e) -> None:  # noqa: N802 - Qt API
        folders, files = dropped(e.mimeData())
        if folders or files:
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # noqa: N802 - Qt API
        folders, files = dropped(e.mimeData())
        if folders:
            self.foldersChosen.emit(folders)
        if files:
            self.filesChosen.emit(files)
        e.acceptProposedAction()

    def retranslate(self) -> None:
        self.set_text(tr("results.emptyTitle"), tr("results.emptyHint"))
        self.folder_btn.setText(tr("results.empty.importFolder"))
        self.files_btn.setText(tr("results.empty.importFiles"))
        self.recent_title.setText(tr("results.recentFolders"))


class OptionsDrawer(Retranslatable, QObject):
    """Opções of a chart: a pane of ``panes`` shown in a drawer over the chart, opened by ``button``."""

    def __init__(self, panes, key: str, host: QWidget):
        super().__init__(host)
        self.panes, self.key = panes, key
        self.drawer = Drawer(host)
        self.drawer.set_panel(panes.detach(key))
        self.drawer.closeRequested.connect(self.close)
        self.button = QPushButton(icons.icon("settings"), "", checkable=True)
        self.button.toggled.connect(lambda on: self.open() if on else self.close())
        panes.collapsedChanged.connect(self._toggled)  # the pane's own toggle closes the drawer
        host.installEventFilter(self)
        self.retranslate()

    def open(self) -> None:
        self.drawer.open()
        self.panes.set_collapsed(self.key, False)
        self.button.setChecked(True)

    def close(self) -> None:
        self.drawer.close_()
        self.panes.set_collapsed(self.key, True)
        self.button.setChecked(False)

    def _toggled(self, key: str, collapsed: bool) -> None:
        if key == self.key and collapsed and not self.drawer.isHidden():
            self.close()

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 - Qt API
        if e.type() == QEvent.Type.Resize:
            self.drawer.place()
        return False

    def retranslate(self) -> None:
        self.button.setText(tr("results.options"))
