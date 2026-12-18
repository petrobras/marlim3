"""Theme tokens, the application style and the stylesheet's images (pytest-qt, offscreen).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_theme.py``
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QLabel, QSpinBox, QStyle, QVBoxLayout, QWidget)

from marlim3_ui.ui import style, theme  # noqa: E402
from marlim3_ui.ui.design import tokens as design  # noqa: E402

BACKGROUNDS = design.BACKGROUNDS
THEMES = (theme.DARK, theme.LIGHT)


def contrast(a: str, b: str) -> float:
    """WCAG 2.2 contrast ratio of two ``#rrggbb`` colours."""
    def luminance(colour: str) -> float:
        c = QColor(colour)
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                  for v in (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.fixture
def app(qapp):
    """The application with the dark theme at the default size, comfortable; restored afterwards."""
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)
    yield qapp
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)


@pytest.mark.parametrize("name", THEMES)
def test_text_reaches_4_5_to_1_on_every_background(name):
    t = theme.tokens_for(name)
    for fg in design.TEXT_ROLES:
        for bg in BACKGROUNDS:
            assert contrast(getattr(t, fg), getattr(t, bg)) >= 4.5, f"{name}: {fg} on {bg}"
    assert contrast(t.accent_text, t.accent) >= 4.5, f"{name}: primary button text"
    assert contrast(t.text, t.selection) >= 4.5, f"{name}: selected text"


@pytest.mark.parametrize("name", THEMES)
def test_control_edges_focus_and_status_reach_3_to_1(name):
    t = theme.tokens_for(name)
    for fg in design.EDGE_ROLES:
        for bg in BACKGROUNDS:
            assert contrast(getattr(t, fg), getattr(t, bg)) >= 3.0, f"{name}: {fg} on {bg}"


def test_indicator_size_follows_the_font_size(app):
    sizes = {}
    for points in (8, 11.5, 20):
        theme.apply(app, theme.DARK, points)
        sizes[points] = theme.indicator_px()
        # Through the stylesheet wrapper: the AppStyle installed by apply() answers.
        assert app.style().pixelMetric(QStyle.PM_IndicatorWidth) == sizes[points]
        assert app.style().pixelMetric(QStyle.PM_ExclusiveIndicatorHeight) == sizes[points]
    assert sizes[8] == 12 and sizes[11.5] == 16 and sizes[20] > sizes[11.5]


def test_switching_themes_keeps_the_style_working(app):
    for name in (theme.LIGHT, theme.DARK, theme.LIGHT):
        assert theme.apply(app, name) is theme.tokens_for(name)
        assert app.style().pixelMetric(QStyle.PM_IndicatorWidth) == theme.indicator_px()


class _StyleChanges(QObject):
    """Counts the StyleChange events of the widgets it watches, by object name."""

    def __init__(self, *widgets: QWidget) -> None:
        super().__init__()
        self.counts = dict.fromkeys((w.objectName() for w in widgets), 0)
        for w in widgets:
            w.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.StyleChange:
            self.counts[obj.objectName()] += 1
        return False


def test_a_theme_change_restyles_each_widget_a_fixed_number_of_times(app, qtbot):
    """Replacing an application stylesheet, Qt restyles a widget once per ancestor (a theme change took seconds
    with models open); apply() clears it first, and a deep widget is restyled as often as a shallow one."""
    root = QWidget()
    parent = root
    for _ in range(12):
        child = QWidget()
        QVBoxLayout(parent).addWidget(child)
        parent = child
    deep, shallow = QLabel("deep"), QLabel("shallow")
    deep.setObjectName("deep")
    shallow.setObjectName("shallow")
    QVBoxLayout(parent).addWidget(deep)
    root.layout().addWidget(shallow)
    qtbot.addWidget(root)
    root.show()
    changes = _StyleChanges(deep, shallow)
    theme.apply(app, theme.LIGHT)
    assert changes.counts["deep"] == changes.counts["shallow"] <= 3, changes.counts  # 14 and 2 before
    assert deep.palette().color(deep.foregroundRole()).name() == theme.tokens_for(theme.LIGHT).text


def test_indicator_colours_by_state(app):
    t = theme.tokens()
    on, enabled = QStyle.State_On, QStyle.State_Enabled
    assert style.indicator_colors(enabled | QStyle.State_Off) == (t.sunken, t.control_border, None)
    assert style.indicator_colors(enabled | QStyle.State_MouseOver)[1] == t.accent
    assert style.indicator_colors(enabled | on) == (t.accent, t.accent, t.accent_text)
    assert style.indicator_colors(enabled | QStyle.State_NoChange)[2] == t.accent_text
    assert style.indicator_colors(QStyle.State_Off) == (t.surface, t.separator, None)
    assert style.indicator_colors(on) == (t.border_strong, t.border_strong, t.disabled)


def _colours(widget) -> dict[str, int]:
    """How many pixels of each colour ``widget`` shows (``#rrggbb``)."""
    image = widget.grab().toImage()
    counts: dict[str, int] = {}
    for y in range(image.height()):
        for x in range(image.width()):
            name = image.pixelColor(x, y).name()
            counts[name] = counts.get(name, 0) + 1
    return counts


@pytest.mark.parametrize("name", THEMES)
def test_checkboxes_are_drawn_from_the_tokens(app, qtbot, name):
    t = theme.apply(app, name)
    checked, unchecked = QCheckBox(), QCheckBox()
    checked.setChecked(True)
    for box in (checked, unchecked):
        qtbot.addWidget(box)
        box.resize(box.sizeHint())
    on, off = _colours(checked), _colours(unchecked)
    assert on.get(t.accent, 0) > 20, "accent fill"
    assert on.get(t.accent_text, 0) > 0, "check mark (state is never shown by colour alone)"
    assert off.get(t.control_border, 0) > 8, "visible edge"
    assert t.accent not in off


def _stylesheet_images(app) -> list[str]:
    return re.findall(r'url\("([^"]+)"\)', app.styleSheet())


@pytest.mark.parametrize("name", THEMES)
def test_arrows_are_themed_images(app, name):
    t = theme.apply(app, name)
    images = _stylesheet_images(app)
    assert images, "combo and spin boxes need arrow images"
    expected = {f"chevron-{d}-{c.lstrip('#')}.svg" for d in ("up", "down") for c in (t.muted, t.disabled)}
    assert {Path(p).name for p in images} == expected
    for path in images:
        assert Path(path).is_file()
        assert QSvgRenderer(path).isValid()


def _arrow_pixels(widget, background: str, width: int) -> int:
    """Pixels in the ``width`` px at the right of ``widget`` (inside its border) that differ from ``background``."""
    image = widget.grab().toImage()
    bg = QColor(background)
    count = 0
    for y in range(3, image.height() - 3):
        for x in range(image.width() - width, image.width() - 3):
            c = image.pixelColor(x, y)
            if abs(c.red() - bg.red()) + abs(c.green() - bg.green()) + abs(c.blue() - bg.blue()) > 60:
                count += 1
    return count


def test_arrows_are_drawn_from_a_folder_with_spaces(app, qtbot, tmp_path, monkeypatch):
    folder = tmp_path / "Marlim3 UI" / "theme"
    folder.mkdir(parents=True)
    monkeypatch.setattr(theme.state(), "image_folder", folder)
    t = theme.apply(app, theme.DARK)
    assert all(Path(p).parent == folder for p in _stylesheet_images(app))
    combo, spin = QComboBox(), QSpinBox()
    combo.addItems(["", "b"])
    for w in (combo, spin):
        qtbot.addWidget(w)
        w.resize(160, w.sizeHint().height())
        w.show()
    qtbot.waitExposed(spin)
    assert _arrow_pixels(combo, t.sunken, theme._px(20)) > 5
    assert _arrow_pixels(spin, t.sunken, theme._px(18)) > 5


def test_a_damaged_image_is_rewritten(app, tmp_path, monkeypatch):
    monkeypatch.setattr(theme.state(), "image_folder", tmp_path)
    t = theme.apply(app, theme.DARK)
    path = tmp_path / f"chevron-down-{t.muted.lstrip('#')}.svg"
    path.write_text("<svg", encoding="utf-8")
    theme.apply(app, theme.DARK)
    assert path.read_text(encoding="utf-8") == theme.chevron_svg("down", t.muted)
    assert not list(tmp_path.glob("*.part"))


def test_the_stylesheet_survives_an_unwritable_folder(app, tmp_path, monkeypatch, caplog):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    monkeypatch.setattr(theme, "image_folder", lambda: blocked)
    with caplog.at_level("WARNING", logger="marlim3_ui"):
        theme.apply(app, theme.LIGHT)
    assert "could not write the theme image" in caplog.text
    assert QApplication.instance().styleSheet()


# ---- tokens v2: layers, theme modes, density (phase 1)

def test_every_role_of_both_themes_is_a_colour_from_the_primitives():
    primitives = {v for ramp in (design.NEUTRAL_DARK, design.NEUTRAL_LIGHT, design.BLUE, design.GREEN,
                                 design.AMBER, design.RED, design.HIGH_CONTRAST) for v in ramp.values()}
    for t in (design.DARK_TOKENS, design.LIGHT_TOKENS, design.DARK_HC_TOKENS, design.LIGHT_HC_TOKENS):
        for field, value in vars(t).items():
            if field not in ("name", "high_contrast"):
                assert value in primitives, f"{t.name}.{field} = {value} is not a primitive"


@pytest.mark.parametrize("value, shown", [
    (theme.DARK, theme.DARK), (theme.LIGHT, theme.LIGHT), ("blue", theme.DARK), (None, theme.DARK),
])
def test_modes_resolve_to_a_theme(value, shown):
    # Off-screen the system states no scheme: "follow the system" falls back to dark.
    assert theme.resolve(value) == shown


def test_follow_system_is_the_default_and_tracks_the_os(app, monkeypatch):
    seen = []
    theme.notifier().changed.connect(lambda: seen.append(theme.tokens().name))
    assert theme.mode_name(None) == theme.SYSTEM
    theme.apply(app, theme.SYSTEM)
    assert theme.mode() == theme.SYSTEM and theme.tokens() is design.DARK_TOKENS
    monkeypatch.setattr(theme, "system_scheme", lambda: theme.LIGHT)
    theme._system_scheme_changed()  # what the OS signal calls
    assert theme.tokens() is design.LIGHT_TOKENS and seen == [theme.LIGHT]
    theme._system_scheme_changed()  # no change, no new notice
    assert seen == [theme.LIGHT]
    theme.apply(app, theme.DARK)  # an explicit choice ignores the OS from here on
    theme._system_scheme_changed()
    assert theme.tokens() is design.DARK_TOKENS and seen == [theme.LIGHT]


def test_an_explicit_theme_is_given_to_native_parts():
    # The off-screen platform ignores colour schemes, so the hints are a stand-in here.
    from types import SimpleNamespace

    from PySide6.QtCore import Qt

    calls = []
    hints = SimpleNamespace(setColorScheme=lambda s: calls.append(s), unsetColorScheme=lambda: calls.append("unset"),
                            colorSchemeChanged=SimpleNamespace(connect=lambda slot: None))
    app = SimpleNamespace(styleHints=lambda: hints)
    assert theme._follow_system_scheme(app, theme.LIGHT) == theme.LIGHT
    assert theme._follow_system_scheme(app, theme.DARK) == theme.DARK
    assert theme._follow_system_scheme(app, theme.SYSTEM) == theme.DARK  # no OS preference off-screen
    assert calls == [Qt.ColorScheme.Light, Qt.ColorScheme.Dark, "unset"]


def test_density_sets_control_and_row_heights(app, qtbot):
    from PySide6.QtGui import QStandardItemModel
    from PySide6.QtWidgets import QLineEdit, QPushButton, QTableView, QVBoxLayout, QWidget

    host = QWidget()
    qtbot.addWidget(host)
    lay = QVBoxLayout(host)
    controls = [QPushButton("Rodar"), QLineEdit("x"), QComboBox(), QSpinBox()]
    table = QTableView()
    table.setModel(QStandardItemModel(3, 2))
    for w in (*controls, table):
        lay.addWidget(w)
    host.show()
    heights = {}
    for density in (theme.COMPACT, theme.COMFORTABLE):
        theme.apply(app, theme.DARK, 0, density)
        m = theme.metrics()
        assert m.density == density and m.control == m.line + (9 if density == theme.COMPACT else 13)
        QApplication.processEvents()
        host.adjustSize()
        QApplication.processEvents()
        for w in controls:
            assert abs(w.height() - m.control) <= 1, f"{density}: {type(w).__name__} is {w.height()} px"
        assert table.verticalHeader().defaultSectionSize() == m.row
        heights[density] = m.control
    assert heights[theme.COMPACT] == heights[theme.COMFORTABLE] - 4
    theme.apply(app, theme.DARK, 0)  # no density given: the current one stays
    assert theme.metrics().density == theme.COMFORTABLE


def test_metrics_grow_with_the_font():
    small, large = design.metrics_for(15), design.metrics_for(30)
    assert large.control - small.control == 15 and large.row - small.row == 15
    assert design.metrics_for(19).control == 32 and design.metrics_for(19, design.COMPACT).row == 24


def test_type_scale_follows_the_body_size(app):
    assert design.type_points("body", 11.5) == 11.5
    assert design.type_points("display", 13) == 24 and design.type_points("caption", 13) == 11
    theme.apply(app, theme.DARK, 15)
    sheet = app.styleSheet()
    assert f"QLabel#panelTitle {{ color: {theme.tokens().muted}; font-size: 15.0pt; font-weight: 600; }}" in sheet
    assert "letter-spacing" not in sheet  # titles are sentence case, not spaced capitals


def test_tables_and_trees_get_tabular_digits_and_follow_the_font_size(app, qtbot):
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QTableView, QTreeView

    table, tree, own = QTableView(), QTreeView(), QTreeView()
    mono = QFont("monospace")
    own.setFont(mono)
    for w in (table, tree, own):
        qtbot.addWidget(w)
        w.show()
    tnum = QFont.Tag("tnum")
    for points in (11.5, 16):
        theme.apply(app, theme.DARK, points)
        QApplication.processEvents()
        for w in (table, tree, table.horizontalHeader()):
            assert w.font().featureValue(tnum) == 1 and w.font().pointSizeF() == points
        assert own.font().featureValue(tnum) != 1  # a view with its own font keeps it


@pytest.mark.parametrize("hc", [design.DARK_HC_TOKENS, design.LIGHT_HC_TOKENS], ids=["dark-hc", "light-hc"])
def test_high_contrast_sets_reach_7_to_1_for_text_and_4_5_for_edges(hc):
    for fg in design.TEXT_ROLES:
        for bg in BACKGROUNDS:
            assert contrast(getattr(hc, fg), getattr(hc, bg)) >= 7.0, f"{hc.name} hc: {fg} on {bg}"
    for fg in design.EDGE_ROLES:
        for bg in BACKGROUNDS:
            assert contrast(getattr(hc, fg), getattr(hc, bg)) >= 4.5, f"{hc.name} hc: {fg} on {bg}"
    assert contrast(hc.accent_text, hc.accent) >= 7.0 and contrast(hc.text, hc.selection) >= 7.0


def test_high_contrast_tokens_are_used_when_the_system_asks(app, monkeypatch):
    monkeypatch.setattr(theme, "system_high_contrast", lambda: True)
    assert theme.apply(app, theme.LIGHT) is design.LIGHT_HC_TOKENS
    assert theme.apply(app, theme.DARK) is design.DARK_HC_TOKENS
    monkeypatch.setattr(theme, "system_high_contrast", lambda: False)
    assert theme.apply(app, theme.DARK) is design.DARK_TOKENS
