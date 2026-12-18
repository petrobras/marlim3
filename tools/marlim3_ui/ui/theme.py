"""Qt styling from the design tokens (``design/tokens.py``): palette, stylesheet and style.

The theme is chosen as ``SYSTEM`` (the default: dark or light as the operating
system says, dark when it says nothing), ``DARK`` or ``LIGHT``. In ``SYSTEM`` mode a
change of the OS scheme re-applies the theme and emits ``notifier().changed``.

The density (``COMFORTABLE`` or ``COMPACT``) and the font size set the component
sizes (``metrics()``): controls 32 or 28 px tall and rows 28 or 24 px at the
default font, growing with it.

Layout follows one spacing scale (4 / 8 / 12 / 16 / 24 px, see ``SPACE``). Panels
are told apart by background tone (``bg`` behind, ``surface`` for panels,
``raised`` for cards), with hairline separators only where content meets.
Every focusable control shows an accent-coloured focus ring. When the operating
system asks for more contrast, the high-contrast token set of the theme is used.

Every colour used by the widgets and plots comes from ``tokens()`` so a
theme switch restyles everything consistently. Status colours are always
paired with a symbol and text (never colour alone).

Contrast (WCAG 2.2 AA, checked by the tests): ``text``, ``muted`` and
``text_subtle`` reach 4.5:1 on every background; ``control_border`` reaches
3:1, so the edge of a field, combo box or checkbox stays visible. ``separator``
is only for decorative lines and ``disabled`` only for disabled items.

A styled combo box or spin box loses the arrows Qt draws, so ``apply()``
writes themed chevrons (SVG) to the user's cache folder and the stylesheet
points at them.

``apply()`` replaces the application stylesheet by clearing it first: Qt's own
replacement restyles each widget once per ancestor, which made a theme, font
or density change take seconds with models open.
"""

from __future__ import annotations

import logging
import os
import tempfile
from functools import cache
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from .design.tokens import (  # noqa: F401 - re-exported: the rest of the UI imports them from here
    COMFORTABLE, COMPACT, DARK, DARK_TOKENS, DENSITIES, LIGHT, LIGHT_TOKENS, MODES, RADIUS_L, RADIUS_M,
    RADIUS_S, SPACE, SYSTEM, TYPE_SCALE, Metrics, Tokens, density_name, metrics_for, tokens_for, type_points,
)

log = logging.getLogger(__name__)


class ThemeState(QObject):
    """The theme in force: one per application (``context().theme``), since it mirrors the
    application's stylesheet. ``changed`` fires after the theme was re-applied because the
    operating system's scheme changed."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.mode = SYSTEM  # the theme chosen: SYSTEM, DARK or LIGHT
        self.current: Tokens = DARK_TOKENS
        self.metrics: Metrics = metrics_for(19)
        self.watching_system = False
        self.applying = False  # scheme changes signalled while apply() runs are its own
        self.system_points: float | None = None
        self.points: float = BASE_POINTS
        self.app_style = None  # the AppStyle installed by apply()
        self.points_choice = None  # the font size asked for (0/None: the default)
        self.image_folder: Path | None = None
        self.high_contrast_choice = False  # Exibir › Alto contraste: on even when the OS does not ask


@cache
def _defaults() -> ThemeState:
    """Read-only defaults before a QApplication exists (nothing can be applied then)."""
    return ThemeState()


def state() -> ThemeState:
    """The application's theme state (``context().theme``), made on first use."""
    if QCoreApplication.instance() is None:
        return _defaults()
    from ..app.context import context

    ctx = context()
    if ctx.theme is None:
        ctx.theme = ThemeState(ctx)
    return ctx.theme


def notifier() -> ThemeState:
    """What emits ``changed`` when the OS scheme re-themes the application."""
    return state()


def tokens() -> Tokens:
    return state().current


def metrics() -> Metrics:
    """Component sizes for the current density and font size."""
    return state().metrics


def mode() -> str:
    """The theme chosen: ``SYSTEM``, ``DARK`` or ``LIGHT``."""
    return state().mode


def mode_name(value) -> str:
    """A valid mode for a stored value (``SYSTEM`` when missing or unknown)."""
    return value if value in MODES else SYSTEM


def system_scheme() -> str:
    """The operating system's colour scheme, ``DARK`` when it states none."""
    hints = QGuiApplication.styleHints()
    return LIGHT if hints is not None and hints.colorScheme() == Qt.ColorScheme.Light else DARK


def system_high_contrast() -> bool:
    """True when the operating system asks for more contrast (Qt 6.10+; False when it cannot tell)."""
    hints = QGuiApplication.styleHints()
    access = getattr(hints, "accessibility", None) if hints is not None else None
    if access is None:
        return False
    return bool(access().contrastPreference() == Qt.ContrastPreference.HighContrast)


def resolve(value) -> str:
    """The theme shown for mode ``value``: ``DARK`` or ``LIGHT``."""
    value = mode_name(value)
    return system_scheme() if value == SYSTEM else value


def _follow_system_scheme(app: QApplication, value: str) -> str:
    """The theme to show for mode ``value``. Native parts (the Windows 11 title bar…) follow an explicit
    choice; in SYSTEM mode the OS scheme is read, and its changes are watched."""
    st = state()
    hints = app.styleHints()
    if hints is not None and value == SYSTEM:
        hints.unsetColorScheme()  # an earlier explicit choice would hide the operating system's scheme
    shown = resolve(value)
    if hints is not None:
        if value != SYSTEM:
            hints.setColorScheme(Qt.ColorScheme.Light if shown == LIGHT else Qt.ColorScheme.Dark)
        if not st.watching_system:
            st.watching_system = True
            hints.colorSchemeChanged.connect(_system_scheme_changed)
            if hasattr(hints, "accessibility"):
                hints.accessibility().contrastPreferenceChanged.connect(_system_scheme_changed)
    return shown


def _system_scheme_changed(_scheme=None) -> None:
    app = QApplication.instance()
    if app is None:
        return
    st = state()
    same_scheme = st.mode != SYSTEM or resolve(SYSTEM) == st.current.name
    wanted = st.high_contrast_choice or system_high_contrast()
    if st.applying or (same_scheme and wanted == st.current.high_contrast):
        return
    apply(app, st.mode, st.points_choice, st.metrics.density)
    log.info("the system colour scheme or contrast changed; theme %s%s", st.current.name,
             " (high contrast)" if st.current.high_contrast else "")
    from .live import broadcast_theme

    broadcast_theme()
    st.changed.emit()


def _palette(t: Tokens) -> QPalette:
    p = QPalette()
    c = QColor
    p.setColor(QPalette.ColorRole.Window, c(t.bg))
    p.setColor(QPalette.ColorRole.WindowText, c(t.text))
    p.setColor(QPalette.ColorRole.Base, c(t.surface))
    p.setColor(QPalette.ColorRole.AlternateBase, c(t.raised))
    p.setColor(QPalette.ColorRole.ToolTipBase, c(t.raised))
    p.setColor(QPalette.ColorRole.ToolTipText, c(t.text))
    p.setColor(QPalette.ColorRole.PlaceholderText, c(t.text_subtle))
    p.setColor(QPalette.ColorRole.Text, c(t.text))
    p.setColor(QPalette.ColorRole.Button, c(t.raised))
    p.setColor(QPalette.ColorRole.ButtonText, c(t.text))
    p.setColor(QPalette.ColorRole.BrightText, c(t.error))
    p.setColor(QPalette.ColorRole.Highlight, c(t.selection))
    p.setColor(QPalette.ColorRole.HighlightedText, c(t.text))
    p.setColor(QPalette.ColorRole.Link, c(t.accent))
    p.setColor(QPalette.ColorRole.Mid, c(t.separator))
    p.setColor(QPalette.ColorRole.Dark, c(t.sunken))
    p.setColor(QPalette.ColorRole.Light, c(t.border_strong))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c(t.disabled))
    return p


BASE_POINTS = 9.5  # stylesheet pixel sizes are designed for this size
MIN_SYSTEM_POINTS = 9.5  # a smaller system font is raised to this
DEFAULT_EXTRA = 2.0  # the default interface font is 2 points above the system one
FONT_MIN, FONT_MAX = 8, 24
FONT_SIZES = (8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 22, 24)


def _px(n: int) -> int:
    """Pixel sizes in the stylesheet follow the chosen font size."""
    return round(n * state().points / BASE_POINTS)


def type_font(role: str) -> str:
    """The stylesheet declarations of type role ``role`` (``caption``… ``display``), at the current size."""
    return f"font-size: {type_points(role, state().points)}pt; font-weight: {TYPE_SCALE[role][1]};"


def indicator_px() -> int:
    """Side of a checkbox or radio indicator: 16 px at the default font size, scaled with it."""
    return max(12, _px(13))


_CHEVRONS = {"down": "M4 6 L8 10 L12 6", "up": "M4 10 L8 6 L12 10"}


def chevron_svg(direction: str, color: str) -> str:
    """A 16 × 16 chevron (``up`` or ``down``) stroked in ``color``."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
        f'<path d="{_CHEVRONS[direction]}" fill="none" stroke="{color}" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def image_folder() -> Path:
    """Where the stylesheet's images are written: the user's cache folder, else a temporary one."""
    st = state()
    if st.image_folder is None or not st.image_folder.is_dir():
        cache = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        try:
            if not cache:
                raise OSError("no cache folder")
            folder = Path(cache) / "theme"
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            folder = Path(tempfile.mkdtemp(prefix="marlim3-ui-theme-"))
        st.image_folder = folder
    return st.image_folder


def _image(name: str, svg: str) -> str:
    """``svg`` saved as ``name`` in ``image_folder()`` (rewritten only when it differs); the path for url()."""
    path = image_folder() / name
    try:
        if not path.is_file() or path.read_text(encoding="utf-8") != svg:
            part = path.with_name(f"{path.name}.{os.getpid()}.part")
            part.write_text(svg, encoding="utf-8")
            os.replace(part, path)  # another instance never reads a half-written file
    except OSError as e:
        log.warning("could not write the theme image %s: %s", path, e)
    return path.as_posix()


def _arrows(t: Tokens) -> dict[str, str]:
    """Chevron images for combo and spin boxes: ``up``, ``down`` and their ``_off`` (disabled) versions."""
    images = {}
    for direction in _CHEVRONS:
        for key, color in ((direction, t.muted), (f"{direction}_off", t.disabled)):
            images[key] = _image(f"chevron-{direction}-{color.lstrip('#')}.svg", chevron_svg(direction, color))
    return images


def _status_chip_rules(t: Tokens) -> str:
    """The run-state chip: edge and text in the colour of its role (the icon carries the same colour)."""
    rules = [f"QFrame#statusChip {{ background: transparent; border: 1px solid {t.neutral}; border-radius: 11px; }}",
             f"QFrame#statusChip QLabel {{ color: {t.neutral}; font-weight: 600; }}"]
    for role in ("success", "warning", "error", "info"):
        c = t.status(role)
        rules.append(f'QFrame#statusChip[role="{role}"] {{ border-color: {c}; }}')
        rules.append(f'QFrame#statusChip[role="{role}"] QLabel {{ color: {c}; }}')
    return "\n".join(rules)


def _stylesheet(t: Tokens, arrows: dict[str, str]) -> str:
    a, m = arrows, state().metrics
    return _status_chip_rules(t) + f"""
QWidget {{ color: {t.text}; }}
QMainWindow, QDialog {{ background: {t.bg}; }}
QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.border_strong};
            padding: 6px 8px; border-radius: 6px; }}
QMenuBar {{ background: {t.bg}; border-bottom: 1px solid {t.separator}; padding: 2px 4px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 4px; background: transparent; }}
QMenuBar::item:selected {{ background: {t.raised}; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.border_strong}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::item:disabled {{ color: {t.disabled}; }}
QMenu::item:selected {{ background: {t.selection}; }}
QMenu::separator {{ height: 1px; background: {t.separator}; margin: 4px 6px; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t.muted}; padding: 8px 16px; border: none;
                border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; }}
QTabBar::tab:hover {{ color: {t.text}; }}

QPushButton, QToolButton {{ background: {t.raised}; border: 1px solid {t.border_strong};
    border-radius: 6px; padding: 5px 12px; }}
QPushButton {{ padding-top: 2px; padding-bottom: 2px; min-height: {m.inner(2)}px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t.accent}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t.sunken}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t.disabled}; border-color: {t.separator}; background: {t.surface}; }}
QPushButton:focus, QToolButton:focus {{ outline: none; border-color: {t.accent}; }}
QPushButton[role="primary"] {{ background: {t.accent}; color: {t.accent_text}; border-color: {t.accent}; font-weight: 600; }}
QPushButton[role="primary"]:disabled {{ background: {t.raised}; color: {t.disabled}; border-color: {t.separator}; }}
QPushButton[role="danger"] {{ color: {t.error}; }}
QPushButton[role="danger"]:hover {{ border-color: {t.error}; }}
QPushButton[role="danger"]:disabled, QPushButton[role="ghost"]:disabled {{ color: {t.disabled}; }}
QPushButton[role="ghost"] {{ background: transparent; border-color: transparent; color: {t.muted}; }}
QPushButton[role="ghost"]:hover {{ color: {t.text}; border-color: {t.border_strong}; }}
QToolButton[role="ghost"] {{ background: transparent; border: 1px solid transparent; padding: 2px 6px; color: {t.muted}; }}
QToolButton[role="ghost"]:hover {{ color: {t.text}; border-color: {t.border_strong}; }}
QToolButton[role="ghost"]:focus {{ border-color: {t.accent}; }}
QToolButton[role="ghost"]:disabled {{ color: {t.disabled}; border-color: transparent; background: transparent; }}

QLineEdit {{ background: {t.sunken}; border: 1px solid {t.control_border}; border-radius: 6px; padding: 2px 8px;
             min-height: {m.inner(2)}px;
             selection-background-color: {t.selection}; }}
QLineEdit:focus {{ border-color: {t.accent}; }}
QLineEdit:disabled {{ color: {t.disabled}; border-color: {t.separator}; background: {t.surface}; }}

QComboBox, QAbstractSpinBox {{ background: {t.sunken}; border: 1px solid {t.control_border}; border-radius: 6px;
    padding: 2px 8px; min-height: {m.inner(2)}px; selection-background-color: {t.selection}; }}
QComboBox:hover, QAbstractSpinBox:hover {{ border-color: {t.muted}; }}
QComboBox:focus, QComboBox:on, QAbstractSpinBox:focus {{ border-color: {t.accent}; }}
QComboBox:disabled, QAbstractSpinBox:disabled {{ color: {t.disabled}; border-color: {t.separator}; background: {t.surface}; }}
QComboBox {{ padding-right: 0; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; border: none;
    width: {_px(20)}px; }}
QComboBox::down-arrow {{ image: url("{a['down']}"); width: {_px(13)}px; height: {_px(13)}px; }}
QComboBox::down-arrow:on {{ image: url("{a['up']}"); }}
QComboBox::down-arrow:disabled {{ image: url("{a['down_off']}"); }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.border_strong}; padding: 4px;
    selection-background-color: {t.selection}; selection-color: {t.text}; outline: 0; }}
QComboBox QLineEdit, QAbstractSpinBox QLineEdit {{ background: transparent; border: none; padding: 0; border-radius: 0; }}
QAbstractSpinBox {{ padding-right: 0; max-height: {m.inner(2)}px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ background: transparent; border: none;
    width: {_px(18)}px; }}
QAbstractSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; }}
QAbstractSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {t.raised}; }}
QAbstractSpinBox::up-arrow {{ image: url("{a['up']}"); width: {_px(11)}px; height: {_px(11)}px; }}
QAbstractSpinBox::down-arrow {{ image: url("{a['down']}"); width: {_px(11)}px; height: {_px(11)}px; }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{ image: url("{a['up_off']}"); }}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{ image: url("{a['down_off']}"); }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.disabled}; }}

QTreeView, QTableView, QListView {{ background: {t.surface}; alternate-background-color: {t.raised};
    border: 1px solid transparent; border-radius: 4px; selection-background-color: {t.selection};
    selection-color: {t.text}; gridline-color: {t.separator}; outline: 0; }}
QTreeView:focus, QTableView:focus, QListView:focus {{ border-color: {t.accent}; }}
QTreeView::item, QListView::item {{ padding: 0 2px; min-height: {m.row}px; }}
QTreeView::item:hover {{ background: {t.raised}; }}
QTableView QLineEdit {{ border-radius: 0; padding: 2px 4px; }}
QHeaderView::section {{ background: {t.raised}; color: {t.muted}; border: none;
    border-right: 1px solid {t.separator}; border-bottom: 1px solid {t.separator}; padding: 5px 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t.raised}; border: none; border-bottom: 1px solid {t.separator}; }}

QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t.border_strong}; border-radius: 4px; min-height: 28px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {t.border_strong}; border-radius: 4px; min-width: 28px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {t.control_border}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QPlainTextEdit, QTextEdit {{ background: {t.sunken}; border: 1px solid {t.control_border}; border-radius: 6px;
    padding: 4px; selection-background-color: {t.selection}; selection-color: {t.text}; }}
QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {t.accent}; }}
QPlainTextEdit:disabled, QTextEdit:disabled {{ color: {t.disabled}; border-color: {t.separator}; }}

QGroupBox {{ background: transparent; border: 1px solid {t.separator}; border-radius: 8px;
    margin-top: {_px(10)}px; padding: {_px(8)}px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 4px;
    color: {t.muted}; }}
QGroupBox:disabled {{ color: {t.disabled}; }}

QSlider {{ background: transparent; min-height: {m.inner(0)}px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t.border_strong}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.text}; border: 2px solid {t.accent}; width: 10px; height: 10px;
    margin: -6px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: {t.accent}; }}
QSlider::groove:vertical {{ width: 4px; background: {t.border_strong}; border-radius: 2px; }}
QSlider::handle:vertical {{ background: {t.text}; border: 2px solid {t.accent}; width: 10px; height: 10px;
    margin: 0 -6px; border-radius: 7px; }}
QSlider::sub-page:disabled, QSlider::handle:disabled {{ background: {t.disabled}; border-color: {t.disabled}; }}

QProgressBar {{ background: {t.sunken}; border: 1px solid {t.separator}; border-radius: 4px; text-align: center;
    min-height: 6px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}

QScrollArea, QStackedWidget {{ background: transparent; border: none; }}
QGraphicsView {{ background: transparent; border: none; }}

QFrame#toast {{ background: {t.raised}; border: 1px solid {t.border_strong}; border-radius: 8px; }}
QFrame#chartToolbar {{ background: {t.raised}; border: 1px solid {t.separator}; border-radius: 6px; }}
QFrame#chartToolbar QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px;
    padding: 2px; }}
QFrame#chartToolbar QToolButton:hover {{ background: {t.surface}; border-color: {t.border_strong}; }}
QFrame#chartToolbar QToolButton:checked {{ background: {t.selection}; border-color: {t.accent}; }}
QFrame#chartToolbar QToolButton:focus {{ border-color: {t.accent}; }}
QToolButton#breadcrumbLink {{ background: transparent; border: none; color: {t.muted}; padding: 2px 4px;
    border-radius: 4px; }}
QToolButton#breadcrumbLink:hover {{ color: {t.text}; background: {t.raised}; }}
QToolButton#breadcrumbLink:focus {{ color: {t.text}; border: 1px solid {t.accent}; }}
QLabel#breadcrumbCurrent {{ color: {t.text}; padding: 2px 4px; }}

QSplitter::handle {{ background: {t.bg}; }}
QSplitter::handle:hover {{ background: {t.accent}; }}

QFrame#panel {{ background: {t.surface}; border: none; border-radius: 8px; }}
QFrame#panelHeader {{ background: transparent; border: none; border-bottom: 1px solid {t.separator};
                      border-top-left-radius: 8px; border-top-right-radius: 8px; }}
QFrame#panelInline {{ background: transparent; border: none; }}
QLabel#panelTitle {{ color: {t.muted}; {type_font("strong")} }}
QToolButton#paneReveal {{ background: {t.raised}; border: 1px solid {t.border_strong}; border-radius: 11px;
                          padding: 0; }}
QToolButton#paneReveal:hover {{ background: {t.accent}; border-color: {t.accent}; }}
QToolButton#paneReveal:focus {{ border: 2px solid {t.accent}; }}
QLabel#caption {{ color: {t.muted}; {type_font("caption")} }}
QFrame#helpCard {{ background: {t.raised}; border: none; border-radius: 8px; }}
QLabel#helpLabel {{ color: {t.muted}; }}
QLabel#muted {{ color: {t.muted}; }}
QLabel#docPath {{ color: {t.muted}; }}
QLabel#unsaved {{ color: {t.warning}; font-weight: 600; }}
QTextBrowser {{ background: transparent; border: none; }}
QFrame#banner {{ border-radius: 8px; border: 1px solid {t.border_strong}; background: {t.raised}; }}
QFrame#banner[kind="error"] {{ border-color: {t.error}; }}
QFrame#banner[kind="warning"] {{ border-color: {t.warning}; }}
QFrame#banner[kind="info"] {{ border-color: {t.info}; }}
QFrame#banner[kind="success"] {{ border-color: {t.success}; }}
QLabel#emptyTitle {{ color: {t.text}; {type_font("heading")} }}
QLabel#emptyHint {{ color: {t.muted}; }}
QLabel#errorSummary {{ color: {t.error}; {type_font("title")} }}

/* Application shell: activity bar, command bar, document tabs and view switcher, start page */
QFrame#activityBar {{ background: {t.sunken}; border: none; border-right: 1px solid {t.separator}; }}
QToolButton#activity {{ background: transparent; border: none; border-left: 2px solid transparent;
    border-radius: 0; padding: 0; }}
QToolButton#activity:hover {{ background: {t.surface}; }}
QToolButton#activity:checked {{ border-left: 2px solid {t.accent}; background: {t.bg}; }}
QToolButton#activity:focus {{ background: {t.surface}; }}
QToolBar#commandBar {{ background: {t.bg}; border: none; border-bottom: 1px solid {t.separator};
    padding: 4px 8px; spacing: 4px; }}
QToolBar#commandBar::separator {{ background: {t.separator}; width: 1px; margin: 4px 8px; }}
QToolBar#commandBar QToolButton {{ background: transparent; border: 1px solid transparent; padding: 4px 10px; }}
QToolBar#commandBar QToolButton:hover {{ background: {t.raised}; border-color: {t.separator}; }}
QToolBar#commandBar QToolButton:disabled {{ background: transparent; border-color: transparent; }}
QToolButton[split="true"] {{ padding-right: 22px; }}
QToolButton[split="true"]::menu-button {{ border: none; border-left: 1px solid {t.separator}; width: 18px; }}
QToolButton#runButton {{ font-weight: 600; }}
QToolButton#stopButton {{ color: {t.error}; }}
QStatusBar {{ background: {t.sunken}; border-top: 1px solid {t.separator}; color: {t.muted}; }}
QStatusBar QLabel {{ padding: 0 8px; }}
QStatusBar::item {{ border: none; }}

QTabWidget#documentTabs > QTabBar {{ background: {t.sunken}; }}
QTabWidget#documentTabs > QTabBar::tab {{ background: {t.sunken}; color: {t.muted}; font-weight: 500;
    padding: 8px 8px 8px 16px; border: none; border-right: 1px solid {t.separator};
    border-top: 2px solid transparent; min-width: 80px; max-width: 260px; }}
QTabWidget#documentTabs > QTabBar::tab:selected {{ background: {t.bg}; color: {t.text};
    border-top: 2px solid {t.accent}; }}
QTabWidget#documentTabs > QTabBar::tab:hover:!selected {{ background: {t.surface}; color: {t.text}; }}

QToolButton#tabClose {{ background: transparent; border: none; border-radius: 4px; color: {t.text_subtle};
    padding: 0; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; }}
QToolButton#tabClose:hover {{ background: {t.raised}; color: {t.text}; }}
QWidget#viewBar, QWidget#viewCorner {{ background: {t.sunken}; }}
QToolBar#commandBar QToolButton#modeButton {{ background: {t.surface}; color: {t.text};
    border: 1px solid {t.separator}; border-radius: 6px; padding: 2px 18px 2px 8px; font-weight: 600; }}
QToolBar#commandBar QToolButton#modeButton:hover,
QToolBar#commandBar QToolButton#modeButton:focus {{ border-color: {t.accent}; }}
QToolBar#commandBar QToolButton#modeButton:disabled {{ color: {t.muted}; font-weight: normal; }}
QToolBar#commandBar QToolButton#modeButton::menu-indicator {{ subcontrol-position: right center;
    subcontrol-origin: padding; right: 5px; }}
QToolButton#segment {{ background: {t.surface}; color: {t.muted}; border: 1px solid {t.separator};
    border-radius: 0; padding: 3px 12px; font-weight: 600; }}
QToolButton#segment[position="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QToolButton#segment[position="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px;
    border-left: none; }}
QToolButton#segment[position="middle"] {{ border-left: none; }}
QToolButton#segment[position="only"] {{ border-radius: 6px; }}
QToolButton#segment:hover {{ color: {t.text}; }}
QToolButton#segment:focus, QToolButton#panelToggle:focus {{ border-color: {t.accent}; }}
QToolButton#activity:focus {{ border-left: 2px solid {t.accent}; }}
QToolButton#segment:checked {{ background: {t.selection}; color: {t.text}; border-color: {t.accent}; }}

QToolButton#panelToggle {{ background: transparent; color: {t.text_subtle}; border: 1px solid transparent;
    border-radius: 6px; padding: 4px 8px; font-weight: 600; }}
QToolButton#panelToggle:hover {{ color: {t.text}; background: {t.raised}; }}
QToolButton#panelToggle:checked {{ color: {t.text}; }}
QFrame#bottomPanel {{ background: {t.surface}; border-top: 1px solid {t.separator}; }}
QTabWidget#bottomTabs > QTabBar::tab {{ padding: 8px 16px; font-weight: 600; }}
QToolButton#statusButton {{ background: transparent; border: none; color: {t.muted}; padding: 0 8px; }}
QToolButton#statusButton:hover {{ color: {t.text}; background: {t.raised}; }}
QFrame#palette {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 10px; }}
QListWidget#paletteList {{ background: transparent; border: none; }}
QScrollArea#panelScroll, QScrollArea#panelScroll > QWidget > QWidget {{ background: transparent; }}
QToolButton#chip {{ background: {t.raised}; border: 1px solid {t.separator}; border-radius: 11px;
    padding: 2px 6px 2px 10px; color: {t.text}; }}
QToolButton#chip:hover {{ border-color: {t.border_strong}; }}
QToolButton#multiSelect {{ background: transparent; border: 1px solid {t.control_border}; border-radius: 6px;
    padding: 3px 10px; color: {t.text}; }}
QToolButton#multiSelect::menu-indicator {{ image: none; width: 0; }}
QToolButton#multiSelect:hover {{ border-color: {t.accent}; }}
QFrame#startCard {{ background: {t.surface}; border: 1px solid {t.separator}; border-radius: 8px; }}
QToolButton#demoCard {{ background: {t.surface}; border: 1px solid {t.separator}; border-radius: 8px;
    padding: 10px 12px; text-align: left; color: {t.text}; }}
QToolButton#demoCard:hover {{ border-color: {t.accent}; }}
QToolButton#demoCard::menu-indicator {{ image: none; width: 0; }}
QPushButton#linkButton {{ background: transparent; border: none; color: {t.accent}; text-align: left; padding: 4px 0; }}
QPushButton#linkButton:hover {{ text-decoration: underline; }}
QFrame#drawer {{ background: {t.bg}; }}
QFrame#activityPopover {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 8px; }}

QListWidget#toolsNav {{ background: transparent; border: 1px solid transparent; }}
QListWidget#toolsNav::item {{ padding: 8px 12px; border-radius: 6px; color: {t.muted}; }}
QListWidget#toolsNav::item:hover {{ background: {t.raised}; color: {t.text}; }}
QListWidget#toolsNav::item:selected {{ background: {t.selection}; color: {t.text}; }}

QLabel#startTitle {{ color: {t.text}; {type_font("display")} }}
QLabel#sectionTitle {{ color: {t.muted}; {type_font("strong")} }}
QLabel#fieldError {{ color: {t.error}; }}
QWidget#findBar {{ background: {t.surface}; border-bottom: 1px solid {t.separator}; }}
QFrame#settingsCard {{ background: {t.surface}; border: 1px solid {t.separator}; border-radius: 8px; }}
QFrame#engineCard {{ background: {t.bg}; border: 1px solid {t.separator}; border-radius: 6px; }}
QLineEdit[invalid="true"] {{ border-color: {t.error}; }}
QToolButton#toolCard {{ background: {t.surface}; border: 1px solid {t.separator}; border-radius: 8px;
    padding: 0; }}
QLabel#cardTitle {{ color: {t.text}; {type_font("strong")} }}
QToolButton#toolCard:hover {{ border-color: {t.accent}; }}
QListWidget#recentList {{ background: transparent; }}
QListWidget#recentList::item {{ padding: 8px; border-radius: 6px; }}
QListWidget#recentList::item:hover {{ background: {t.raised}; }}
"""


def font_points(choice=None) -> float:
    """Size used for ``choice`` (points; 0/None = the system size, at least 9.5)."""
    try:
        chosen = float(choice or 0)
    except (TypeError, ValueError):
        chosen = 0
    if chosen > 0:
        return max(FONT_MIN, min(FONT_MAX, chosen))
    return default_points()


def default_points() -> float:
    """The default size: the system font (at least 9.5 pt) plus 2 points."""
    return max(MIN_SYSTEM_POINTS, state().system_points or MIN_SYSTEM_POINTS) + DEFAULT_EXTRA


def apply(app: QApplication, name: str = SYSTEM, font_size=None, density=None,
          high_contrast: bool | None = None) -> Tokens:
    """Theme mode (``SYSTEM``, ``DARK`` or ``LIGHT``), font size (points; 0/None = system default),
    density (``COMFORTABLE``/``COMPACT``; None keeps the current one) and high contrast (True: always;
    False: when the operating system asks; None keeps the current choice)."""
    from shiboken6 import isValid

    from .style import AppStyle, refresh_tabular_figures

    st = state()
    if st.system_points is None:
        st.system_points = app.font().pointSizeF()
    st.mode = mode_name(name)
    if high_contrast is not None:
        st.high_contrast_choice = bool(high_contrast)
    st.applying = True
    try:
        shown = _follow_system_scheme(app, st.mode)
    finally:
        st.applying = False
    st.current = tokens_for(shown, st.high_contrast_choice or system_high_contrast())  # in every mode
    st.points_choice = font_size
    st.points = font_points(font_size)
    font = app.font()
    font.setPointSizeF(st.points)
    app.setFont(font)
    st.metrics = metrics_for(QFontMetrics(font).height(),
                             density_name(density if density else st.metrics.density))
    if st.app_style is None or not isValid(st.app_style):  # installed once: it reads the tokens when drawing
        st.app_style = AppStyle()
        app.setStyle(st.app_style)  # the application owns it from here on
    app.setPalette(_palette(st.current))
    if app.styleSheet():
        # Cleared first. Qt replaces an application stylesheet by restyling every widget and then each one's
        # children again, so a widget is restyled once per ancestor: a theme change took seconds with models
        # open. Clearing it and setting the new one are one pass each, and the result is the same.
        app.setStyleSheet("")
    app.setStyleSheet(_stylesheet(st.current, _arrows(st.current)))
    refresh_tabular_figures()
    return st.current


def mono_font() -> QFont:
    f = QFont("JetBrains Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setFamilies(["JetBrains Mono", "Cascadia Mono", "Consolas", "SF Mono", "DejaVu Sans Mono", "monospace"])
    return f
