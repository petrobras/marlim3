"""Resultados: Caso atual (linked to the open model) and Pastas e casos, in panes with the timeline;
Perfis with a fixed scale over the whole simulation; importing folders.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_results.py``
"""

from __future__ import annotations

import json
import math
import os
import shutil
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import results_service as rs  # noqa: E402
from marlim3_ui.core.calculated import MARK, Calculator  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.core.jobs import Job  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.results_page import (  # noqa: E402
    VIEW_KEYS, ResultsWorkspace, built_view, case_run, workspace_panes,
)
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")
INSTANTS = range(0, 50001, 5000)


def _write_results(out: Path) -> Path:
    """A trend and a profile whose pressure moves with time (so its axis would move too)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "TENDP-1.dat").write_text(
        "# Rotulo = PDG\n# Comprimento (m) = 100\nTempo (s);Pressao (bar) F;\n"
        + "".join(f"{t};{100 + 20 * math.sin(t / 5000)};\n" for t in range(0, 50001, 500)))
    rows = "".join(f"{s};{s + 5};{t};{150 - s / 50 + 10 * math.sin(t / 7000)};\n"
                   for t in INSTANTS for s in range(0, 5000, 250))
    (out / "PERFISP-0.dat").write_text("Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (bar) C;\n" + rows)
    (out / "resumoPermanente.dat").write_text("Q (m3/d);P (bar);\n1;2;\nRGO = 150\n")
    return out


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"results-{tmp_path.name}")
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
    w.hide()


@pytest.fixture
def model(tmp_path):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    path = folder / DEMO.name
    _write_results(folder / path.stem)  # where a run of the model writes (the sibling folder)
    return path


def _settle(ms: int = 400) -> None:
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


# ---------------------------------------------------------------- core


def test_profile_ranges_cover_every_instant(tmp_path):
    out = _write_results(tmp_path / "r")
    ranges = rs.profile_ranges(out / "PERFISP-0.dat")
    values = [150 - s / 50 + 10 * math.sin(t / 7000) for t in INSTANTS for s in range(0, 5000, 250)]
    assert ranges["Pressao (bar) C"] == pytest.approx((min(values), max(values)))
    assert ranges["Tempo (s)"] == (0, 50000)
    assert rs.profile_ranges(tmp_path / "missing.dat") == {}
    store = rs.ProfileStore()
    case = rs.CaseFolder(out, sorted(out.iterdir()))
    assert store.profiles(case, "production").ranges == ranges and store.reads == 1


# ---------------------------------------------------------------- Resultados and Múltiplos casos


def test_resultados_follows_the_open_model_with_its_cases_pane_hidden(window, model, qtbot):
    current, folders = window.results.current, window.results.folders
    assert current.linked and not folders.linked  # two tabs of Resultados
    assert "results" in window.activity.buttons and "multi" not in window.activity.buttons
    assert window.results.workspaces.count() == 2 and window.results.ws is current
    assert current.split.is_collapsed("cases") and not folders.split.is_collapsed("cases")
    assert current.views.currentWidget() is current.no_model  # nothing open yet
    window.open_path(model)
    window.show_page("results")
    qtbot.waitUntil(lambda: [c.path for c in current.results.cases] == [model.parent / model.stem], timeout=5000)
    assert current.views.currentWidget() is current.tabs
    assert not folders.results.cases  # Múltiplos casos is not linked
    other = model.with_name("outro.mr3")
    shutil.copy(model, other)
    window.open_path(other)  # another model: its case (never run) replaces the first one
    qtbot.waitUntil(lambda: not current.results.cases, timeout=5000)
    assert "outro" in current.cases_hint.text()
    window.show_page("models")
    window.documents.setCurrentIndex(0)  # back to the first model's tab, Resultados hidden: nothing read yet
    assert current.link.stale and not current.results.cases
    window.show_page("results")  # read when shown
    qtbot.waitUntil(lambda: len(current.results.cases) == 1, timeout=5000)
    assert not current.link.stale


def test_a_finished_run_reloads_the_linked_case(window, model, qtbot):
    window.open_path(model)
    window.show_page("results")
    current = window.results.current
    qtbot.waitUntil(lambda: len(current.results.cases) == 1, timeout=5000)
    case = current.results.cases[0]
    (case.path / "TENDP-2.dat").write_text("# Rotulo = WH\nTempo (s);Pressao (bar) F;\n0;1;\n")
    job = Job(id="j", input=str(model), output=str(case.path), engine={"id": "x"}, state="completed")
    current.link._job_changed(job)
    assert len(current.results.cases[0].files) == 4


def test_results_written_by_a_running_case_appear_by_themselves(window, model, qtbot):
    """A transient run writes its files as it goes: Atualizar automaticamente reads them as they come."""
    folder = model.parent / model.stem
    for f in folder.iterdir():
        f.unlink()  # the run has just started: nothing yet
    window.open_path(model)
    window.show_page("results")
    page = window.results
    assert page.auto.isChecked()  # on by default
    qtbot.waitUntil(lambda: page.ws.views.currentWidget() is not page.ws.tabs, timeout=5000)
    _write_results(folder)  # the engine writes its first results
    page.live.tick()
    qtbot.waitUntil(lambda: [c.path for c in page.ws.results.cases] == [folder], timeout=5000)
    assert page.ws.views.currentWidget() is page.ws.tabs
    (folder / "TENDP-2.dat").write_text("# Rotulo = WH\nTempo (s);Pressao (bar) F;\n0;1;\n")
    page.live.tick()  # more files: read again
    qtbot.waitUntil(lambda: len(page.ws.results.cases[0].files) == 4, timeout=5000)
    page.auto.setChecked(False)
    assert not page.live.timer.isActive() and not services().prefs.get(pref.RESULTS_AUTO_REFRESH)
    (folder / "TENDP-3.dat").write_text("# Rotulo = X\nTempo (s);Pressao (bar) F;\n0;1;\n")
    page.refresh_btn.click()  # Atualizar, by hand
    assert len(page.ws.results.cases[0].files) == 5


def test_multiplos_casos_takes_folders_and_shows_their_model_timeline(window, model, qtbot):
    folder = model.parent / model.stem
    window.show_results([folder])  # folders dropped on the window, or sent from elsewhere
    page = window.results
    assert page.ws is page.folders  # Resultados › Múltiplos resultados
    assert window.current_page() == "results" and [c.path for c in page.ws.results.cases] == [folder]
    assert case_run(folder)[0] == model  # the model beside the folder (no manifest)
    timeline = page.ws.timeline
    qtbot.waitUntil(lambda: bool(timeline.canvas.timeline.tracks), timeout=5000)
    assert timeline.canvas.timeline.change_count == 18  # the parada-longo schedule


def test_both_pages_are_panes_with_the_timeline_and_a_view_switch(window, model, qtbot):
    window.open_path(model)
    window.show_page("results")
    for ws in (window.results.current, window.results.folders):
        assert isinstance(ws, ResultsWorkspace) and ws.top.panes["timeline"].bar is ws.timeline
        for view in (ws.trends, ws.profiles):
            assert set(view.stack.panes) == {"chart", "details"}
            assert view.stack.is_collapsed("details")  # Dados hidden by default: Gráfico takes the height
            assert {"production", "service", "options"} <= set(view.panes.panes)
    page = window.results
    current = page.ws
    _settle(100)
    assert current.trends.details_panel.isHidden() and current.trends.details_panel.rail.isVisible()
    page.view_switch.buttons["profiles"].click()
    assert current.current_view() == "profiles" and current.tabs.currentWidget() is current.profiles
    page.workspaces.setCurrentWidget(page.folders)
    assert page.view_switch.value() == "trends"  # each tab keeps its own view
    page.workspaces.setCurrentWidget(current)
    assert page.view_switch.value() == "profiles"
    qtbot.waitUntil(lambda: current.timeline.canvas.cursor_time is not None, timeout=5000)
    assert current.timeline.canvas.cursor_time == current.profiles.times[current.profiles.slider.value()]
    page.view_switch.buttons["trends"].click()
    assert current.timeline.canvas.cursor_time is None  # the instant mark belongs to Perfis


def test_multiplos_resultados_and_each_view_are_built_when_first_shown(window, model, qtbot):
    """Resultados opens with Caso atual alone; a tab builds a view the first time it shows cases in it."""
    page = window.results
    current = page.current
    assert not isinstance(page.workspaces.widget(1), ResultsWorkspace)  # Múltiplos resultados: not yet
    assert page.workspaces.count() == 2 and page.workspaces.tabToolTip(1) == tr("results.ws.foldersTip")
    assert not any(built_view(current, key) for key, _text in VIEW_KEYS)  # no model, no cases: no view
    window.open_path(model)
    window.show_page("results")
    qtbot.waitUntil(lambda: current.views.currentWidget() is current.tabs, timeout=5000)
    assert [key for key, _text in VIEW_KEYS if built_view(current, key)] == ["trends"]  # the view shown
    assert current.tabs.currentWidget() is current.trends and current.tabs.count() == len(VIEW_KEYS)
    page.view_switch.buttons["profiles"].click()
    assert [key for key, _text in VIEW_KEYS if built_view(current, key)] == ["trends", "profiles"]
    assert current.tabs.currentWidget() is current.profiles and current.tabs.indexOf(current.profiles) == 1
    qtbot.waitUntil(lambda: bool(current.profiles.times), timeout=5000)  # read once built
    page.workspaces.setCurrentIndex(1)  # chosen: built in its tab's place
    folders = page.ws
    assert isinstance(folders, ResultsWorkspace) and page.workspaces.widget(1) is folders is page.folders
    assert page.workspaces.count() == 2 and page.workspaces.tabToolTip(1) == tr("results.ws.foldersTip")
    assert page.view_switch.value() == "trends" and built_view(folders, "trends") is None  # empty: no view
    folders.add_folders([model.parent / model.stem])
    assert built_view(folders, "trends") is not None and built_view(folders, "profiles") is None


def test_tendencias_keeps_different_variables_per_position(window, model, qtbot):
    case = model.parent / model.stem
    (case / "TENDP-2.dat").write_text(
        "# Rotulo = WH\n# Comprimento (m) = 5000\nTempo (s);Pressao (bar) F;Temperatura (C) F;\n"
        + "".join(f"{t};{30 + t / 1e4};{60 - t / 1e4};\n" for t in range(0, 50001, 500)))
    window.open_path(model)
    window.show_page("results")
    trends = window.results.current.trends
    box = trends.boxes["production"]
    qtbot.waitUntil(lambda: box.position.count() == 3, timeout=5000)  # Todas, PDG, WH
    qtbot.waitUntil(lambda: bool(box.variables.selectedItems()), timeout=5000)
    pdg = box.position.currentIndex()
    assert "PDG" in box.position.currentText()
    wh = next(i for i in range(box.position.count()) if "WH" in box.position.itemText(i))
    box.position.setCurrentIndex(wh)  # another position: its own (empty) choice
    assert not box.variables.selectedItems()
    qtbot.waitUntil(lambda: box.variables.count() >= 2, timeout=5000)
    temp = next(i for i in range(box.variables.count()) if "Temperatura" in box.variables.item(i).text())
    box.variables.item(temp).setSelected(True)
    box.position.setCurrentIndex(pdg)  # back: PDG still has its pressure
    assert [i.text() for i in box.variables.selectedItems()] == ["Pressao (bar) F"]
    assert box.position.itemText(wh).endswith("(1)") and box.position.itemText(pdg).endswith("(1)")
    qtbot.waitUntil(lambda: len(trends.plot.legend.items) == 2, timeout=5000)  # both positions drawn
    assert trends.variables_at("production", "WH|TENDP-2.dat") == ["Temperatura (C) F"]
    assert box.clear_all_btn is not None and box.clear_btn.text() == "Limpar"
    box.clear_all_btn.click()  # Limpar tudo: every position, not only the one shown
    assert not box.variables.selectedItems() and not any(trends.chosen["production"].values())
    assert not box.position.itemText(wh).endswith(")") and not box.position.itemText(pdg).endswith(")")
    assert trends.variables_at("production", "WH|TENDP-2.dat") == []


def test_trend_files_stay_in_memory_by_their_size_not_their_number(window, tmp_path, monkeypatch):
    """*Todas as posições* with more files than a fixed count would read every file again at each click."""
    from types import SimpleNamespace

    from marlim3_ui.ui import results_page as rp

    files = []
    for i in range(40):
        files.append(tmp_path / f"TENDP-{i}.dat")
        files[-1].write_text("Tempo (s);P (bar) F;\n" + "".join(f"{t};{t};\n" for t in range(10)))
    positions = [SimpleNamespace(file=f) for f in files]
    reads = []
    monkeypatch.setattr(rp.dat, "read_trend", lambda f, read=rp.dat.read_trend: (reads.append(f), read(f))[1])
    window.show_page("results")
    trends, plain = window.results.ws.trends, Calculator()
    for _click in range(2):
        assert len(trends._datasets(positions, plain)) == 40
    assert len(reads) == 40
    monkeypatch.setattr(rp, "TREND_MEMORY", 5 * rp.trend_bytes(trends._datasets(positions[:1], plain)[0]))
    trends.loaded.clear()
    trends._datasets(positions, plain)
    assert len(trends.loaded) == 5  # the ones used last


def test_a_removed_case_stays_out_until_imported_again(window, tmp_path):
    root = tmp_path / "estudo"
    a, b = _write_results(root / "a"), _write_results(root / "b")
    ws = window.results.folders
    window.show_page("results")
    window.results.workspaces.setCurrentWidget(ws)
    ws.add_folders([root])
    assert [c.path for c in ws.results.cases] == [a, b]
    assert not ws.remove_case_btn.isEnabled()  # nothing selected yet
    ws.cases_list.setCurrentRow(1)
    assert ws.remove_case_btn.isEnabled() and "b" in ws.selected_title.text()
    ws.remove_case_btn.click()
    assert [c.path for c in ws.results.cases] == [a]
    ws.refresh()  # Atualizar (also automatic) scans the folder again: b stays out
    window.results.live.refresh()
    assert [c.path for c in ws.results.cases] == [a]
    ws.add_folders([root])  # imported again by hand: back
    assert [c.path for c in ws.results.cases] == [a, b]


def test_the_unit_of_time_goes_to_every_slider(window, model, qtbot):
    from marlim3_ui.ui.time_unit import TimeUnitBox

    window.open_path(model)
    window.show_page("results")
    current = window.results.current
    window.results.view_switch.buttons["profiles"].click()
    profiles = current.profiles
    qtbot.waitUntil(lambda: len(profiles.times) == len(INSTANTS), timeout=5000)
    box = profiles.findChild(TimeUnitBox)
    profiles.slider.setValue(len(INSTANTS) - 1)
    seconds = profiles.times[-1]
    assert profiles.time_label.text() == f"{seconds:.1f} s" and box.currentData() == "s"
    box.choose("min")
    assert profiles.time_label.text() == f"{seconds / 60:.2f} min"
    assert current.timeline.canvas.time_unit() == "min" and profiles.slider.value() == len(INSTANTS) - 1
    window.results.view_switch.buttons["pt"].click()
    other = current.pt.findChild(TimeUnitBox)
    assert other.currentData() == "min"  # the views built later too
    other.choose("d")
    assert box.currentData() == "d" and profiles.time_label.text() == f"{seconds / 86400:.4f} d"
    assert services().prefs.get(pref.RESULTS_TIME_UNIT) == "d"  # remembered
    box.choose("s")


# ---------------------------------------------------------------- Perfis: fixed scale


def test_profiles_fixed_scale_holds_the_whole_run_range(window, model, qtbot):
    window.open_path(model)
    window.show_page("results")
    current = window.results.current
    window.results.view_switch.buttons["profiles"].click()
    profiles = current.profiles
    qtbot.waitUntil(lambda: len(profiles.times) == len(INSTANTS), timeout=5000)

    def y_range():
        return tuple(round(v, 6) for v in profiles.plot.getPlotItem().getViewBox().viewRange()[1])

    def at(index: int):
        profiles.slider.setValue(index)
        _settle(500)
        return y_range()

    assert profiles.fixed_range.isChecked()  # on by default
    profiles.fixed_range.setChecked(False)
    _settle(500)
    assert at(0) != at(3)  # fitting each instant, the axis moves
    profiles.fixed_range.setChecked(True)
    _settle(500)
    fixed = y_range()
    assert at(0) == fixed == at(7)  # held while the instant moves
    lo, hi = rs.profile_ranges(current.results.cases[0].path / "PERFISP-0.dat")["Pressao (bar) C"]
    assert fixed[0] < lo and fixed[1] > hi and fixed[1] - fixed[0] < (hi - lo) * 1.2  # the run's span, padded
    assert services().prefs.get(pref.RESULTS_FIXED_RANGE)  # remembered
    profiles.fixed_range.setChecked(False)
    _settle(500)
    assert at(3) != fixed


def _write_instants(out: Path, times=(0, 10, 20)) -> Path:
    """Profiles as the engine writes them: one ``PERFISP-<t>.dat`` per instant, pressure and temperature."""
    out.mkdir(parents=True, exist_ok=True)
    head = ("Comprimento (m) Fronteira F; Comprimento (m) Centro Volume C; Tempo (s) ; Pressao (bar) C;"
            " Temperatura (C) C;\n")
    for t in times:
        rows = "".join(f"{s} ; {s + 5} ; {t} ; {150 - s / 50 + t} ; {60 - s / 100 + t / 10} ; \n"
                       for s in range(0, 500, 100))
        (out / f"PERFISP-{t}.dat").write_text(f"# Passo de tempo = {t}\n" + head + rows)
    return out


def test_moving_the_instant_replaces_the_curves_data_and_keeps_the_chart(window, tmp_path, qtbot):
    """Perfis: the time slider moves the curves in place (axes, legend and zoom stay); another choice of
    variables draws the chart again."""
    ws = window.results.folders
    window.show_results([_write_instants(tmp_path / "inst")])
    ws.show_view("profiles")
    view = ws.profiles
    view.fixed_range.setChecked(False)
    qtbot.waitUntil(lambda: len(view.times) == 3 and bool(view.plot.named_curves()), timeout=5000)
    variables = view.boxes["production"].variables
    for i in range(variables.count()):
        variables.item(i).setSelected(not variables.item(i).text().startswith(MARK))  # no calculated variable
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 2, timeout=5000)
    curves, axes, generation = view.plot.named_curves(), list(view.plot._axes), view.plot.generation
    assert len(axes) == 1  # bar on the left, °C on the right
    view.slider.setValue(2)
    qtbot.waitUntil(lambda: list(curves[0].getData()[1])[:1] == [170], timeout=5000)  # P at 20 s: 150 + 20
    assert list(curves[1].getData()[1])[:1] == [62]  # T at 20 s: 60 + 2
    assert view.plot.named_curves() == curves and view.plot._axes == axes and view.plot.generation == generation
    variables.item(1).setSelected(False)
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 1, timeout=5000)
    assert view.plot.generation > generation  # another choice: drawn again


def test_profiles_are_read_once_and_kept_until_their_files_change(window, tmp_path, qtbot):
    """Perfis and Perfis pT read each profile file once: a step is drawn at once from memory, going to another view,
    Atualizar and a run writing on read only what is new or changed."""
    from marlim3_ui.ui import tasks

    ws = window.results.folders
    out = _write_instants(tmp_path / "inst")
    window.show_results([out])
    ws.show_view("profiles")
    view = ws.profiles
    qtbot.waitUntil(lambda: len(view.times) == 3 and bool(view.plot.named_curves()), timeout=5000)
    assert ws.store.reads == 3
    curve = view.plot.named_curves()[0]
    view.slider.setValue(2)
    assert list(curve.getData()[1])[:1] == [170]  # drawn at once (P at 20 s), no file read
    ws.show_view("pt")
    qtbot.waitUntil(lambda: len(ws.pt.times) == 3 and bool(ws.pt.plot.named_curves()), timeout=5000)
    ws.show_view("profiles")
    ws.refresh()  # Atualizar, nothing changed
    qtbot.waitUntil(lambda: not tasks.pending(ws), timeout=5000)
    assert ws.store.reads == 3  # Perfis pT and Atualizar read nothing again
    _write_instants(out, times=(30,))  # the run writes another instant
    ws.refresh()
    qtbot.waitUntil(lambda: len(view.times) == 4, timeout=5000)
    assert ws.store.reads == 4  # only the new file
    ws._remove(ws.results.cases[0])
    assert len(ws.store) == 0  # a case removed is forgotten


def test_the_chart_follows_the_slider_while_it_moves():
    """Each move draws at once; while a drawing is still read from the files, only the latest position is drawn
    when it is done (not one drawing per position passed, and no waiting for the slider to stop)."""
    from marlim3_ui.ui.results_page import SliderFollow

    calls = []
    follow = SliderFollow(lambda: calls.append(1))
    follow.moved()
    assert len(calls) == 1  # at once
    follow.drawing(5, reading=True)
    follow.moved()
    follow.moved()
    assert len(calls) == 1  # being read: the latest position waits for it
    follow.done(4)  # an older drawing, replaced by 5
    assert len(calls) == 1
    follow.done(5)
    assert len(calls) == 2 and not follow.reading  # the latest position, once
    follow.done(5)
    assert len(calls) == 2
    follow.drawing(6, reading=True)
    follow.drawing(7, reading=False)  # drawn without reading (another choice): nothing waits for 6
    follow.moved()
    assert len(calls) == 3


# ---------------------------------------------------------------- Importar pasta…


def test_import_folder_dialog_opens_on_pyside_6_11(window, monkeypatch, tmp_path):
    """``findChildren`` with a tuple of types raised TypeError on PySide6 6.11 (Windows report)."""
    chosen = _write_results(tmp_path / "picked")
    seen = []

    def exec_(dlg):
        seen.append(dlg.findChildren(type(dlg)))  # the dialog was built and its views set up
        dlg.selectFile(str(chosen))
        return 1

    monkeypatch.setattr(QFileDialog, "exec", exec_)
    monkeypatch.setattr(QFileDialog, "selectedFiles", lambda dlg: [str(chosen)])
    window.results.folders._import_folders()
    assert seen and [c.path for c in window.results.folders.results.cases] == [chosen]
    window.tools.tplppl._add_folders()  # Ferramentas › Marlim3 → TPL/PPL had the same call
    assert len(seen) == 2


# ---------------------------------------------------------------- the case strip, a failed run


def test_the_open_models_are_on_every_page_but_ferramentas(window, model, qtbot):
    window.open_path(model)
    other = model.with_name("outro.mr3")
    shutil.copy(model, other)
    window.open_path(other)
    strip = window.case_strip
    for page in ("simulation", "results", "generator"):
        window.show_page(page)
        assert strip.isVisible() and strip.count() == 2, page
    window.show_page("tools")
    assert not strip.isVisible()
    window.show_page("models")
    assert not strip.isVisible()  # Modelos has its own tabs
    window.show_page("results")
    strip.setCurrentIndex(0)  # another case, from Resultados: it becomes the active one, the page stays
    assert window.documents.currentIndex() == 0 and window.current_page() == "results"
    qtbot.waitUntil(lambda: [c.path for c in window.results.current.results.cases] == [model.parent / model.stem],
                    timeout=5000)
    assert strip.tabText(0) == window.documents.tabText(0)


def test_a_failed_run_leads_to_its_log(window, model, qtbot, monkeypatch):
    from marlim3_ui.ui.shell import run_menu

    tab = window.open_path(model)
    job = Job(id="j1", input=str(model), output=str(model.parent / model.stem), engine={"id": "x"},
              state="failed")
    monkeypatch.setattr(tab.runs, "current_job", lambda: job)
    monkeypatch.setattr(window.runs, "current_job", lambda: job)
    opened: list[str] = []
    monkeypatch.setattr(run_menu, "show_run", lambda win, job_id: opened.append(job_id))
    tab.runs.runFailed.emit("Simulação falhou: x")
    button = next(b for b in tab.banner.findChildren(QPushButton) if b.text() == tr("run.showLog"))
    button.click()
    assert opened == ["j1"]
    from marlim3_ui.ui.shell import command_bar
    monkeypatch.setattr(command_bar, "show_run", lambda win, job_id: opened.append(job_id))
    window.command_bar.status_chip.clicked.emit()  # the status chip too
    assert opened == ["j1", "j1"]


# ---------------------------------------------------------------- Saída TPL/PPL


def _valid_perfis(out: Path) -> None:
    rows = "".join(f"{t};0.0;0.0;100.0\n{t};10.0;-5.0;95.0\n" for t in (0, 60))
    (out / "PERFISP-0.dat").write_text(
        "PERFISP\nTempo (s);Comprimento (m) Fronteira F;Elevacao (m) F;Pressao (kgf/cm2) F\n" + rows)


def test_saida_tplppl_converts_the_models_results_or_says_why_not(window, model, qtbot):
    svc = services()
    msgs: list[tuple[str, str]] = []
    svc.problem.connect(lambda _about, m: msgs.append(("error", m)))
    svc.notice.connect(lambda m: msgs.append(("notice", m)))
    out = model.parent / model.stem
    for f in out.glob("*.dat"):
        f.unlink()
    tab = window.open_path(model)
    _settle(300)
    tab.runs.export_tplppl(window)  # no results yet: it said nothing and did nothing
    assert msgs and msgs[-1][0] == "error" and str(out) in msgs[-1][1]
    _valid_perfis(out)  # a run wrote them a moment ago: read now, not at the next poll
    tab.runs.export_tplppl(window)
    ppl = model.parent / f"{model.stem}.ppl"  # beside the model (.mr3), not in the results folder
    qtbot.waitUntil(lambda: not svc.tplppl_busy and ppl.exists(), timeout=5000)
    assert msgs[-1][0] == "notice" and str(model.parent) in msgs[-1][1] and not (out / ppl.name).exists()
    ppl.unlink()
    window.show_results([])  # Resultados › Múltiplos resultados: the selected case
    m = window.results.folders
    m.add_folders([out])
    _settle(300)
    m.cases_list.setCurrentRow(0)
    m.tplppl_btn.click()
    qtbot.waitUntil(lambda: not svc.tplppl_busy and ppl.exists(), timeout=5000)


# ---------------------------------------------------------------- steady state, speed, model folder


def _write_steady(out: Path) -> Path:
    """What a steady-state run writes: profiles at one instant and the summary, no trends."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "PERFISP-0.dat").write_text("Comprimento (m) F;Tempo (s);Pressao (bar) C;\n0;0;100;\n50;0;90;\n")
    (out / "resumoPermanente.dat").write_text(
        " Standard dead oil flow rate (Sm3/d); P_ANM (kgf/cm2);\n4908.29 ; 64.5303 ; \n"
        "Volume de liquido a montante da Master1 a P&T= 21.1866 (m3); \n")
    return out


def test_steady_state_cases_open_on_resumo_permanente_with_dados_only(window, tmp_path, qtbot):
    page = window.results
    window.show_results([_write_steady(tmp_path / "permanente")])
    ws = page.folders
    assert ws.current_view() == "summary" and page.view_switch.value() == "summary"
    model = ws.summary.details.model
    qtbot.waitUntil(lambda: model.rowCount() == 3, timeout=5000)  # two columns and the volume line
    assert model.data(model.index(2, 0)).startswith("Volume de liquido") and model.data(model.index(2, 2)) == "m3"
    assert [k for _sp, k in workspace_panes(ws)] == ["timeline", "cases", "details"]  # no chart, no options
    assert not ws.top.panes["timeline"].isHidden()  # the timeline stays
    ws.show_view("trends")
    ws.add_folders([_write_results(tmp_path / "transiente")])
    assert ws.current_view() == "trends"  # chosen by hand: kept while a transient case joins
    ws.show_view("summary")
    ws.only_case(ws.results.cases[1])  # a transient case alone: Tendências
    assert ws.current_view() == "trends"


def _write_vfp(out: Path) -> Path:
    """What a VFP run writes (``tipoAP`` 1, ``vfp`` 0): the generic table, an IMEX wellhead-temperature table and
    an empty trend; Psep × BSW × liquid rate, one case failed."""
    out.mkdir(parents=True, exist_ok=True)
    cases = [(p, b, q) for q in (2000, 4000) for b in (0, 0.5) for p in (20, 70)]
    bhp = [300 + p + 100 * b + q / 100 for p, b, q in cases]
    bhp[3] = -1e10
    rows = [f"{p:g} ;{b:g} ;{q:g} ;{v:g}" for (p, b, q), v in zip(cases, bhp)]
    (out / "tabelaGenericaAP.dat").write_text(
        " Pressao Separador ; BSW fluido 0 ; indice Fonte Liquido = 0 Vazao de Liquido ;" + "\n".join(rows) + "\n")
    wht = "".join(f"  1  1  {30 + i}  {31 + i}\n" for i in range(0, 8, 2))
    (out / "whtsIMEX.imx").write_text("*WHT\n**   WCUT   QLIQ  WHT1    WHT2    [C]\n" + wht)
    (out / "TENDP-AP-0.dat").write_text("# Cell index = 0\n SA sequence ; Time (s) ;\n")
    return out


def test_parametric_analysis_draws_a_family_of_curves_and_lists_every_case(window, tmp_path, qtbot):
    from marlim3_ui.ui.results_parametric import MAX_CURVES

    page = window.results
    window.show_results([_write_vfp(tmp_path / "vfp")])
    ws = page.folders
    assert ws.current_view() == "parametric" and page.view_switch.value() == "parametric"  # opens on it
    view = ws.parametric
    qtbot.waitUntil(lambda: view.table is not None and bool(view.plot.named_curves()), timeout=5000)
    assert view.table.cases == 8 and view.table.format == "IMEX"
    assert view.x_axis.currentData() == 2  # the liquid rate, as on a VFP curve
    assert [view.result.itemData(i) for i in range(view.result.count())] == ["bhp", "wht"]
    # Psep draws all its values (the family), BSW holds its first one
    assert view.chosen_values(0) == [20, 70] and view.chosen_values(1) == [0]
    curves = view.plot.named_curves()
    assert [c.name() for c in curves] == ["Pressao Separador = 20 kgf/cm2", "Pressao Separador = 70 kgf/cm2"]
    xs, ys = curves[0].getData()
    assert list(xs) == [2000, 4000] and list(ys) == [340, 360]
    assert "8" in view.status.text() and main_window_tr("parametric.failed", count=1) in view.status.text()
    view.lists[1].item(1).setCheckState(Qt.CheckState.Checked)  # both BSW values: four curves
    assert len(view.plot.named_curves()) == 4 and view.plot.named_curves()[3].name().endswith("BSW fluido 0 = 0.5")
    assert math.isnan(view.plot.named_curves()[3].getData()[1][0])  # the failed case: a gap
    view.result.setCurrentIndex(1)
    assert list(view.plot.named_curves()[0].getData()[1]) == [30, 34]
    view.x_axis.setCurrentIndex(view.x_axis.findData(0))  # Psep on X: lists for BSW and the rate
    assert sorted(view.lists) == [1, 2] and view.plot.named_curves()
    model = view.details.model
    assert model.rowCount() == 8 and model.columnCount() == 6  # case, three parameters, BHP, WHT
    assert model.headerData(4, Qt.Orientation.Horizontal) == main_window_tr("parametric.result.bhp") + " (kgf/cm2)"
    assert MAX_CURVES >= 4
    assert any(k == "controls" for _sp, k in workspace_panes(ws))
    ws.show_view("trends")
    assert ws.current_view() == "trends"  # chosen by hand: kept


def test_parametric_analysis_of_a_standard_run_draws_results_against_a_parameter(window, tmp_path, qtbot):
    from marlim3_ui.tests.test_parametric import write_standard

    page = window.results
    window.show_results([write_standard(tmp_path / "padrao")])
    ws = page.folders
    assert ws.current_view() == "parametric"
    view = ws.parametric
    qtbot.waitUntil(lambda: view.table is not None and bool(view.plot.named_curves()), timeout=5000)
    assert view.table.mode == "standard" and "tipoAP 0" in view.status.text()
    assert view.result.currentData() == "P_INI_TUB (kgf/cm2)" and view.x_axis.currentData() == 1  # the liquid rate
    curves = view.plot.named_curves()
    assert [c.name() for c in curves] == ["Pressao Separador = 20 kgf/cm2", "Pressao Separador = 70 kgf/cm2"]
    assert list(curves[0].getData()[1]) == [340, 360] and math.isnan(curves[1].getData()[1][1])  # case 3 failed
    assert view.details.model.rowCount() == 4 and view.details.model.columnCount() == 6


def test_parametric_profiles_draw_the_cases_checked_in_the_cases_table(window, tmp_path, qtbot):
    from marlim3_ui.tests.test_parametric import write_standard

    ws = window.results.folders
    window.show_results([write_standard(tmp_path / "padrao")])
    ws.show_view("parametric-profiles")
    assert ws.current_view() == "parametric-profiles"
    view = ws.parametric_profiles
    qtbot.waitUntil(lambda: view.table is not None and len(view.plot.named_curves()) == 2, timeout=5000)
    t = view.cases
    assert t.rowCount() == 4 and t.columnCount() == 4  # case, the two swept parameters, run
    assert t.horizontalHeaderItem(1).text() == "Pressao Separador (kgf/cm2)"
    assert t.item(3, 3).text() == main_window_tr("parametric.failedCase")
    assert view.drawn == [0, 1]  # the separator pressures at the first liquid rate
    first = view.plot.named_curves()[0]
    xs, ys = first.getData()
    assert first.name() == "#0 · Pressao Separador = 20 kgf/cm2" and xs[0] == 50 and ys[0] == 320
    assert not t.item(0, 0).icon().isNull() and t.item(2, 0).icon().isNull()  # the colour of the drawn cases
    t.item(2, 0).setCheckState(Qt.CheckState.Checked)  # several cases at once
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 3, timeout=5000)
    assert view.plot.named_curves()[2].name() == "#2 · Pressao Separador = 20 kgf/cm2 · Vazao de Liquido 0 = 4000 Sm3/d"
    view.only_drawn.setChecked(True)
    assert [t.isRowHidden(r) for r in range(4)] == [False, False, False, True]
    view.none_btn.click()
    qtbot.waitUntil(lambda: not view.plot.named_curves(), timeout=5000)
    view.only_drawn.setChecked(False)
    view.all_btn.click()  # every case that ran
    assert view.drawn == [0, 1, 2]
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 3, timeout=5000)
    qtbot.waitUntil(lambda: view.details.model.rowCount() == 10, timeout=5000)  # Data: a drawn case's profile


def _write_pt(out: Path) -> Path:
    """A production profile with pressure (bar) and temperature at the cell centres, three instants."""
    out.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"{s};{s + 5};{t};{200 - s / 50 - t / 100};{60 - s / 200 + t / 100};\n"
                   for t in (0, 100, 200) for s in range(0, 5000, 1000))
    (out / "PERFISP-0.dat").write_text(
        "Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (bar) C;Temperatura (C) C;\n" + rows)
    return out


def test_pt_profiles_draw_pressure_against_temperature_with_a_hydrate_curve_and_a_constant_line(
        window, tmp_path, qtbot):
    from marlim3_ui.core import library as lib
    from marlim3_ui.core.i18n import set_language

    prefs = services().prefs
    prefs.set(pref.LIBRARY_FOLDER, str(tmp_path / "biblioteca"))
    lib.save_profile(tmp_path / "biblioteca", lib.Profile("hydrate", "Envoltória", [0, 20], [10, 100]))
    ws = window.results.folders
    window.show_results([_write_pt(tmp_path / "pt")])
    ws.show_view("pt")
    view = ws.pt
    qtbot.waitUntil(lambda: len(view.times) == 3 and bool(view.plot.named_curves()), timeout=5000)
    curve = view.plot.named_curves()[0]
    xs, ys = curve.getData()
    assert list(xs) == [60, 55, 50, 45, 40] and list(ys) == [200, 180, 160, 140, 120]  # P against T, at 0 s
    assert view.plot.getPlotItem().getAxis("bottom").labelText == main_window_tr("results.pt.temperature")
    view.slider.setValue(2)  # the time slider, as in Perfis
    qtbot.waitUntil(lambda: list(view.plot.named_curves()[0].getData()[0])[:1] == [62], timeout=5000)
    assert view.plot.named_curves()[0] is curve  # the same curve, its data replaced
    assert view.hydrate.itemText(1) == "Envoltória"
    view.hydrate.setCurrentIndex(1)
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 2, timeout=5000)
    hydrate = view.plot.named_curves()[1]
    assert hydrate.opts["pen"].style() == Qt.PenStyle.DashLine
    hx, hy = hydrate.getData()
    assert list(hx) == [0, 20] and list(hy) == pytest.approx([9.80665, 98.0665])  # kgf/cm² as bar, the profile's unit
    view.slider.setValue(0)
    qtbot.waitUntil(lambda: list(view.plot.named_curves()[0].getData()[0])[:1] == [60], timeout=5000)
    assert view.plot.named_curves()[1] is hydrate  # the hydrate curve stays while the instant moves
    assert prefs.get(pref.RESULTS_PT_HYDRATE).endswith("Envoltória.json")  # remembered
    assert not view.constant_lines and not view.constant_t.isEnabled()
    view.constant.setChecked(True)
    view.constant_t.setValue(35)
    qtbot.waitUntil(lambda: bool(view.constant_lines) and view.constant_lines[0].value() == 35, timeout=5000)
    line = view.constant_lines[0]
    assert line.angle == 90 and line.pen.style() == Qt.PenStyle.DashLine
    assert line.label.toPlainText() == "TCD" and view.constant_name.text() == ""  # the default, in Portuguese
    set_language("en")
    try:
        assert main_window_tr("results.pt.constantDefault") == "WAT"
    finally:
        set_language("pt-BR")
    view.constant_name.setText("TIAC")
    qtbot.waitUntil(lambda: bool(view.constant_lines) and view.constant_lines[0].label.toPlainText() == "TIAC",
                    timeout=5000)
    assert prefs.get(pref.RESULTS_PT_CONSTANT_NAME) == "TIAC" and prefs.get(pref.RESULTS_PT_CONSTANT_T) == 35


def test_pt_profiles_fixed_scale_holds_the_pressure_of_the_whole_run(window, tmp_path, qtbot):
    ws = window.results.folders
    window.show_results([_write_pt(tmp_path / "pt")])  # pressures from 118 to 200 bar over the three instants
    ws.show_view("pt")
    view = ws.pt
    qtbot.waitUntil(lambda: len(view.times) == 3 and bool(view.plot.named_curves()), timeout=5000)

    def at(index: int, on: bool) -> tuple[float, ...]:
        view.fixed_range.setChecked(on)
        view.slider.setValue(index)
        _settle(300)
        return tuple(round(v, 6) for v in view.plot.getPlotItem().getViewBox().viewRange()[1])

    assert view.fixed_range.isChecked()  # on by default
    fixed = at(0, True)
    assert at(2, True) == fixed and 100 < fixed[0] < 118 and 200 < fixed[1] < 218
    assert at(0, False) != at(2, False)  # fitting each instant, the axis moves
    assert services().prefs.get(pref.RESULTS_PT_FIXED_RANGE) is False  # remembered, apart from Perfis'
    assert services().prefs.get(pref.RESULTS_FIXED_RANGE) is True


def main_window_tr(key: str, **kw) -> str:
    return tr(key, **kw)


def test_resultados_hides_pastas_even_when_left_open(window):
    services().prefs.set(pref.PANE_COLLAPSED.of("results.linked"), [])  # shown in an earlier session
    from marlim3_ui.ui.results_page import ResultsPage

    page = ResultsPage(window.docs, window)
    assert page.current.split.is_collapsed("cases") and not page.folders.split.is_collapsed("cases")


def test_a_folder_of_six_hundred_results_opens_quickly(tmp_path):
    out = tmp_path / "grande"
    out.mkdir()
    header = "# Rotulo = P # Comprimento (m) = 1\nTempo (s);Pressao (bar) F;Temperatura (C) F;\n"
    body = "".join(f"{t};{t / 3:.6e};{t / 7:.6e};\n" for t in range(2000))  # a long file: only its head is read
    for i in range(600):
        (out / f"TENDP-{i}.dat").write_text(header + body)
    started = time.perf_counter()
    case = rs.ResultSet()
    case.add_folder(out)
    positions = rs.trend_positions(case.cases[0], "production")
    assert len(positions) == 600 and positions[0].label == "P" and positions[0].length == 1
    assert time.perf_counter() - started < 5  # ~0.1 s here; minutes on Windows before (a realpath per file pair)
    head = rs.dat.read_header(out / "TENDP-0.dat")
    assert len(head.rows) == 1 and [c.name for c in head.columns][:2] == ["Tempo (s)", "Pressao (bar) F"]


def test_tplppl_goes_beside_the_model(tmp_path):
    from marlim3_ui.core import results as results_mod

    folder = tmp_path / "estudo"
    model = folder / "caso.mr3"
    out = folder / "caso"
    out.mkdir(parents=True)
    model.write_text("{}")
    assert results_mod.input_model(out) == model  # the sibling model
    other = tmp_path / "outro" / "base.mr3"
    other.parent.mkdir()
    other.write_text("{}")
    elsewhere = tmp_path / "copiados"
    elsewhere.mkdir()
    (elsewhere / "TENDP-1.dat").write_text(f"# Rotulo = A # arquivo = {other}\nTempo (s);P (bar) F;\n0;1;\n")
    assert results_mod.input_model(elsewhere) == other  # named in the DAT header
    (elsewhere / results_mod.MANIFEST_FILE).write_text(json.dumps({"input": str(model)}))
    assert results_mod.input_model(elsewhere) == model  # the run's manifest first
    assert results_mod.input_model(tmp_path / "copiados" / "nada") is None


def test_command_bar_opens_the_models_folder(window, model, monkeypatch):
    from marlim3_ui.ui import document_parts

    action = window.commands.action("model.reveal")  # Mostrar na pasta: also the command bar's folder icon
    assert not action.isEnabled()  # no model open
    window.open_path(model)
    QApplication.processEvents()
    assert action.isEnabled() and window.command_bar.widgetForAction(action) is not None
    opened = []
    monkeypatch.setattr(document_parts.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    action.trigger()
    assert [Path(p) for p in opened] == [model.parent]
