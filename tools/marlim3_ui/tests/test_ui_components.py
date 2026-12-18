"""Component library (``ui/components``) and the gallery that shows it.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_components.py``
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from marlim3_ui.ui import components, theme  # noqa: E402
from marlim3_ui.ui.components import (  # noqa: E402
    Breadcrumb, EmptyState, NumberField, SearchField, SegmentedControl, SplitButton, Switch, Toast, button,
)


@pytest.fixture
def app(qapp):
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)
    yield qapp
    theme.apply(qapp, theme.DARK, 0, theme.COMFORTABLE)


def test_buttons_carry_their_role_and_refuse_unknown_ones(app, qtbot):
    b = button("Rodar", "primary", "run")
    qtbot.addWidget(b)
    assert b.property("role") == "primary" and not b.icon().isNull()
    with pytest.raises(ValueError):
        button("x", "loud")


def test_split_button_runs_on_click_and_offers_a_menu(app, qtbot):
    split = SplitButton("Rodar", "run")
    qtbot.addWidget(split)
    split.menu_.addAction("Motor A")
    assert split.property("split") is True and split.menu() is split.menu_
    with qtbot.waitSignal(split.clicked, timeout=500):
        split.click()


def test_segmented_control_reports_user_choices_only(app, qtbot):
    seg = SegmentedControl([("a", "Um"), ("b", "Dois"), ("c", "Três")], "b")
    qtbot.addWidget(seg)
    assert seg.value() == "b"
    assert [seg.buttons[k].property("position") for k in "abc"] == ["first", "middle", "last"]
    with qtbot.assertNotEmitted(seg.changed):
        seg.set_value("c")
    with qtbot.waitSignal(seg.changed, timeout=500) as blocker:
        qtbot.mouseClick(seg.buttons["a"], Qt.LeftButton)
    assert blocker.args == ["a"] and seg.value() == "a"


def test_segmented_control_folds_what_does_not_fit_into_a_menu(app, qtbot):
    keys = ["a", "b", "c", "d", "e", "f"]
    seg = SegmentedControl([(k, f"Opção {k}") for k in keys], "a", foldable=True)
    qtbot.addWidget(seg)
    seg.show()
    one = seg.buttons["a"].sizeHint().width()
    seg.fit(one * 3 + seg.overflow.sizeHint().width())
    assert seg.folded == ["d", "e", "f"] and seg.overflow.isVisible()
    assert [k for k in keys if seg.buttons[k].isVisible()] == ["a", "b", "c"]
    assert seg.minimumSizeHint().width() < one * 2 + seg.overflow.sizeHint().width()  # a window can be narrow
    chosen = []
    seg.changed.connect(chosen.append)
    menu = seg.overflow.menu()
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions()] == ["Opção d", "Opção e", "Opção f"]
    menu.actions()[2].trigger()
    assert chosen == ["f"] and seg.value() == "f" and seg.buttons["f"].isVisible()  # the choice is shown
    seg.fit(10_000)
    assert not seg.folded and not seg.overflow.isVisible()


def test_search_field_debounces_and_escape_clears(app, qtbot):
    field = SearchField("Filtrar")
    qtbot.addWidget(field)
    assert field.accessibleName() == "Filtrar" and field.isClearButtonEnabled()
    with qtbot.waitSignal(field.searched, timeout=1000) as blocker:
        qtbot.keyClicks(field, "pres")
    assert blocker.args == ["pres"]
    qtbot.keyClick(field, Qt.Key_Escape)
    assert field.text() == ""


def test_switch_toggles_by_click_and_keyboard(app, qtbot):
    sw = Switch("Seguir o log")
    qtbot.addWidget(sw)
    sw.show()
    assert not sw.isChecked() and sw.sizeHint().width() > 32
    qtbot.mouseClick(sw, Qt.LeftButton, pos=sw.rect().center())
    assert sw.isChecked()
    sw.setFocus()
    qtbot.keyClick(sw, Qt.Key_Space)
    assert not sw.isChecked()
    sw.setEnabled(False)
    sw.grab()  # paints disabled without error


def test_number_field_keeps_the_unit_out_of_the_value(app, qtbot):
    field = NumberField("bar", decimals=1)
    qtbot.addWidget(field)
    field.setValue(12.34)
    assert field.value() == pytest.approx(12.3) and field.text().endswith(" bar")
    field.set_unit("")
    assert field.suffix() == ""


def test_empty_state_hides_an_empty_hint(app, qtbot):
    empty = EmptyState("results", "Sem resultados", "Rode o modelo.", [button("Rodar", "primary")])
    qtbot.addWidget(empty)
    empty.show()
    assert empty.hint.isVisible() and empty.accessibleName() == "Sem resultados"
    empty.set_text("Nada aqui")
    assert not empty.hint.isVisible()


def test_breadcrumb_goes_to_a_level(app, qtbot):
    crumb = Breadcrumb()
    qtbot.addWidget(crumb)
    crumb.set_parts(["/", "dutos", "0"])
    links = [w for w in crumb.findChildren(QWidget) if w.objectName() == "breadcrumbLink"]
    assert [w.text() for w in links] == ["/", "dutos"]  # the last level is where you are, not a link
    with qtbot.waitSignal(crumb.activated, timeout=500) as blocker:
        links[1].click()
    assert blocker.args == [1] and crumb.text() == "/ › dutos › 0"


def test_toast_is_one_per_window_and_goes_away(app, qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(600, 400)
    host.show()
    toast = Toast.for_window(host)
    assert Toast.for_window(host) is toast
    toast.show_message("Copiado", "success", duration=50)
    assert toast.isVisible() and toast.text() == "Copiado"
    assert toast.geometry().right() < host.width() and toast.geometry().bottom() < host.height()
    qtbot.waitUntil(lambda: not toast.isVisible(), timeout=1000)


def test_every_component_is_exported():
    assert set(components.__all__) >= {"Breadcrumb", "EmptyState", "NumberField", "SearchField",
                                       "SegmentedControl", "SplitButton", "Switch", "Toast", "button"}


@pytest.mark.parametrize("mode", [theme.DARK, theme.LIGHT])
def test_gallery_builds_and_saves_in_both_themes(app, qtbot, tmp_path, mode):
    pytest.importorskip("pyqtgraph")
    from marlim3_ui import gallery

    theme.apply(app, mode, 0, theme.COMFORTABLE)
    window = gallery.Gallery()
    qtbot.addWidget(window)
    window.show()
    out = tmp_path / "gallery.png"
    gallery.save(window, out)
    image = QImage(str(out))
    assert image.width() >= gallery.SIZE[0] - 40 and image.height() > gallery.SIZE[1]
    window.density_ctl.buttons[theme.COMPACT].click()  # live switches restyle without error
    assert theme.metrics().density == theme.COMPACT
    window.theme_ctl.buttons[theme.LIGHT if mode == theme.DARK else theme.DARK].click()
    assert window.chart.curves()
