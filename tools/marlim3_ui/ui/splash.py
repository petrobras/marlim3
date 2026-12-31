"""The splash screen shown while the interface starts: what Ajuda › Sobre says, and what is being done.

It is shown before the heavy modules are imported (charts, the model tabs), so it appears at once even on a
slow disk; ``step`` names what is being done (opening the models of the last session), and ``finish`` hides it
once the window and the first model are on screen. It paints itself: the theme is not applied yet.

Qt's splash screen (6.12) waits up to a second when it is shown, for its window to appear; Qt makes the window
appear only after that wait, so the wait always ran its full second. ``Splash`` skips it: ``show()`` returns at
once and the first ``step`` paints the screen.
"""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen, QWidget

from ..core.i18n import tr
from .design.tokens import LIGHT_TOKENS

WIDTH, HEIGHT = 520, 250
T = LIGHT_TOKENS  # the theme is not applied yet: the light set, whatever the preference


def about_parts() -> tuple[str, str, str]:
    """(marker of a development version or "", versions, description): Ajuda › Sobre and the splash screen
    say the same."""
    from .. import __version__
    from ..app.identity import is_development
    from ..resources import marlim3_version

    dev = tr("about.development") if is_development() else ""
    return dev, tr("about.versions", ui=__version__, tools=marlim3_version()), tr("about.text")


def about_html() -> str:
    from ..resources import licenses_dir

    dev, versions, text = about_parts()
    folder = licenses_dir()
    where = "" if folder is None else (
        f'<br><a href="{QUrl.fromLocalFile(str(folder)).toString()}">{html.escape(tr("about.licenses.open"))}</a>')
    return (f"<b>Marlim 3</b>{f' ({dev})' if dev else ''}<br>{versions}<br>{text}"
            f"<br><br>{html.escape(tr('about.licenses'))}{where}")


def _pixmap() -> QPixmap:
    from ..resources import app_icon_path

    screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio() if screen is not None else 1.0
    pix = QPixmap(int(WIDTH * ratio), int(HEIGHT * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(QColor(T.surface))
    dev, versions, text = about_parts()
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.fillRect(QRectF(0, 0, WIDTH, 6), QColor(T.accent))
    p.setPen(QColor(T.border_strong))
    p.drawRect(QRectF(0.5, 0.5, WIDTH - 1, HEIGHT - 1))
    icon = QPixmap(str(app_icon_path()))
    if not icon.isNull():
        p.drawPixmap(QRectF(32, 40, 72, 72), icon, QRectF(icon.rect()))
    font = QFont(p.font())
    font.setPointSizeF(20)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor(T.text))
    p.drawText(QRectF(124, 40, WIDTH - 148, 40), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               "Marlim 3")
    font.setPointSizeF(10)
    font.setBold(False)
    p.setFont(font)
    p.setPen(QColor(T.muted))
    p.drawText(QRectF(124, 82, WIDTH - 148, 40), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
               versions + (f"\n{dev}" if dev else ""))
    p.setPen(QColor(T.text))
    p.drawText(QRectF(32, 132, WIDTH - 64, 60), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, text)
    p.end()
    return pix


class Splash(QSplashScreen):
    """The splash screen; ``step(text)`` shows what is being done, under the description."""

    def __init__(self) -> None:
        super().__init__(_pixmap(), Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("splash")
        self.showMessage(tr("splash.starting"))

    def step(self, text: str) -> None:
        self.showMessage(text)
        QGuiApplication.processEvents()  # painted now: the next step blocks the event loop

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.Show:
            # Not QSplashScreen's: it waits up to 1 s here for the window to be mapped, which Qt does only after
            # this event, so the wait always ran out and every start took a second longer.
            return QWidget.event(self, e)
        return super().event(e)

    def drawContents(self, painter: QPainter) -> None:  # noqa: N802 - Qt API
        painter.setPen(QColor(T.muted))
        painter.drawText(QRectF(32, HEIGHT - 44, WIDTH - 64, 28),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.message())
