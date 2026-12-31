"""Resultados › 3D: the tab with the line in three dimensions, its sliders, its time bar and its views.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_results_3d.py`` (with a display that has OpenGL 3.3, as
``xvfb-run -a`` makes on Linux and ``QT_QPA_PLATFORM=xcb``, the same tests go through the drawing with OpenGL)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.services import services  # noqa: E402
from marlim3_ui.core import flow_patterns as fp  # noqa: E402
from marlim3_ui.core import flow_scene as fs  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_flow_scene import OFFSHORE_CELLS, duct, offshore, profile_text  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import live, theme, unit_prefs  # noqa: E402
from marlim3_ui.ui.results_3d import ratio_text, thickness_text  # noqa: E402
from marlim3_ui.ui.results_page import built_view, workspace_panes  # noqa: E402
from marlim3_ui.ui.scene3d import drawer  # noqa: E402
from marlim3_ui.ui.scene3d.controls import WHOLE_RUN, RatioSlider  # noqa: E402
from marlim3_ui.ui.scene3d.scenery import Shown  # noqa: E402

PATTERNS = [1] * 5 + [2] * 5 + [-1] * 20 + [2] * 6  # bubble and slug in the well, stratified on the sea bed


def write_case(folder: Path, doc: dict | None = None, cells=OFFSHORE_CELLS, patterns=PATTERNS, **kw) -> Path:
    """A finished run: its model beside its folder (none for an empty ``doc``) and the profiles of the line."""
    folder.mkdir(parents=True)
    doc = offshore() if doc is None else doc
    if doc:
        folder.with_suffix(".mr3").write_text(json.dumps(doc), encoding="utf-8")
    (folder / "PERFISP-0.dat").write_text(profile_text(cells, patterns, **kw), encoding="utf-8")
    return folder


@pytest.fixture()
def shown(window, qtbot):  # noqa: F811 - the fixture
    """The 3D view of Múltiplos resultados with the run in a folder, once it is drawn."""

    def show(*folders: Path):
        window.show_results(list(folders))
        ws = window.results.folders
        ws.show_view("flow3d")
        view = ws.flow3d
        qtbot.waitUntil(lambda: view.canvas.stations is not None and not view.canvas.stale, timeout=10000)
        return view

    yield show
    view = built_view(window.results.folders, "flow3d")
    if view is not None:
        view.canvas.kept.drop()


def legend_text(view) -> str:
    return view.legend.sheet.text()


# ---------------------------------------------------------------- what it shows


def test_the_tab_draws_the_line_of_a_case_with_its_patterns_and_places(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    assert view.time.isHidden() and view.cases.isHidden() and view.status.isHidden()  # one instant, one case
    layout = view.canvas.scene.drawing.layout
    assert layout.from_model and (layout.well, layout.riser) == ((0, 1000), (3000, 3530))
    assert [(x.name, x.strong, x.plain) for x in view.canvas.labels] == [
        ("ANM", "181 kgf/cm2", "55.2 °C"), ("Plataforma", "130 kgf/cm2", "42.5 °C"), ("Fundo", "200 kgf/cm2", "60 °C")]
    kinds = {fs.KINDS[k] for k in view.canvas.stations.kind}
    assert kinds == {fp.BUBBLE, fp.SLUG, fp.STRATIFIED}
    assert legend_text(view).startswith(fp.BARNEA.title) and tr("pattern.slug") in legend_text(view)
    assert view.canvas.caption == "X:Y 1:1 · diâmetro " + thickness_text(view.thickness.value)
    assert not view.canvas.picture.isNull() and view.canvas.camera == view.canvas.whole_view()
    panes = [(split, key) for split, key in workspace_panes(view.page) if split is view.split]
    assert panes == [(view.split, "controls")]  # what the panes button offers


def test_the_pointer_reads_the_results_at_a_place_of_the_pipe(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso", holdup=0.42))
    assert view.canvas.describe(700) == [
        f"700 m · {tr('pattern.slug')}", tr("results.scene.holdup", value="0.42"),
        tr("results.scene.diameter", value="0.1 m"), "187 kgf/cm2 · 56.8 °C",
        tr("results.scene.velocities", gas="3 m/s", liquid="1 m/s")]
    unit_prefs.choose(services().prefs, us.UnitSystem(us.FIELD))
    try:
        assert view.canvas.describe(700)[0].startswith("2296.6 ft") and "psi" in view.canvas.describe(700)[3]
        assert "psi" in view.canvas.labels[0].strong and "°F" in view.canvas.labels[0].plain
    finally:
        unit_prefs.choose(services().prefs, us.UnitSystem(us.ENGINE))


def test_a_run_without_its_model_or_without_patterns_says_so(shown, window, tmp_path, qtbot):  # noqa: F811
    view = shown(write_case(tmp_path / "sozinho", doc={}))
    assert view.status.text() == tr("results.scene.noModel") and view.status.isVisible()
    assert view.canvas.scene.drawing.layout.well is None
    other = write_case(tmp_path / "sem_arranjo")
    lines = (other / "PERFISP-0.dat").read_text(encoding="utf-8").splitlines()
    (other / "PERFISP-0.dat").write_text("\n".join(";".join(x.split(";")[:-2]) + ";" for x in lines) + "\n")
    window.results.folders.results.cases.clear()
    window.show_results([other])
    qtbot.waitUntil(lambda: view.status.text() == tr("results.scene.noPattern"), timeout=5000)
    assert view.legend.isHidden() and {fs.KINDS[k] for k in view.canvas.stations.kind} == {fp.UNKNOWN}
    assert view.canvas.describe(700)[0] == "700 m"


def test_nothing_checked_shows_nothing(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    view.page.results.cases[0].checked = False
    view.page.update_views()
    assert view.canvas.scene is None and view.status.text() == tr("results.noneSelected")
    assert not view.ratio.isEnabled() and not view.image_btn.isEnabled() and view.legend.isHidden()
    view.canvas.grab()  # an empty picture
    view.canvas.setFocus()
    for key in (Qt.Key.Key_Home, Qt.Key.Key_Left, Qt.Key.Key_Plus, Qt.Key.Key_Space):
        QApplication.sendEvent(view.canvas, _key(key))
    view.page.results.cases[0].checked = True
    view.page.update_views()


def _key(key: Qt.Key, modifiers=Qt.KeyboardModifier.NoModifier):
    from PySide6.QtGui import QKeyEvent

    return QKeyEvent(QKeyEvent.Type.KeyPress, key, modifiers)


def test_a_file_that_cannot_be_read_is_reported(shown, tmp_path, qtbot, monkeypatch):
    view = shown(write_case(tmp_path / "caso", instants=(0, 100)))

    def broken(*_args):
        raise OSError("disco removido")

    monkeypatch.setattr(view.page.store, "peek", lambda *_args: None)
    monkeypatch.setattr(view.page.store, "get", broken)
    view.time.slider.setValue(1)
    qtbot.waitUntil(lambda: view.status.text() == "disco removido", timeout=5000)
    assert view.status.isVisible()


# ---------------------------------------------------------------- the two sliders


def test_the_ratio_of_x_and_y_makes_the_line_taller_and_the_diameter_follows(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    first = view.canvas.scene.drawing
    assert view.ratio.is_natural and view.thickness.is_natural and view.ratio.value == 1
    view.ratio.slider.setValue(view.ratio.slider.maximum())
    tall = view.canvas.scene.drawing
    assert view.ratio.value == 10 and view.ratio.shown.text() == "1:10" and "1:10" in view.canvas.caption
    assert np.ptp(tall.y) / np.ptp(tall.x) == pytest.approx(10 * np.ptp(first.y) / np.ptp(first.x), rel=0.05)
    assert view.thickness.is_natural and view.thickness.value == fs.natural_thickness(tall.layout, 10)
    assert view.canvas.whole and view.canvas.camera == view.canvas.whole_view()  # still seen whole
    view.ratio.reset.click()
    assert view.ratio.value == 1 and not view.ratio.reset.isEnabled()
    assert view.canvas.scene.drawing.thickness == first.thickness


def test_the_ratio_of_diameter_and_length_makes_the_pipe_thicker_and_stays_when_chosen(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    first = view.canvas.scene.drawing
    view.thickness.slider.setValue(view.thickness.slider.maximum())
    thick = view.canvas.scene.drawing
    assert thick.radius.max() / first.radius.max() == pytest.approx(view.thickness.value / first.thickness)
    assert np.array_equal(thick.layout.s, first.layout.s) and thick.ratio == first.ratio  # the line stays as it was
    chosen = view.thickness.value
    view.ratio.slider.setValue(600)  # the picture gets smaller, and the pipe with it
    limit = fs.thickness_range(first.layout, view.ratio.value)[1]
    assert view.thickness.value == limit < chosen and not view.thickness.is_natural
    view.ratio.reset.click()
    assert view.thickness.value == chosen  # it fits again
    view.thickness.reset.click()
    assert view.thickness.value == fs.natural_thickness(first.layout, 1) and view.thickness.is_natural


def test_a_ratio_slider_is_logarithmic_and_holds_on_to_the_automatic_value_and_to_one(qtbot):
    slider = RatioSlider(ratio_text)
    qtbot.addWidget(slider)
    slider.set_range((0.1, 40.0), 4.0)
    assert slider.value == 4 and slider.shown.text() == "1:4" and not slider.reset.isEnabled()
    changes = []
    slider.changed.connect(lambda: changes.append(slider.value))
    slider.slider.setValue(slider._position(1.02))
    assert slider.value == 1  # near the true shape
    slider.slider.setValue(slider._position(4.1))
    assert slider.value == 4 and slider.is_natural
    slider.slider.setValue(0)
    assert slider.value == 0.1 and slider.shown.text() == "10:1" and changes == [1, 4, 0.1]
    slider.set_range((0.5, 50.0), 5.0)  # another line: the value chosen stays, as far as it fits
    assert slider.value == 0.5 and not slider.is_natural and changes == [1, 4, 0.1]
    slider.set_range((0.05, 50.0), 5.0)
    assert slider.value == 0.1
    assert [ratio_text(v) for v in (1, 2.5, 0.5, 0.33)] == ["1:1", "1:2.5", "2:1", "3:1"]
    assert [thickness_text(v) for v in (1, 9.5, 830, 25000)] == ["1×", "9.5×", "830×", "25 000×"]


def test_another_case_keeps_the_ratios_chosen_and_the_same_line_keeps_everything(shown, tmp_path, qtbot):
    longer = offshore(dutosProducao=[
        duct(0, n=10, dx=100.0, idFormacao=0), duct(1, n=20, dx=400.0, angle=0.0, ambienteExterno=1),
        duct(2, n=5, dx=100.0, ambienteExterno=1)])
    cells = [100.0] * 10 + [400.0] * 20 + [100.0] * 5
    folders = [write_case(tmp_path / "a"), write_case(tmp_path / "b", patterns=2),
               write_case(tmp_path / "c", longer, cells, 2)]
    view = shown(*folders)
    assert view.cases.isVisible() and [view.cases.itemText(i) for i in range(3)] == ["a", "b", "c"]
    assert view.canvas.caption.startswith("a · X:Y")
    view.go("riser")
    camera, line = view.canvas.camera, view.canvas.scene
    view.cases.setCurrentIndex(1)  # the same line with other results
    qtbot.waitUntil(lambda: {fs.KINDS[k] for k in view.canvas.stations.kind} == {fp.SLUG}, timeout=5000)
    assert view.canvas.scene is line and view.canvas.camera == camera and not view.canvas.whole
    view.ratio.slider.setValue(800)
    chosen = view.ratio.value
    view.cases.setCurrentIndex(2)  # another line
    qtbot.waitUntil(lambda: view.canvas.scene.drawing.layout.length == 9500, timeout=5000)
    assert view.ratio.value == chosen and view.thickness.is_natural
    assert view.canvas.whole and view.canvas.caption.startswith("c · X:Y")


# ---------------------------------------------------------------- the instants


def test_a_transient_has_a_time_slider_that_changes_what_flows_only(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso", instants=(0, 50, 100)))
    assert view.time.isVisible() and view.time.times == [0, 50, 100] and "t = 0.0 s" in view.canvas.caption
    assert view.page.timeline.canvas.cursor_time == 0  # marked on the timeline, as Perfis does
    line, camera = view.canvas.scene, view.canvas.camera
    view.time.slider.setValue(2)
    assert view.canvas.labels[0].strong == "180 kgf/cm2" and "t = 100.0 s" in view.canvas.caption  # drawn at once
    assert view.canvas.scene is line and view.canvas.camera == camera and view.page.timeline.canvas.cursor_time == 100
    view.page.refresh()  # the files are read again: the instant stays
    QApplication.processEvents()
    assert view.time.time == 100


def test_playing_goes_through_the_recorded_instants_and_stops_at_the_last(shown, tmp_path, qtbot, monkeypatch):
    view = shown(write_case(tmp_path / "caso", instants=(0, 10, 20, 30, 40)))
    bar = view.time
    now = [100.0]
    monkeypatch.setattr("marlim3_ui.ui.scene3d.controls.perf_counter", lambda: now[0])
    bar.speed.setCurrentIndex(bar.speed.findData(10))
    assert services().prefs.get(pref.RESULTS_3D_SPEED) == 10 and bar.factor() == 10
    assert bar.play_btn.toolTip() == tr("results.scene.play")
    bar.play_btn.click()
    bar.timer.stop()  # the test moves the clock
    assert bar.playing and bar.play_btn.toolTip() == tr("results.scene.pause")
    seen = []
    for _ in range(20):
        now[0] += 0.25
        bar._advance()
        seen.append(bar.time)
        if not bar.playing:
            break
    assert seen == [0, 0, 0, 10, 10, 10, 10, 20, 20, 20, 20, 30, 30, 30, 30, 40]  # nothing in between
    bar.play_btn.click()
    assert bar.time == 0 and bar.playing  # from the start again
    now[0] += 2.0  # a slow computer passes over instants, never over time
    bar._advance()
    assert bar.time == 20
    bar.slider.setValue(1)  # moved by hand: it goes on from there
    now[0] += 0.5
    bar._advance()
    assert bar.time == 10 and bar.reached == 15
    view.page.show_view("profiles")  # out of sight, it stops
    bar._advance()
    assert not bar.playing
    bar.speed.setCurrentIndex(0)
    assert bar.factor() == pytest.approx(40 / WHOLE_RUN)  # automatic: the whole run in 20 s


def test_the_flow_moves_only_while_it_is_seen_and_as_the_option_says(shown, tmp_path, qtbot):
    view = shown(write_case(tmp_path / "caso"))
    canvas = view.canvas
    assert canvas.moves()
    qtbot.waitUntil(lambda: canvas.shift > 0, timeout=5000)
    movement = view.parts[pref.RESULTS_3D_MOVEMENT]
    movement.click()
    assert not canvas.moves() and services().prefs.get(pref.RESULTS_3D_MOVEMENT) is False
    qtbot.waitUntil(lambda: not canvas.step.isActive(), timeout=5000)
    still = canvas.shift
    time.sleep(0.1)
    QApplication.processEvents()
    assert canvas.shift == still and canvas.detail.scale <= 1
    ratio = canvas.devicePixelRatioF()
    canvas.redraw()
    canvas.grab()
    assert canvas.picture.width() == round(canvas.width() * ratio)  # a still picture is always in full detail
    movement.click()
    qtbot.waitUntil(lambda: canvas.shift != still, timeout=5000)
    view.page.show_view("profiles")
    qtbot.waitUntil(lambda: not canvas.step.isActive(), timeout=5000)


def test_a_flow_that_is_stopped_does_not_move(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso", gas=0.0, liquid=0.0))
    assert view.canvas.pace == 0 and not view.canvas.moves()


# ---------------------------------------------------------------- the camera


def test_the_buttons_go_to_the_parts_the_line_has(shown, tmp_path, window, qtbot):  # noqa: F811
    view = shown(write_case(tmp_path / "caso"))
    layout = view.canvas.scene.drawing.layout
    whole = view.canvas.camera
    for key, middle in (("well", 500), ("line", 2000), ("riser", 3265)):
        assert view.view_buttons[key].isVisible()
        view.view_buttons[key].click()
        place = view.canvas.scene.drawing.at(middle)
        assert view.canvas.camera.target == pytest.approx(place, abs=0.02)
        assert view.canvas.camera.distance < whole.distance and not view.canvas.whole
    view.view_buttons["overview"].click()
    assert view.canvas.camera == whole and layout == view.canvas.scene.drawing.layout
    flat = offshore(dutosProducao=[duct(0, n=10, dx=100.0, angle=0.0, ambienteExterno=1)])
    window.results.folders.results.cases.clear()
    window.show_results([write_case(tmp_path / "plano", flat, [100.0] * 10, 2)])
    qtbot.waitUntil(lambda: view.canvas.scene.drawing.layout.length == 1000, timeout=5000)
    assert [k for k, b in view.view_buttons.items() if not b.isHidden()] == ["overview", "line"]


def test_the_pointer_and_the_keyboard_move_the_camera(shown, tmp_path, qtbot):
    view = shown(write_case(tmp_path / "caso"))
    canvas = view.canvas
    whole, middle = canvas.camera, canvas.rect().center()
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=middle)
    qtbot.mouseMove(canvas, middle + QPoint(50, 0))
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=middle + QPoint(50, 0))
    assert canvas.camera.azimuth == pytest.approx(whole.azimuth - 15) and not canvas.whole and canvas.steering
    qtbot.waitUntil(lambda: not canvas.steering, timeout=2000)  # at rest: in full detail again
    canvas.setFocus()
    canvas.keyPressEvent(_key(Qt.Key.Key_Home))
    assert canvas.camera == whole and canvas.whole
    qtbot.mousePress(canvas, Qt.MouseButton.RightButton, pos=middle)
    qtbot.mouseMove(canvas, middle + QPoint(50, 0))
    qtbot.mouseRelease(canvas, Qt.MouseButton.RightButton, pos=middle + QPoint(50, 0))  # a drag: no menu
    assert canvas.camera.target[0] < whole.target[0] and canvas.camera.azimuth == whole.azimuth
    canvas.look(None)
    at = QPointF(canvas.rect().center())
    turn = QWheelEvent(at, canvas.mapToGlobal(at), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(canvas, turn)
    assert canvas.camera.distance == pytest.approx(whole.distance / 1.0015**120)
    for key, modifiers, moved in ((Qt.Key.Key_Plus, Qt.KeyboardModifier.NoModifier, "distance"),
                                  (Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, "azimuth"),
                                  (Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier, "elevation"),
                                  (Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier, "target")):
        before = canvas.camera
        canvas.keyPressEvent(_key(key, modifiers))
        assert getattr(canvas.camera, moved) != getattr(before, moved)
    canvas.look(None)
    x, y, _depth = canvas.camera.project(np.array([canvas.scene.drawing.at(2000)]), canvas.width(), canvas.height())[0]
    on_pipe = QPoint(round(x), round(y))
    qtbot.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=on_pipe)
    assert canvas.camera.target == pytest.approx(canvas.scene.drawing.at(2000), abs=0.02)
    qtbot.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))  # off the pipe
    assert canvas.whole


def test_a_place_seen_closely_stays_in_view_when_the_sliders_move(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    view.go("riser")
    near = view.canvas.camera
    place = view.canvas.scene.drawing.at(3265)
    view.ratio.slider.setValue(700)
    moved = view.canvas.scene.drawing.at(3265)
    gone = np.array(view.canvas.camera.target) - np.array(near.target)
    assert gone == pytest.approx(np.array(moved) - np.array(place), abs=0.01) and np.abs(gone).max() > 0.05


def test_the_menu_offers_the_parts_and_the_image(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso"))
    menu = view.canvas.build_menu()
    assert isinstance(menu, QMenu)
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == [tr(f"results.scene.view.{v}") for v in ("overview", "well", "line", "riser")] + [
        tr("plot.copyImage"), tr("plot.saveImage")]
    menu.actions()[1].trigger()
    assert not view.canvas.whole
    menu.actions()[-2].trigger()
    assert QGuiApplication.clipboard().image().width() == 2 * view.canvas.width()
    menu.close()


# ---------------------------------------------------------------- the image, the options, the live changes


def test_the_image_is_saved_in_double_size_with_its_legend_below(shown, tmp_path, monkeypatch):
    view = shown(write_case(tmp_path / "caso"))
    asked = []

    def chosen(_parent, _title, name, _filter):
        asked.append(name)
        return str(tmp_path / "figura 1.5"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", chosen)
    view.image_btn.click()
    saved = QImage(str(tmp_path / "figura 1.5.png"))
    assert asked == ["caso.png"] and saved.width() == 2 * view.canvas.width()
    below = saved.height() - 2 * view.canvas.height()
    assert below == pytest.approx(2 * (view.legend.sheet.height(view.canvas.width()) + 12), abs=4)
    row = saved.height() - below // 2
    assert len({saved.pixel(x, row) for x in range(saved.width() // 2)}) > 5  # the legend is drawn there


def test_a_large_window_is_exported_with_no_more_pixels_than_the_graphics_card_holds(shown, tmp_path, monkeypatch):
    from marlim3_ui.ui.scene3d import canvas as module

    canvas = shown(write_case(tmp_path / "caso")).canvas
    asked = []
    draw = canvas.kept.drawer.image

    def drawn(camera, width, height, shift, dot, gas):
        asked.append(width * height)
        return draw(camera, width, height, shift, dot, gas)

    monkeypatch.setattr(canvas.kept.drawer, "image", drawn)
    canvas.export()
    assert asked == [4 * canvas.width() * canvas.height()]
    monkeypatch.setattr(module, "LARGEST", 2.0 * canvas.width() * canvas.height())
    assert canvas.export().width() == 2 * canvas.width()  # the labels and the legend are in full detail
    assert asked[1] == pytest.approx(module.LARGEST, rel=0.01)


def test_the_window_shows_up_before_the_first_picture_is_drawn(shown, tmp_path, qtbot):
    canvas = shown(write_case(tmp_path / "caso")).canvas
    canvas.kept.drop()
    canvas.picture = QImage()
    canvas.grab()
    assert canvas.kept.drawer is None  # not opened from inside a paint event
    qtbot.waitUntil(lambda: canvas.kept.drawer is not None and not canvas.picture.isNull(), timeout=5000)


def test_the_options_leave_things_out_and_are_remembered(shown, tmp_path, window):  # noqa: F811
    view = shown(write_case(tmp_path / "caso"))
    canvas = view.canvas
    view.parts[pref.RESULTS_3D_LABELS].click()
    assert canvas.shown == Shown(unit=False, water=True, formation=True)  # the production unit is asked for
    whole = canvas.camera
    view.parts[pref.RESULTS_3D_UNIT].click()
    assert canvas.shown.unit and canvas.whole and canvas.camera != whole  # there is room for it
    view.parts[pref.RESULTS_3D_WATER].click()
    view.parts[pref.RESULTS_3D_FORMATION].click()
    assert not canvas.with_labels and canvas.shown == Shown(True, False, False)
    kept = services().prefs
    assert kept.get(pref.RESULTS_3D_LABELS) is False and kept.get(pref.RESULTS_3D_UNIT) is True
    from marlim3_ui.ui.results_3d import FlowSceneView

    again = FlowSceneView(window.results.folders)
    assert [again.parts[k].isChecked() for k in again.parts] == [True, False, False, True, False, True]
    assert (again.canvas.shown, again.canvas.with_labels, again.canvas.moving) == (Shown(True, False, False), False, True)


def test_the_rock_follows_the_model_until_another_is_chosen(shown, tmp_path, qtbot):
    doc = offshore()
    doc["configuracaoInicial"]["Formacao"] = {"Propriedades": [{"id": 0, "condutividade": 4.8, "massaEspecifica": 2160}]}
    view = shown(write_case(tmp_path / "a", doc), write_case(tmp_path / "b"))
    salt, shale = tr("results.scene.rock.salt"), tr("results.scene.rock.shale")
    assert view.rocks.itemText(0) == tr("results.scene.rock.auto", rocks=salt) and view.rocks.currentIndex() == 0
    assert view.rock_note.text() == f"{salt} · 4.8 W/(m.K) · 2160 kg/m3" and view.canvas.scene.stage.beds[0][0] == "salt"
    view.go("well")
    camera = view.canvas.camera
    view.rocks.setCurrentIndex(view.rocks.findText(shale))
    assert view.canvas.scene.stage.beds[0][0] == "shale" and view.canvas.camera == camera
    assert view.rock_note.isHidden()  # the model says nothing of a rock chosen here
    view.cases.setCurrentIndex(1)  # a model without properties: the choice stays
    qtbot.waitUntil(lambda: view.found.case.path.name == "b", timeout=5000)
    assert view.rocks.currentText() == shale and view.canvas.scene.stage.beds[0][0] == "shale"
    view.rocks.setCurrentIndex(0)
    assert view.canvas.scene.stage.beds[0][0] == "sandstone"
    assert view.rock_note.text() == tr("results.scene.rock.none")


def test_the_simple_drawing_can_be_chosen_and_says_when_it_was_not(shown, tmp_path, qtbot, monkeypatch):
    from marlim3_ui.ui.scene3d.sketch import Sketch

    view = shown(write_case(tmp_path / "caso"))
    prefs = services().prefs  # noqa: F811
    view.simple.setEnabled(True)
    if view.simple.isChecked():
        view.simple.click()
    view.canvas.why_simple = ""
    view.simple.click()
    assert prefs.get(pref.RESULTS_3D_DRAWING) == drawer.SIMPLE
    view.canvas.drawerChosen.emit()  # late, about the drawing given up: it cleared the box
    assert view.simple.isChecked()
    qtbot.waitUntil(lambda: isinstance(view.canvas.kept.drawer, Sketch) and not view.canvas.stale, timeout=5000)
    assert view.canvas.why_simple == drawer.CHOSEN and view.simple.isChecked()
    qtbot.waitUntil(lambda: view.simple_note.text() == "", timeout=2000)
    prefs.set(pref.RESULTS_3D_DRAWING, drawer.TRYING)  # the program closed while it tried OpenGL
    view.canvas.reopen()
    qtbot.waitUntil(lambda: view.simple_note.text() == tr("results.scene.simple.closed"), timeout=5000)
    assert view.simple.isChecked() and view.simple.isEnabled() and prefs.get(pref.RESULTS_3D_DRAWING) == drawer.SIMPLE

    from marlim3_ui.ui.scene3d import renderer

    def missing():
        raise drawer.Unavailable("none")

    monkeypatch.setattr(renderer, "Renderer", missing)
    view.simple.click()  # try again
    qtbot.waitUntil(lambda: view.simple_note.text() == tr("results.scene.simple.missing"), timeout=5000)
    assert view.simple.isChecked() and not view.simple.isEnabled()  # there is nothing to choose


def test_opengl_that_fails_in_the_middle_gives_way_to_the_simple_drawing(shown, tmp_path, qtbot):
    from marlim3_ui.ui.scene3d.sketch import Sketch

    class Failing(Sketch):
        def image(self, *_args, **_kw):
            raise drawer.Unavailable("the driver was updated")

    view = shown(write_case(tmp_path / "caso"))
    view.canvas._use(Failing())
    view.canvas.redraw()
    view.canvas.grab()
    assert type(view.canvas.kept.drawer) is Sketch and view.canvas.why_simple == drawer.MISSING
    assert not view.canvas.picture.isNull()
    qtbot.waitUntil(lambda: view.simple_note.text() == tr("results.scene.simple.missing"), timeout=2000)


def test_language_and_theme_change_while_it_is_shown(shown, tmp_path):
    view = shown(write_case(tmp_path / "caso", instants=(0, 100)))
    first = view.canvas.grab().toImage()
    live.set_language("en")
    try:
        assert view.view_buttons["line"].text() == "Flowline" and view.canvas.labels[0].name == "Wellhead"
        assert view.canvas.caption.startswith("t = 0.0 s · X:Y 1:1 · diameter")
        assert view.time.play_btn.toolTip() == "Play the simulation"
    finally:
        live.set_language("pt-BR")
    assert view.canvas.labels[0].name == "ANM"
    app, before = QApplication.instance(), theme.tokens().name
    theme.apply(app, theme.LIGHT if before == theme.DARK else theme.DARK)
    live.broadcast_theme()
    try:
        assert view.canvas.grab().toImage().pixel(4, 4) != first.pixel(4, 4)  # the backdrop follows the theme
    finally:
        theme.apply(app, before)
        live.broadcast_theme()
    assert view.canvas.grab().toImage().pixel(4, 4) == first.pixel(4, 4)


# ---------------------------------------------------------------- start-up


def test_nothing_of_the_3d_view_is_loaded_until_it_is_shown(tmp_path):
    code = ("import sys\n"
            "from PySide6.QtWidgets import QApplication\n"
            "app = QApplication([])\n"
            "from marlim3_ui.ui import results_page\n"
            "late = [m for m in sys.modules if 'scene3d' in m or 'results_3d' in m]\n"
            "assert not late, late\n")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).parents[2])}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
