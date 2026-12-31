"""XY symbols (click, fit, tooltips), hidden panes and the colouring label, on the parada-longo demo.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_xy_and_panes.py``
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

from PySide6.QtCore import QPoint, QRect, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolTip  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import ambient, geometry, i18n, summary  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.overview import xy_view  # noqa: E402
from marlim3_ui.ui.overview.tree_view import POINTER_ROLE  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402
from marlim3_ui.ui.widgets import REVEAL_SIZE  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"xy-{tmp_path.name}")
    theme.apply(app, theme.LIGHT)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, MainWindow):
            w.deleteLater()


@pytest.fixture
def window(prefs):
    w = MainWindow(prefs)
    w.resize(1600, 900)
    w.show()
    yield w
    w.hide()  # its deletion waits for the event loop: out of the way of the next test's mouse


@pytest.fixture
def tab(window, tmp_path, qtbot):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    t = window.open_path(folder / DEMO.name)
    qtbot.waitUntil(lambda: bool(t.xy.xy.icons), timeout=5000)
    for _ in range(20):
        QApplication.processEvents()
    return t


def _icon_rect(xy, icon) -> QRect:
    pos = xy.plot.mapFromScene(icon.scenePos())
    h = int(xy_view.ICON_SIZE // 2)
    return QRect(pos.x() - h, pos.y() - h, 2 * h, 2 * h)


def test_fit_keeps_every_symbol_inside_the_plot(tab):
    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    area = xy.plot.mapFromScene(xy.vb.sceneBoundingRect()).boundingRect()
    for icon in xy.icons:  # chokeSup and the separator were pushed past the top edge (and cut off)
        assert area.contains(_icon_rect(xy, icon)), icon.accessory.pointer
    xy.vb.scaleBy((0.5, 0.5))
    xy.vb.sigRangeChangedManually.emit([True, True])  # what the wheel or a drag sends
    assert not xy._auto_fit  # zoomed by hand: a resize keeps the user's range
    xy.fit()
    assert xy._auto_fit


def test_clicking_any_symbol_selects_it_in_arvore_and_edicao(tab, qtbot):
    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    for icon in xy.icons:
        tab.docs.select("/sistema")
        center = _icon_rect(xy, icon).center()
        qtbot.mouseClick(xy.plot.viewport(), Qt.MouseButton.LeftButton, pos=center)
        pointer = icon.accessory.pointer
        assert tab.docs.selection == pointer, pointer
        assert tab.tree.view.currentIndex().data(POINTER_ROLE) == pointer, pointer
        assert tab.table.path_label.text(), pointer  # Edição shows that object


def test_xy_tooltips_stay_until_the_pointer_moves_away(tab, qtbot, monkeypatch):
    shown: list[tuple[str, int]] = []
    monkeypatch.setattr(QToolTip, "showText",
                        staticmethod(lambda pos, text, w=None, rect=None, ms=-1: shown.append((text, ms))))
    hidden: list[bool] = []
    monkeypatch.setattr(QToolTip, "hideText", staticmethod(lambda: hidden.append(True)))
    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    icon = next(i for i in xy.icons if i.accessory.key == "master1")
    xy._on_mouse_moved(icon.scenePos())  # a symbol: its own tooltip, no expiry
    assert shown and "master1" in shown[-1][0] and shown[-1][1] == xy_view.TIP_MS
    assert not icon.toolTip()  # not Qt's item tooltip, which hides after a few seconds
    seg = xy.production.segments[0]
    a, b = xy._ends[id(seg)][:2], xy._ends[id(seg)][2:]
    mid = xy.vb.mapViewToScene(xy_view.QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    if xy._icon_under(mid) is None:
        xy._on_mouse_moved(mid)  # a duct
        assert shown[-1][1] == xy_view.TIP_MS
    xy._on_mouse_moved(xy.vb.sceneBoundingRect().topLeft() + xy_view.QPointF(3, 3))
    assert not hidden  # not at once: crossing a gap does not close it
    qtbot.waitUntil(lambda: bool(hidden), timeout=2000)  # away from everything: hidden a moment later


def test_a_tooltip_stays_while_the_pointer_is_near_what_it_describes(tab, qtbot, monkeypatch):
    shown: list[str] = []
    monkeypatch.setattr(QToolTip, "showText",
                        staticmethod(lambda pos, text, w=None, rect=None, ms=-1: shown.append(text)))
    hidden: list[bool] = []
    monkeypatch.setattr(QToolTip, "hideText", staticmethod(lambda: hidden.append(True)))
    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    icon = next(i for i in xy.icons if i.accessory.key == "master1")
    xy._on_mouse_moved(icon.scenePos())
    near = xy.plot.mapToScene(xy.plot.mapFromScene(icon.scenePos()) + QPoint(int(xy_view.ICON_HIT) + 10, 0))
    if xy._icon_under(near) is None and xy._nearest_segment(near) is None:
        xy._on_mouse_moved(near)  # just past the symbol's edge: kept
        qtbot.wait(xy_view.HIDE_MS + 150)
        assert not hidden and xy.hover.target is icon


def test_a_click_anywhere_on_the_symbol_selects_it(tab, qtbot):
    """Its whole square takes the click (with display scaling, pyqtgraph's own hit test shrank it)."""
    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    icon = next(i for i in xy.icons if i.accessory.key == "master1")
    c = xy.plot.mapFromScene(icon.scenePos())
    edge = int(xy_view.ICON_SIZE / 2) - 2
    for dx, dy in ((edge, edge), (-edge, edge), (edge, -edge), (-edge, -edge)):
        tab.docs.select("/sistema")
        hit = xy._icon_under(xy.plot.mapToScene(c + QPoint(dx, dy)))
        assert hit is not None  # master1, or a neighbour whose square overlaps there
        qtbot.mouseClick(xy.plot.viewport(), Qt.MouseButton.LeftButton, pos=c + QPoint(dx, dy))
        assert tab.docs.selection == hit.accessory.pointer  # the symbol under that corner


def test_a_failed_run_message_goes_when_the_case_runs_again(tab, monkeypatch):
    from marlim3_ui.core.jobs import Job

    tab.runs.runFailed.emit("Simulação falhou: x")
    assert tab.banner.isVisible() and tab.banner.about == "run"
    QApplication.processEvents()
    job = Job(id="j", input=str(tab.path), output=str(tab.path.parent / "out"), engine={"id": "x"}, state="running")
    monkeypatch.setattr(tab.runs, "current_job", lambda: job)
    tab.runs.jobsChanged.emit()
    assert not tab.banner.isVisible()
    tab.messages.error("outro erro")  # not about the run: it stays
    QApplication.processEvents()
    tab.runs.jobsChanged.emit()
    assert tab.banner.isVisible()


def test_a_hidden_pane_leaves_its_space_and_a_small_button(tab, qtbot):
    split, work_top = tab.xy.split, tab.work_top
    xy_before = split.sizes()[split.indexOf(split.panes["xy"])]
    split.set_collapsed("ambient", True)
    QApplication.processEvents()
    ambient = split.panes["ambient"]
    assert ambient.isHidden() and split.sizes()[split.indexOf(ambient)] == 0
    assert split.sizes()[split.indexOf(split.panes["xy"])] > xy_before  # XY took the space
    button = ambient.rail
    assert button.isVisible() and button.size().width() == REVEAL_SIZE  # a small button, not a bar
    assert button.parentWidget() is split.panes["xy"]  # over the edge of the pane that took the place
    assert button.toolTip() and button.accessibleName()
    # every pane of the column hidden: the column goes, the workbench takes the width
    split.set_collapsed("xy", True)
    QApplication.processEvents()
    assert tab.overview.full.isHidden() and tab.overview.split.sizes()[0] == 0
    assert split.panes["xy"].rail.isVisible() and ambient.rail.isVisible()
    split.panes["xy"].rail.click()
    QApplication.processEvents()
    assert not tab.overview.full.isHidden() and not split.panes["xy"].isHidden()
    assert split.sizes()[split.indexOf(split.panes["xy"])] > 100 and ambient.isHidden()
    # side by side: Árvore hidden, Edição takes its width, the button on Edição's left edge
    width = tab.table.width()
    work_top.set_collapsed("tree", True)
    QApplication.processEvents()
    tree = work_top.panes["tree"]
    assert tab.table.width() > width and tree.rail.parentWidget() is tab.table and tree.rail.x() == 0
    tree.rail.click()
    assert not tree.isHidden() and not tree.rail.isVisible()
    assert tab.panel_visible("explorer")


def test_the_ambient_chart_shows_the_lines_and_the_parts_of_them_ticked(tab):
    chart = tab.xy.ambient
    boxes = {"prod": chart.prod_cb, "serv": chart.serv_cb, "well": chart.well_cb, "line": chart.line_cb}
    assert [b.text() for b in boxes.values()] == ["Produção", "Serviço", "Poço", "Linha"]
    assert all(b.isChecked() and b.isEnabled() for b in boxes.values())

    def curves() -> dict[str, tuple[float, float]]:
        """Name of each curve → from where to where it is drawn, m."""
        items = [i for v in chart.plot._views.values() for i in v.addedItems if getattr(i, "xData", None) is not None]
        return {i.name(): (min(i.xData), max(i.xData)) for i in items}

    prod, serv = "Temperatura externa · Produção", "Temperatura externa · Serviço"
    whole = curves()
    model = tab.docs.value
    wells = summary.wells(model, *(geometry.build_line(model, k) for k in (geometry.PRODUCTION, geometry.SERVICE)))
    boxes["line"].setChecked(False)  # only what is in the well: the column and the annulus
    assert curves()[prod] == pytest.approx(wells[0]) and curves()[serv] == pytest.approx(wells[1])
    boxes["line"].setChecked(True)
    boxes["well"].setChecked(False)
    assert curves()[prod] == pytest.approx((wells[0][1], whole[prod][1]))
    assert curves()[serv] == pytest.approx((0, wells[1][0]))
    boxes["well"].setChecked(True)
    boxes["serv"].setChecked(False)
    assert prod in curves() and serv not in curves()
    boxes["prod"].setChecked(False)
    assert curves() == {}
    for b in boxes.values():
        b.setChecked(True)
    assert curves() == whole

    tab.docs.set_values([("/configuracaoInicial/linhaGas", False)])  # no service line: nothing to show of it
    assert not boxes["serv"].isEnabled() and boxes["well"].isEnabled()


def test_the_choices_of_the_ambient_chart_wrap_without_being_cut(tab, qtbot):
    chart = tab.xy.ambient
    chart.series.set_selected(ambient.AMBIENT_FIELDS + ambient.WALL_FIELDS)  # nine chips: several rows
    for _ in range(20):
        QApplication.processEvents()
    chips = chart.series.chips.values()
    assert len({c.y() for c in chips}) > 1
    assert max(c.geometry().bottom() for c in chips) < chart.series.height()
    assert chart.series.geometry().top() > chart.well_cb.parentWidget().geometry().bottom()  # under the check boxes


def test_the_colouring_by_temperature_is_named_ambient_temperature(tab):
    combo = tab.xy.color
    index = combo.findData("temperature")
    assert combo.itemText(index) == i18n.tr("xy.color.temperature")
    assert i18n.catalogue("pt-BR")["xy.color.temperature"] == "Temperatura ambiente"
    assert i18n.catalogue("en")["xy.color.temperature"] == "Ambient temperature"


# ---------------------------------------------------------------- ▥ in every page, the timeline a pane


def _menu(button) -> dict[str, object]:
    button.fill()
    return {a.text(): a for a in button.menu_.actions() if a.text()}


def test_the_timeline_is_a_pane_of_the_model_tab(tab, window):
    top, panel = tab.top, tab.top.panes["timeline"]
    assert panel.bar is tab.timeline and panel.height() <= 50  # one low row
    height = tab.views.height()
    actions = _menu(tab.panels_btn)
    actions[panel.raw_title].trigger()  # hidden from ▥
    QApplication.processEvents()
    assert top.is_collapsed("timeline") and panel.isHidden() and tab.views.height() > height
    assert panel.rail.isVisible() and panel.rail.size().width() == REVEAL_SIZE
    assert window.prefs.get(pref.PANE_COLLAPSED.of("top")) == ["timeline"]  # remembered
    tab.xy.split.set_collapsed("ambient", True)
    actions = _menu(tab.panels_btn)
    assert not actions[panel.raw_title].isChecked() and actions[i18n.tr("panel.showAll")].isEnabled()
    actions[i18n.tr("panel.showAll")].trigger()
    assert not top.is_collapsed("timeline") and not tab.xy.split.is_collapsed("ambient")
    assert not _menu(tab.panels_btn)[i18n.tr("panel.showAll")].isEnabled()  # nothing left to show


def test_every_page_with_panes_has_the_panes_button(tab, window):
    results = window.results
    window.show_page("results")
    ws = results.ws
    ws.views.setCurrentWidget(ws.tabs)  # a case shown: the panes of its view are offered too
    titles = list(_menu(results.panels_btn))
    assert titles[:2] == [i18n.tr("timeline.title"), ws.cases_panel.raw_title]
    assert {ws.trends.chart_panel.raw_title, ws.trends.details_panel.raw_title, ws.trends.options_panel.raw_title,
            i18n.tr("panel.showAll")} <= set(titles)
    _menu(results.panels_btn)[i18n.tr("timeline.title")].trigger()
    assert ws.top.is_collapsed("timeline") and not window.results.folders.top.is_collapsed("timeline")  # its own page
    _menu(results.panels_btn)[i18n.tr("panel.showAll")].trigger()
    assert not ws.top.is_collapsed("timeline") and not ws.split.is_collapsed("cases")

    sim = window.simulation
    window.show_page("simulation")
    titles = list(_menu(sim.panels_btn))
    assert titles == [sim.batch_panel.raw_title, sim.status_panel.raw_title, sim.log_panel.raw_title,
                      sim.status_panel.details_panel.raw_title, i18n.tr("panel.showAll")]
    width = sim.right.width()
    _menu(sim.panels_btn)[sim.batch_panel.raw_title].trigger()
    QApplication.processEvents()
    assert sim.batch_panel.isHidden() and sim.right.width() > width and sim.batch_panel.rail.isVisible()
    _menu(sim.panels_btn)[i18n.tr("panel.showAll")].trigger()
    assert not sim.batch_panel.isHidden() and not sim.status_panel.split.is_collapsed("details")

    gen = window.generator.cases
    assert list(_menu(gen.panels_btn)) == [gen.preview_panel.raw_title, i18n.tr("panel.showAll")]


def test_right_click_on_the_root_button_offers_to_add_from_the_schema(tab):
    tree = tab.tree
    assert tree.root_btn.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu  # right click: root_menu
    tab.docs.select("/master1")
    menu = tree.root_menu()
    texts = [a.text() for a in menu.actions()]
    assert texts[:2] == [i18n.tr("equip.title"), i18n.tr("tree.addRoot")]  # the form, then the schema
    assert menu.actions()[0].isEnabled() and menu.actions()[1].isEnabled()
    assert tab.docs.selection == ""  # the root, as a click selects it


def test_qts_resting_pointer_tooltip_request_does_not_close_the_xy_tooltip(tab, qtbot):
    """With the pointer at rest Qt asks the plot for a tooltip; the scene has none and closed ours (Windows:
    after 2-3 s). The request is the XY's own business now: the tooltip stays."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent

    xy = tab.xy.xy
    xy.fit()
    QApplication.processEvents()
    icon = next(i for i in xy.icons if i.accessory.key == "master1")
    xy._on_mouse_moved(icon.scenePos())
    assert QToolTip.isVisible()
    vp = xy.plot.viewport()
    local = xy.plot.mapFromScene(icon.scenePos())
    QApplication.sendEvent(vp, QHelpEvent(QEvent.Type.ToolTip, local, vp.mapToGlobal(local)))
    qtbot.wait(600)  # past QToolTip's 300 ms hide delay
    assert QToolTip.isVisible()
    xy.hover.hide()
