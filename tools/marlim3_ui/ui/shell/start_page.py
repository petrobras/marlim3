"""The start page (no model open) and the drop highlight.

::

        Marlim 3
        Abra um modelo .mr3 ou arraste arquivos para esta janela.
        [Abrir modelo…] [Novo modelo…] [Adicionar pasta de resultados…]

    ┌Recentes──────────────────────────────┐  ┌Demos──────────────────┐
    │ ▣ model.mr3    ~/casos/poço   12/03 📌│  │ [card] [card]         │
    │ ▣ other.mr3    ~/casos        10/03   │  │ [card] [card]         │
    └──────────────────────────────────────┘  ├Motor──────────────────┤
                                              │ name · [Configurar…]  │
                                              └───────────────────────┘

Pinned files come first and stay when they leave the recent list; the pin is the button at
the end of a row (or the row's menu). The drop highlight is ``drop_overlay.py``.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, QLocale, QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QSizePolicy, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from ...app import preferences as pref
from ...core.i18n import language, tr
from .. import icons
from ..document_tab import reveal_in_folder
from ..live import Retranslatable, Themed
from ..theme import tokens

PIN_SIZE = 28
DEMO_COLUMNS = 2
MAX_DEMOS = 6  # cards; the rest are in Arquivo › Demos
SIDE_WIDTH = 440  # the Demos and Motor column


def modified(path: Path) -> str:
    try:
        stamp = QDateTime.fromSecsSinceEpoch(int(path.stat().st_mtime))
    except OSError:
        return ""
    return QLocale(language().replace("-", "_")).toString(stamp, QLocale.FormatType.ShortFormat)


class RecentDelegate(QStyledItemDelegate):
    """Name over folder, the date and the pin on the right; a click on the pin toggles it."""

    def __init__(self, page: StartPage):
        super().__init__(page.recent)
        self.page = page

    @staticmethod
    def pin_rect(rect: QRect) -> QRect:
        return QRect(rect.right() - PIN_SIZE - 6, rect.center().y() - PIN_SIZE // 2, PIN_SIZE, PIN_SIZE)

    def paint(self, painter, option, index) -> None:
        path, pinned = index.data(Qt.ItemDataRole.UserRole), index.data(Qt.ItemDataRole.UserRole + 1)
        t, fm = tokens(), option.fontMetrics
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(t.selection))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor(t.raised))
        r = option.rect.adjusted(12, 6, -12, -6)
        icons.icon("file", "muted").paint(painter, QRect(r.left(), r.center().y() - 9, 18, 18))
        pin = self.pin_rect(option.rect)
        if pinned or option.state & QStyle.StateFlag.State_MouseOver:
            icons.icon("pin", "accent" if pinned else "muted").paint(painter, pin.adjusted(6, 6, -6, -6))
        date = modified(Path(path))
        dw = fm.horizontalAdvance(date)
        text = QRect(r.left() + 30, r.top(), pin.left() - r.left() - 30 - dw - 16, r.height())
        painter.setPen(QColor(t.muted))
        painter.drawText(QRect(text.right() + 8, r.top(), dw + 8, r.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, date)
        half = r.height() // 2
        painter.setPen(QColor(t.text))
        painter.drawText(text.adjusted(0, 0, 0, -half), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                         fm.elidedText(Path(path).name, Qt.TextElideMode.ElideMiddle, text.width()))
        painter.setPen(QColor(t.muted))
        painter.drawText(text.adjusted(0, half, 0, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                         fm.elidedText(str(Path(path).parent), Qt.TextElideMode.ElideMiddle, text.width()))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, option.fontMetrics.height() * 2 + 18)

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.MouseButtonRelease and self.pin_rect(option.rect).contains(event.position().toPoint()):
            self.page.toggle_pin(index.data(Qt.ItemDataRole.UserRole))
            return True
        return False


class StartPage(Retranslatable, Themed, QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 40, 48, 32)
        outer.setSpacing(0)
        self.title = QLabel(objectName="startTitle")
        self.subtitle = QLabel(objectName="emptyHint")
        self.subtitle.setWordWrap(True)
        self.new_btn = QPushButton()
        self.new_btn.clicked.connect(window.new_model)
        self.open_btn = QPushButton()
        self.open_btn.setProperty("role", "primary")
        self.open_btn.clicked.connect(window.open_dialog)
        self.results_btn = QPushButton()
        self.results_btn.clicked.connect(window.add_results_dialog)
        buttons = QHBoxLayout()
        buttons.addWidget(self.open_btn)
        buttons.addWidget(self.new_btn)
        buttons.addWidget(self.results_btn)
        buttons.addStretch(1)
        outer.addWidget(self.title)
        outer.addWidget(self.subtitle)
        outer.addSpacing(16)
        outer.addLayout(buttons)
        outer.addSpacing(28)

        columns = QHBoxLayout()
        columns.setSpacing(24)
        left = QVBoxLayout()
        self.recent_title = QLabel(objectName="sectionTitle")
        self.recent = QListWidget(objectName="recentList")
        self.recent.setItemDelegate(RecentDelegate(self))
        self.recent.setMouseTracking(True)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent.setContextMenuPolicy(Qt.CustomContextMenu)
        self.recent.customContextMenuRequested.connect(self._menu)
        self.recent.itemActivated.connect(lambda item: window.open_path(item.data(Qt.UserRole)))
        self.no_recent = QLabel(objectName="emptyHint")
        left.addWidget(self.recent_title)
        left.addWidget(self.recent, 1)
        left.addWidget(self.no_recent)
        left.addStretch(0)
        columns.addLayout(left, 1)

        side = QWidget()
        side.setMaximumWidth(SIDE_WIDTH)
        right = QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        self.demos_title = QLabel(objectName="sectionTitle")
        self.demos = QGridLayout()
        self.demos.setSpacing(8)
        self.more_demos = QPushButton(objectName="linkButton")  # the full list: Arquivo › Demos
        self.more_demos.setFlat(True)
        self.more_demos.clicked.connect(self._all_demos)
        self.engine_title = QLabel(objectName="sectionTitle")
        self.engine_card = QFrame(objectName="startCard")
        el = QHBoxLayout(self.engine_card)
        el.setContentsMargins(14, 12, 14, 12)
        self.engine_icon = QLabel()
        self.engine_name = QLabel()
        self.engine_name.setWordWrap(True)
        self.engine_btn = QPushButton()
        self.engine_btn.clicked.connect(lambda: window.commands.action("simulation.engine").trigger())
        el.addWidget(self.engine_icon)
        el.addWidget(self.engine_name, 1)
        el.addWidget(self.engine_btn)
        right.addWidget(self.demos_title)
        right.addLayout(self.demos)
        right.addSpacing(20)
        right.addWidget(self.engine_title)
        right.addWidget(self.engine_card)
        right.addStretch(1)
        columns.addWidget(side, 1)
        outer.addLayout(columns, 1)
        self.retranslate()

    # ---- recent files and pins

    def pinned(self) -> list[str]:
        return list(self.window_.prefs.get(pref.PINNED_FILES))

    def toggle_pin(self, path: str) -> None:
        self.window_.workspace.toggle_pin(self.window_.prefs, path)  # every start page refreshes

    def files(self) -> list[tuple[str, bool]]:
        pins = [p for p in self.pinned() if Path(p).exists()]
        rest = [p for p in self.window_.recent_files() if p not in pins and Path(p).exists()]
        return [(p, True) for p in pins] + [(p, False) for p in rest]

    def refresh(self) -> None:
        self.recent.clear()
        for path, pinned in self.files():
            item = QListWidgetItem(Path(path).name)
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setData(Qt.ItemDataRole.UserRole + 1, pinned)
            item.setToolTip(path)
            self.recent.addItem(item)
        has = self.recent.count() > 0
        self.recent.setVisible(has)
        self.no_recent.setVisible(not has)
        self._fill_demos()
        engine = self.window_.svc.settings.default_engine()
        self.engine_name.setText(engine.name if engine else tr("status.noEngine"))
        self.engine_btn.setText(tr("start.engine.configure") if engine else tr("start.engine.add"))

    def _menu(self, pos) -> None:
        item = self.recent.itemAt(pos)
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction(tr("toolbar.open"), lambda: self.window_.open_path(path))
        menu.addAction(tr("start.unpin") if item.data(Qt.ItemDataRole.UserRole + 1) else tr("start.pin"),
                       lambda: self.toggle_pin(path))
        menu.addAction(tr("doc.reveal"), lambda: reveal_in_folder(Path(path)))
        menu.addAction(tr("doc.copyPath"), lambda: QApplication.clipboard().setText(path))
        menu.addSeparator()
        menu.addAction(tr("start.removeRecent"), lambda: self.window_.forget_recent(path))
        menu.exec(self.recent.viewport().mapToGlobal(pos))

    # ---- demos

    def _fill_demos(self) -> None:
        """One card per demo folder (its models in a menu when there are several)."""
        from ...core import demos

        while self.demos.count():
            w = self.demos.takeAt(0).widget()
            if w is not None and w is not self.more_demos:
                w.deleteLater()
        groups = [(group or files[0].stem, files) for group, files in demos.list_demos() if files]
        for n, (name, files) in enumerate(groups[:MAX_DEMOS]):
            card = QToolButton(objectName="demoCard")
            card.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            card.setIcon(icons.icon("demos", "accent"))
            card.setIconSize(QSize(18, 18))
            card.setText(card.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, SIDE_WIDTH // DEMO_COLUMNS - 60))
            card.setToolTip("\n".join(str(p) for p in files))
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            if len(files) == 1:
                card.clicked.connect(lambda _c=False, p=files[0]: self.window_.open_path(p))
            else:
                card.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                menu = QMenu(card)
                for p in files:
                    menu.addAction(p.name, lambda p=p: self.window_.open_path(p))
                card.setMenu(menu)
            self.demos.addWidget(card, n // DEMO_COLUMNS, n % DEMO_COLUMNS)
        self.demos_title.setVisible(bool(groups))
        self.more_demos.setVisible(len(groups) > MAX_DEMOS)
        if len(groups) > MAX_DEMOS:
            self.demos.addWidget(self.more_demos, (MAX_DEMOS + 1) // DEMO_COLUMNS, 0, 1, DEMO_COLUMNS)

    def _all_demos(self) -> None:
        menu = self.window_.demos_menu
        menu.exec(self.more_demos.mapToGlobal(self.more_demos.rect().bottomLeft()))

    # ---- language and theme

    def retranslate(self) -> None:
        self.title.setText(tr("start.title"))
        self.subtitle.setText(tr("start.subtitle"))
        self.open_btn.setText(tr("app.openButton"))
        self.new_btn.setText(tr("menu.newModel").replace("&", ""))
        self.results_btn.setText(tr("start.addResults"))
        self.recent_title.setText(tr("start.recent"))
        self.no_recent.setText(tr("start.noRecent"))
        self.demos_title.setText(tr("menu.demos").replace("&", ""))
        self.more_demos.setText(tr("start.allDemos"))
        self.engine_title.setText(tr("start.engine"))
        self.apply_theme()
        self.refresh()

    def apply_theme(self) -> None:
        self.engine_icon.setPixmap(icons.icon("engine", "muted").pixmap(20, 20))

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        self.refresh()
        super().showEvent(e)
