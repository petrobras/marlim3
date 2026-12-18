"""Icons: the Lucide set, the SVG icon engine and the rule that no text glyph stands in for an icon.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_icons.py``
"""

from __future__ import annotations

import io
import os
import tokenize
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QColor, QIcon  # noqa: E402

from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.core import results as results_mod  # noqa: E402
from marlim3_ui.ui import icons, theme  # noqa: E402

PACKAGE = Path(icons.__file__).resolve().parents[1]
#: characters that were used as icons; "›" (menu paths) and "×" (multiplication) stay as typography
GLYPHS = set("▶■⚠✓✕⋯▥↗▾▸⌃⌄●○◷◈⇤↑↔ℹ‹▣⚙")


@pytest.fixture
def app(qapp):
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)
    yield qapp
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)


def test_every_semantic_name_has_a_vendored_file_and_the_licence_ships():
    files = set(icons.lucide_names())
    used = set(icons.SEMANTIC.values())
    assert used <= files, f"missing: {sorted(used - files)}"
    assert files <= used, f"vendored but unused: {sorted(files - used)}"
    assert "ISC License" in (icons.LUCIDE / "LICENSE").read_text(encoding="utf-8")


def test_every_run_state_has_an_icon():
    for state, (name, role, _key) in results_mod.DISPLAY.items():
        assert icons.is_semantic(name), state
        assert role in icons.KIND_ROLE


def _centre_colour(ico: QIcon, mode=QIcon.Normal, size: int = 32) -> set[str]:
    image = ico.pixmap(QSize(size, size), 1.0, mode).toImage()
    return {QColor(image.pixel(x, y)).name() for x in range(image.width()) for y in range(image.height())
            if QColor(image.pixel(x, y)).alpha() == 255}


def test_icons_are_rendered_at_the_screen_scale(app):
    ico = icons.icon("run")
    for scale in (1.0, 1.25, 2.0):
        pm = ico.pixmap(QSize(16, 16), scale)
        assert pm.width() == round(16 * scale) and pm.devicePixelRatio() == scale


def test_colours_are_read_at_paint_time_and_follow_the_theme(app):
    ico = icons.icon("stop", "error")  # built once, like a button's icon
    assert theme.tokens().error in _centre_colour(ico)
    theme.apply(app, theme.LIGHT)
    assert theme.tokens().error in _centre_colour(ico)
    assert theme.tokens_for(theme.DARK).error not in _centre_colour(ico)


def test_disabled_and_active_states(app):
    ico = icons.icon("close", "muted", active="text")
    t = theme.tokens()
    assert t.muted in _centre_colour(ico)
    assert t.disabled in _centre_colour(ico, QIcon.Disabled)
    assert t.text in _centre_colour(ico, QIcon.Active)


def test_status_icons_use_their_status_colour(app):
    t = theme.tokens()
    for kind in ("error", "warning", "info", "success"):
        assert getattr(t, kind) in _centre_colour(icons.status_icon(kind)), kind


def test_in_house_domain_icons_still_load(app):
    for name in ("dutos", "fluidos", "acessorios"):
        assert not icons.icon(name).isNull()


def _string_literals(path: Path):
    """(line, text) of every string literal that is not a docstring."""
    tokens = list(tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline))
    for i, tok in enumerate(tokens):
        if tok.type != tokenize.STRING:
            continue
        before = next((t for t in reversed(tokens[:i]) if t.type not in (tokenize.NL, tokenize.COMMENT)), None)
        if before is None or before.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            continue  # a docstring (or a bare string statement): prose, not UI text
        yield tok.start[0], tok.string


def test_no_text_glyph_stands_in_for_an_icon():
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if {"tests", ".venv"} & set(path.relative_to(PACKAGE).parts):  # our tests quote the glyphs; .venv: not ours
            continue
        for line, text in _string_literals(path):
            if GLYPHS & set(text):
                found.append(f"{path.relative_to(PACKAGE)}:{line}: {text[:60]}")
    for code in i18n.LANGUAGES:
        for key, value in i18n.catalogue(code).items():
            if GLYPHS & set(value):
                found.append(f"translation {key}: {value[:60]}")
    assert not found, "\n".join(found)


def test_the_glyph_scan_sees_strings_but_not_docstrings(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text('"""Docstring ▶ allowed."""\n\ndef f():\n    """Also ▶ allowed."""\n    return "▶ Rodar"\n',
                      encoding="utf-8")
    assert [text for _line, text in _string_literals(sample)] == ['"▶ Rodar"']


def test_icon_label_shows_the_kind_and_replaces_a_label(app, qtbot):
    from marlim3_ui.ui.components.icon_label import IconLabel

    label = IconLabel()
    qtbot.addWidget(label)
    label.show()
    label.set_message("warning", "Dados parciais")
    assert label.kind() == "warning" and label.text() == "Dados parciais" and label.icon_view.isVisible()
    label.setText("só texto")  # as on a QLabel
    assert label.kind() is None and not label.icon_view.isVisible()
    label.set_message("error", "")
    assert label.kind() is None  # no icon without a message


def test_status_chip_spins_only_while_a_run_is_active(app, qtbot):
    from marlim3_ui.ui.components.status_chip import StatusChip

    chip = StatusChip()
    qtbot.addWidget(chip)
    chip.show()
    chip.set_state("running")
    assert chip.spinner.spinning() and chip.property("role") == "info"
    qtbot.waitUntil(lambda: chip.spinner.angle != 0, timeout=1000)
    chip.set_state("completed")
    assert not chip.spinner.spinning() and chip.spinner.angle == 0 and chip.property("role") == "success"
    chip.set_state("nonsense")
    assert chip.state() == "pending"
    chip.set_state("preparing")
    chip.hide()
    assert not chip.spinner.spinning()  # no timer while nobody sees it
