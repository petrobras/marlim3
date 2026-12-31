"""*Voltar*: back to the tab shown before (page, model, view), on two copies of a demo.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_places.py``
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402
from marlim3_ui.ui.shell.places import LIMIT, Place, Trail  # noqa: E402

DEMO = (Path(__file__).resolve().parents[3] / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")


# ---------------------------------------------------------------- the trail


def test_the_trail_keeps_the_places_before_the_current_one():
    a, b = object(), object()  # two models
    trail = Trail()
    overview, ducts, results = Place("models", a, "overview"), Place("models", a, "ducts"), Place("results", a, "x")
    for place in (overview, overview, ducts, results):
        trail.arrive(place)
    assert trail.past == [overview, ducts] and trail.here == results  # arriving twice is one place
    for place in (ducts, overview):
        assert trail.back() == place
        trail.arrive(place)  # the window went there: no new place
    assert trail.past == [] and trail.back() is None and trail.here == overview  # nowhere further
    for n in range(LIMIT + 20):
        trail.arrive(Place("models", a if n % 2 else b, "overview"))
    assert len(trail.past) == LIMIT


def test_a_closed_model_takes_its_views_along():
    a, b = object(), object()
    trail = Trail()
    places = [Place("models", a, "overview"), Place("models", b, "overview"), Place("models", a, "table"),
              Place("models", b, "overview"), Place("results", a, "x"), Place("models", b, "text")]
    for place in places:
        trail.arrive(place)
    trail.forget(a)
    # b's Tramo, twice in a row now, is one place; Resultados stays, with whichever model is open
    assert trail.past == [Place("models", b, "overview"), Place("results", None, "x")] and trail.here == places[-1]
    trail.forget(b)
    assert trail.past == [Place("results", None, "x")] and trail.here is None
    trail.arrive(Place("results", None, "x"))  # where it is already: nothing to go back to
    assert trail.past == [] and trail.back() is None


# ---------------------------------------------------------------- in the window


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


@pytest.fixture
def window(qapp, tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    qapp.setOrganizationName("Marlim3Test")
    qapp.setApplicationName(f"places-{tmp_path.name}")
    theme.apply(qapp, theme.LIGHT)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(prefs, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(prefs)
    w.resize(1500, 900)
    w.show()
    settle()
    yield w
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, MainWindow):
            w.deleteLater()


@pytest.fixture
def models(window, tmp_path):
    tabs = []
    for name in ("caso1", "caso2"):
        shutil.copytree(DEMO.parent, tmp_path / name)
        path = tmp_path / name / f"{name}.mr3"
        shutil.copy(tmp_path / name / DEMO.name, path)
        tabs.append(window.open_path(path))
        settle()
    return tabs


def where(window) -> tuple[str, str, str]:
    place = window.place()
    return place.page, place.model.path.stem if place.model else "", place.tab


def test_back_goes_through_views_models_and_pages(window, models):
    back = window.commands.action("go.back")
    one, two = models
    assert where(window) == ("models", "caso2", "overview")
    two.show_view("steady")
    settle()
    window.documents.setCurrentWidget(one)
    settle()
    window.show_page("generator")
    settle()
    window.generator.show_tab("vfp")
    settle()
    window.show_page("results")
    window.results.ws.show_view("profiles")
    settle()
    steps = []
    while back.isEnabled() and len(steps) < 20:
        back.trigger()
        settle()
        steps.append(where(window))
    assert steps == [("generator", "caso1", "vfp"), ("generator", "caso1", "cases"), ("models", "caso1", "overview"),
                     ("models", "caso2", "steady"), ("models", "caso2", "overview"), ("models", "caso1", "overview"),
                     ("simulation", "caso1", "")]  # Simulação, where the window opened
    assert not back.isEnabled() and window.pages.currentWidget() is window.simulation


def test_a_jump_of_several_steps_is_one_place(window, models):
    """A double click on a duct in Tramo opens Dutos; from another page, Tramo comes back as it was."""
    tab = models[1]
    tab.overview.xy.open_table("/dutosProducao/2")
    settle()
    assert where(window) == ("models", "caso2", "ducts")
    window.show_page("simulation")
    settle()
    tab.show_view("table")  # as a link in a message does: another view, then the page
    window.focus_tab(tab)
    settle()
    window.go_back()
    assert where(window) == ("simulation", "caso2", "")  # not Tabela, which was never shown before
    window.go_back()
    assert where(window) == ("models", "caso2", "ducts")
    window.go_back()
    assert where(window) == ("models", "caso2", "overview")
    settle()
    window.go_back()
    assert where(window) == ("models", "caso1", "overview")  # going back is no new place


def test_the_button_names_where_it_goes(window, models):
    back = window.commands.action("go.back")
    button = window.command_bar.widgetForAction(back)
    keys = back.shortcut().toString(QKeySequence.SequenceFormat.NativeText)  # in Qt's own language
    assert button.isVisible() and button is window.command_bar.widgetForAction(window.command_bar.actions()[0])
    models[1].show_view("fluids")
    settle()
    assert button.toolTip() == tr("menu.back.to", place=f"caso2.mr3 › {tr('app.tab.overview')}") + f" ({keys})"
    window.show_page("tools")
    window.tools.show_tool("tplppl")
    settle()
    window.show_page("library")
    settle()
    assert tr("tplppl.title") in button.toolTip() and tr("app.tab.tools") in button.toolTip()
    window.show_page("results")
    window.results.show_tab("folders/pt")
    settle()
    window.library.show_tab("velocity")
    window.show_page("library")
    settle()
    assert f"{tr('results.ws.folders')} › {tr('results.tab.pt')}" in button.toolTip()
    window.set_language("en")
    try:
        assert button.toolTip().startswith("Back to Results › Multiple results › ")
    finally:
        window.set_language("pt-BR")


def test_alt_left_goes_back(window, models, qtbot):
    models[1].show_view("steady")
    settle()
    window.activateWindow()
    qtbot.keyClick(window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert where(window) == ("models", "caso2", "overview")


def test_a_closed_model_is_no_place_to_go_back_to(window, models):
    one, two = models
    window.documents.setCurrentWidget(one)
    settle()
    window.show_page("results")
    settle()
    window.show_page("models")
    window.close_tab(one, ask=False)
    settle()
    assert where(window) == ("models", "caso2", "overview")
    window.go_back()
    assert where(window)[:2] == ("results", "caso2")  # the page stays a place, with the model open now
    window.go_back()
    assert where(window) == ("models", "caso2", "overview")
    window.go_back()
    assert where(window) == ("simulation", "caso2", "")
    assert not window.commands.action("go.back").isEnabled()


def test_a_model_moved_to_another_window_leaves_no_place_behind(window, models):
    models[1].show_view("steady")
    settle()
    other = window.detach_tab(models[1])
    settle()
    assert all(p.model is not models[1] for p in window._trail.past) and window._trail.here.model is models[0]
    assert not other.commands.action("go.back").isEnabled()  # it has been nowhere else
    models[1].show_view("table")
    settle()
    other.go_back()
    assert models[1].current_view() == "steady"
