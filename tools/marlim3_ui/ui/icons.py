"""Icons: the Lucide line set for actions and states, the in-house set for the model's domain.

**Lucide** (``resources/icons/lucide``, ISC licence, see ``LICENSE`` there) draws every
action and state: code asks for a *semantic* name (``icon("run")``, ``icon("warning")``),
``SEMANTIC`` maps it to a Lucide file, and no text glyph (▶ ■ ⚠ ✕ …) stands in for an
icon anywhere. The strokes use ``currentColor``; ``SvgIconEngine`` renders them at the
size asked for times the screen's pixel ratio, so they stay sharp at 125–200 %, and it
reads the colours when it paints: a colour given as a token role (``"muted"``,
``"success"``) follows theme switches without rebuilding the icon.

**In-house** SVGs (``resources/icons/ui``: the model tree's categories and the
equipment) are drawn in one ink colour (``#323334``) with white knock-outs. The ink
becomes the token colour and the knock-outs the background behind the icon.
"""

from __future__ import annotations

from functools import cache, lru_cache

from PySide6.QtCore import QByteArray, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..resources import ICONS
from .theme import tokens

UI_ICONS = ICONS / "ui"
LUCIDE = ICONS / "lucide"
INK = "#323334"
KNOCKOUT = "#ffffff"
SIZES = (16, 20, 24, 32, 48)

#: semantic name → Lucide file. Code uses the left side; swapping the set means editing this table.
SEMANTIC: dict[str, str] = {
    # actions
    "run": "play", "pause": "pause", "stop": "circle-stop", "close": "x", "remove": "x", "add": "plus", "more": "ellipsis",
    "menu": "chevron-down", "expand": "chevron-down", "collapse": "chevron-up", "collapsed": "chevron-right",
    "collapse-left": "chevron-left", "collapse-right": "chevron-right",
    "collapse-all": "list-chevrons-down-up", "up-level": "corner-left-up", "panes": "panels-top-left",
    "open-folder": "folder-open", "folder": "folder", "file": "file", "save": "save", "copy": "copy",
    "pin": "pin", "unpin": "pin-off", "drop": "upload",
    "command": "command", "object": "braces", "array": "brackets", "field": "type",
    "refresh": "refresh-cw", "search": "search", "filter": "funnel", "download": "download", "image": "image",
    "external": "external-link", "undo": "undo-2", "redo": "redo-2", "link": "link-2", "check": "check",
    "table": "table", "settings": "settings", "reset": "rotate-ccw",
    # chart toolbar (ui/plot_toolbar.py)
    "crosshair": "crosshair", "markers": "chart-scatter", "copy-data": "clipboard-copy",
    # commands (app/commands.py)
    "reopen": "history", "new-window": "app-window", "new-model": "file-plus", "add-equipment": "circle-plus",
    "network": "network", "continue-run": "step-forward", "measured": "gauge",
    "compare-models": "file-diff", "swap": "arrow-up-down", "save-as": "file-down", "save-all": "save-all",
    "reload": "rotate-ccw", "move-window": "square-arrow-out-up-right", "quit": "log-out",
    "sort": "arrow-down-a-z", "theme-system": "sun-moon", "theme-dark": "moon", "theme-light": "sun", "contrast": "sun-moon",
    "language": "languages", "explorer": "panel-left", "inspector": "panel-right",
    "bottom-panel": "panel-bottom", "restore-session": "layers", "full-screen": "maximize", "fit": "maximize",
    "updates": "refresh-cw",
    "back": "arrow-left", "next": "chevron-right", "previous": "chevron-left", "check-model": "list-checks",
    "add-to-batch": "list-plus", "tplppl": "file-output",
    "reveal": "folder-search", "engine": "cpu", "stop-all": "octagon-x", "logs": "scroll-text",
    "diagnostics": "clipboard-copy", "about": "circle-help", "close-others": "copy-x",
    "close-right": "arrow-right-to-line", "demos": "boxes",
    # pages
    "home": "house", "simulation": "list-video", "results": "chart-line", "tools": "wrench",
    "preferences": "sliders-horizontal", "generator": "copy", "multi": "chart-lines", "regime": "clock", "fluid": "droplet",
    "library": "library", "thermometer": "thermometer", "waves": "waves", "snowflake": "snowflake", "units": "ruler",
    # messages
    "error": "circle-x", "warning": "triangle-alert", "info": "info", "success": "circle-check",
    "unsaved": "dot",
    # run states (core.results.DISPLAY)
    "queued": "clock", "preparing": "loader-circle", "running": "circle-play", "stopping": "circle-stop",
    "failed": "circle-x", "completed": "circle-check", "cancelled": "circle-stop", "absent": "circle-dashed",
    "empty": "circle-dashed", "results-only": "file-chart-column", "pending": "circle-dashed",
    "unreconciled": "triangle-alert",
}

#: colour role of each message kind (``Banner``, ``IconLabel``, status cells)
KIND_ROLE = {"error": "error", "warning": "warning", "info": "info", "success": "success", "neutral": "neutral"}


def names() -> list[str]:
    """The in-house icons."""
    return sorted(p.stem for p in UI_ICONS.glob("*.svg"))


def lucide_names() -> list[str]:
    return sorted(p.stem for p in LUCIDE.glob("*.svg"))


def is_semantic(name: str) -> bool:
    return name in SEMANTIC


def colour(value: str | None, default: str = "text") -> str:
    """``value`` as ``#rrggbb``: a token role (``"muted"``) is looked up in the current theme."""
    value = value or default
    return value if value.startswith("#") else getattr(tokens(), value)


# ---- Lucide: SVG icon engine ---------------------------------------------------------------------

@cache
def _lucide_source(file: str) -> str:
    return (LUCIDE / f"{file}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=1024)
def _render(file: str, color: str, size: int, scale: float, filled: bool) -> QPixmap:
    svg = _lucide_source(file).replace("currentColor", color)
    if filled:
        svg = svg.replace('fill="none"', f'fill="{color}"', 1)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    side = max(1, round(size * scale))
    pm = QPixmap(side, side)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    pm.setDevicePixelRatio(scale)
    return pm


class SvgIconEngine(QIconEngine):
    """A Lucide icon drawn on demand: ``color`` normally, ``active`` when checked, hovered or selected,
    the theme's ``disabled`` colour when disabled. Colours are token roles or ``#rrggbb``."""

    def __init__(self, file: str, color: str = "text", active: str | None = None, filled: bool = False):
        super().__init__()
        self.file, self.color, self.active, self.filled = file, color, active, filled

    def _colour_for(self, mode, state) -> str:
        if mode == QIcon.Mode.Disabled:
            return tokens().disabled
        if self.active and (state == QIcon.State.On or mode in (QIcon.Mode.Active, QIcon.Mode.Selected)):
            return colour(self.active)
        return colour(self.color)

    def scaledPixmap(self, size: QSize, mode, state, scale: float) -> QPixmap:  # noqa: N802 - Qt API
        side = min(size.width(), size.height())
        return _render(self.file, self._colour_for(mode, state), side, max(1.0, float(scale)), self.filled)

    def pixmap(self, size: QSize, mode, state) -> QPixmap:
        app = QGuiApplication.instance()
        scale = app.devicePixelRatio() if app is not None else 1.0
        return self.scaledPixmap(size, mode, state, scale)

    def paint(self, painter: QPainter, rect: QRect, mode, state) -> None:
        scale = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        side = min(rect.width(), rect.height())
        pm = self.scaledPixmap(QSize(side, side), mode, state, scale)
        x = rect.x() + (rect.width() - side) // 2
        y = rect.y() + (rect.height() - side) // 2
        painter.drawPixmap(QRect(x, y, side, side), pm)

    def availableSizes(self, mode=QIcon.Mode.Normal, state=QIcon.State.Off) -> list[QSize]:  # noqa: N802 - Qt API
        return [QSize(s, s) for s in SIZES]

    def clone(self) -> SvgIconEngine:
        return SvgIconEngine(self.file, self.color, self.active, self.filled)

    def key(self) -> str:
        return "marlim3-svg"


def lucide_icon(name: str, color: str = "text", active: str | None = None, filled: bool = False) -> QIcon:
    """The Lucide icon for semantic ``name`` (see ``SEMANTIC``)."""
    return QIcon(SvgIconEngine(SEMANTIC[name], color, active, filled))


# ---- in-house SVGs -------------------------------------------------------------------------------

@cache
def _source(name: str) -> str:
    return (UI_ICONS / f"{name}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=512)
def pixmap(name: str, size: int, color: str, knockout: str) -> QPixmap:
    svg = _source(name).replace(INK, color).replace(KNOCKOUT, knockout).replace(KNOCKOUT.upper(), knockout)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pm


def icon(name: str, color: str | None = None, active: str | None = None, knockout: str | None = None,
         filled: bool = False) -> QIcon:
    """A themed icon. A semantic name (``"run"``) gives the Lucide icon, rendered on demand with colours read
    at paint time (``color`` defaults to the ``text`` role); an in-house name is recoloured now: ``color``
    normally (``muted`` by default), ``active`` when checked/selected, ``disabled`` when disabled."""
    if name in SEMANTIC:
        return lucide_icon(name, color or "text", active, filled)
    t = tokens()
    color = colour(color, "muted")
    active = colour(active, "text")
    knockout = colour(knockout, "bg")
    ico = QIcon()
    for s in SIZES:
        ico.addPixmap(pixmap(name, s, color, knockout), QIcon.Mode.Normal, QIcon.State.Off)
        ico.addPixmap(pixmap(name, s, active, knockout), QIcon.Mode.Normal, QIcon.State.On)
        ico.addPixmap(pixmap(name, s, active, knockout), QIcon.Mode.Active, QIcon.State.Off)
        ico.addPixmap(pixmap(name, s, active, knockout), QIcon.Mode.Active, QIcon.State.On)
        ico.addPixmap(pixmap(name, s, active, knockout), QIcon.Mode.Selected, QIcon.State.Off)
        ico.addPixmap(pixmap(name, s, t.disabled, knockout), QIcon.Mode.Disabled, QIcon.State.Off)
    return ico


def status_icon(kind: str) -> QIcon:
    """The icon of a message kind (``error``, ``warning``, ``info``, ``success``) in its status colour."""
    name = kind if kind in ("error", "warning", "info", "success") else "info"
    return icon(name, KIND_ROLE.get(kind, "neutral"))


def icon_size(px: int = 20) -> QSize:
    return QSize(px, px)
