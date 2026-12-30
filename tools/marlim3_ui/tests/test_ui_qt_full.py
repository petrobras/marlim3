"""Widget tests of the full-specification tabs (pytest-qt, offscreen).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_qt_full.py``
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QEvent, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QMessageBox  # noqa: E402

from marlim3_ui.core import settings as settings_mod  # noqa: E402
from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.core import study as st  # noqa: E402
from marlim3_ui.core import tplppl  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui import tree_actions  # noqa: E402
from marlim3_ui.ui.launcher import launch  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.run_controller import export_tplppl  # noqa: E402
from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"


def _folders(window):
    """Resultados › Múltiplos resultados (folders added by hand), shown."""
    window.show_page("results")
    window.results.workspaces.setCurrentWidget(window.results.folders)
    return window.results.folders


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"full-{tmp_path.name}")
    theme.apply(app, theme.DARK)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())  # fresh windows, closed tabs and tasks per test
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():  # closed windows are not deleted by Qt: free them
        if isinstance(w, MainWindow):
            w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    ctx.tasks.shutdown()
    install(AppContext())  # nothing of this test reaches the next


@pytest.fixture
def window(qtbot, prefs, monkeypatch):
    w = MainWindow(prefs)
    qtbot.addWidget(w)
    w.resize(1500, 900)
    w.show()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))
    return w


@pytest.fixture
def model(tmp_path):
    dst = tmp_path / "case" / DEMO.name
    dst.parent.mkdir()
    shutil.copy(DEMO, dst)
    return dst


# ---------------------------------------------------------------- navigation


def test_center_starts_in_simulation_and_document_opens_in_edit(window, model):  # A01
    assert window.current_page() == "simulation"
    assert [window.activity.buttons[n].toolTip()
            for n in ("models", "simulation", "results", "generator", "tools", "settings")
            ] == ["Modelos", "Simulação", "Resultados", "Parametrização/VFP", "Ferramentas", "Preferências"]
    window.open_path(model)
    assert window.current_page() == "models" and window.current_tab().current_view() == "overview"
    assert window.current_tab().tree.proxy.rowCount() > 5  # Árvore and Edição sit beside the XY


def test_language_switch_retranslates_every_tab(window, model):
    window.open_path(model)
    window.set_language("en")
    tab = window.current_tab()
    assert tab.view_buttons["table"].text() == "Table" and tab.view_buttons["text"].text() == "Text"
    assert window.bottom.tabs.tabText(1) == "Runs"
    assert window.activity.buttons["simulation"].toolTip() == "Simulation"
    en = i18n.catalogue("en")  # widgets that used to be reached by hand-written chains hear the event too
    assert tab.inspector.title.text() == en["inspector.title"] and tab.table.title.text() == en["table.title"]
    assert window.results.folders.cases_panel.title.text() == en["results.cases"]
    window.set_language("pt-BR")
    assert window.activity.buttons["simulation"].toolTip() == "Simulação"


# ---------------------------------------------------------------- Edição


def test_text_view_consolidates_before_save(window, model):
    window.open_path(model)
    view = window.current_tab().text
    window.current_tab().show_view("text")
    text = view.edit.toPlainText().replace('"sistema": "MULTIFASICO"', '"sistema": "INJETOR"', 1)
    view.edit.setPlainText(text)  # typed; the 350 ms consolidation has not run yet
    assert view.has_pending
    assert window.save()
    assert json.loads(model.read_text(encoding="utf-8"))["sistema"] == "INJETOR"


def test_text_view_never_replaces_pending_typing_silently(window, model):
    window.open_path(model)
    view = window.current_tab().text
    view.edit.setPlainText(view.edit.toPlainText() + " ")
    assert view.has_pending
    window.docs.edit_text("/sistema", "INJETOR")  # a concurrent edit from the table
    assert view.take_btn.isVisible() or view._conflict
    assert view.edit.toPlainText().endswith(" ")  # my text is still there
    view._take_external()
    assert '"INJETOR"' in view.edit.toPlainText()


def test_invalid_json_stays_editable_in_text(window, tmp_path):  # A05
    f = tmp_path / "bad.mr3"
    f.write_text('{"a": 1, "a": 2}')
    window.open_path(f)
    view = window.current_tab().text
    assert view.edit.toPlainText() == '{"a": 1, "a": 2}'
    assert view.status.kind() == "error"
    view.edit.setPlainText('{"a": 2}')
    view.flush()
    assert window.docs.doc.visual_ok and window.current_tab().tree.proxy.rowCount() == 1


def test_problems_list_and_navigation_to_text(window, tmp_path):
    f = tmp_path / "p.mr3"
    f.write_text(json.dumps({"sistema": "MULTIFASICO", "dutosProducao": [{"id": 0, "idCorte": 9}]}, indent=2))
    window.open_path(f)
    problems = window.bottom.problems
    assert problems.count > 0
    item = problems.topLevelItem(0)
    problems._go(item)
    assert window.current_tab().current_view() == "text"


def test_resumo_warns_when_a_wellhead_valve_is_far_from_the_wells_ducts(window, model):
    tab = window.open_path(model)
    tab.show_view("summary")

    def warnings() -> list[QLabel]:
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        return [lb for lb in tab.summary.findChildren(QLabel) if "⚠" in lb.text()]

    assert not warnings()
    assert i18n.tr("summary.wellhead") not in tab.summary.label.text()  # the ducts tell where the well ends
    tab.docs.set_values([("/master1/comprimentoMedido", 2500)])
    QApplication.processEvents()
    (warning,) = warnings()
    assert i18n.tr("summary.valveFar.end", valve="master1", at="2500.0", well="1000.0",
                   distance="1500.0") in warning.text()
    warning.linkActivated.emit("/master1")  # a click leads to the valve
    assert tab.docs.selection == "/master1"
    ducts = tab.docs.value["dutosProducao"]
    bare = [{k: v for k, v in d.items() if k not in ("idFormacao", "acoplamentoTermico")} for d in ducts]
    tab.docs.set_values([("/dutosProducao", bare)])
    tab.show_view("summary")  # the click left it
    QApplication.processEvents()
    assert not warnings()  # no duct tells: the valve does, and the card says so
    assert i18n.tr("summary.noWell.byValve", valve="master1", at="2500.0") in tab.summary.label.text()


def test_summary_sections_and_sort(window, model):
    window.open_path(model)
    window.current_tab().show_view("summary")  # hidden views refresh when shown
    text = window.current_tab().summary.label.text()
    assert "MULTIFASICO" in text and f"{i18n.tr('summary.well')}: 1000.0 m · 32.43 m³" in text
    assert f"{i18n.tr('summary.annulus')}: 800.0 m · 55.94 m³" in text
    view = window.current_tab().summary
    links = [lb for lb in view.findChildren(QLabel) if "href='/" in lb.text()]
    equipment = next(lb for lb in links if "<br>" in lb.text() or "·" in lb.text())
    first = equipment.text().split("href='")[1].split("'")[0]
    equipment.linkActivated.emit(first)
    assert window.docs.selection == first
    window.current_tab().show_view("summary")
    sections = window.current_tab().sections
    window.current_tab().show_view("sections")
    assert sections.table.rowCount() == 5 and len(sections.drawing.radii) == 5
    sections._open(1, 0)
    assert window.docs.selection == "/secaoTransversal/1"
    assert window.current_tab().current_view() == "table"
    rev = window.docs.doc.revision
    window.docs.sort_by_schema()
    assert window.docs.doc.revision >= rev  # explicit action only


def test_full_xy_projections_colours_and_export(window, model, tmp_path):
    window.open_path(model)
    xy = window.current_tab().xy
    assert window.current_tab().current_view() == "overview"  # the full XY lives in Visão Geral
    for proj in range(xy.projection.count()):
        xy.projection.setCurrentIndex(proj)
        assert xy.xy._ends  # every projection draws the ducts
    for c in range(xy.color.count()):
        xy.color.setCurrentIndex(c)
    xy.cells_cb.setChecked(True)
    xy.serv_cb.setChecked(False)
    assert all(i.accessory.line == "production" for i in xy.xy.icons)
    out = tmp_path / "xy.png"
    xy.xy.export_image(str(out))
    assert out.stat().st_size > 1000
    assert xy.ambient.plot.listDataItems() or xy.ambient.plot.getPlotItem().items


def test_full_xy_compact_toolbar(window, model):
    window.open_path(model)
    xy = window.current_tab().xy
    assert xy.more_btn.menu() is xy.more_menu  # the rarer options live under ⋯
    assert [a.text() for a in xy.more_menu.actions()] == [xy.mirror_cb.text(), xy.cells_cb.text(), xy.equal_cb.text()]
    xy.equal_cb.setChecked(True)
    assert xy.options.equal_scale and xy.xy.vb.state["aspectLocked"]
    menu = xy.xy.plot.build_menu()  # the chart menu offers the same check
    assert xy.cells_cb in menu.actions()
    xy.xy.vb.setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
    xy.fit_btn.click()
    assert xy.xy.vb.viewRange()[1][0] < -100  # fitted to the geometry again (the line goes down to about -1500 m)


def test_full_xy_toolbar_follows_a_language_change(window, model, qtbot):
    from marlim3_ui.ui import live

    window.open_path(model)
    xy = window.current_tab().xy
    try:
        live.set_language("en")
        qtbot.waitUntil(lambda: xy.prod_cb.text() == "Production")
        assert xy.projection_label.text() == "Projection" and xy.color.itemText(0) == "Line"
        assert xy.cells_cb.text() == "Cell boundaries" and xy.more_btn.accessibleName() == "More view options"
    finally:
        live.set_language("pt-BR")
    qtbot.waitUntil(lambda: xy.prod_cb.text() == i18n.tr("xy.production"))


def test_table_units_in_headers_and_problems_on_cells(window, model):
    tab = window.open_path(model)
    tab.open_table("/dutosProducao")
    m = tab.table.model
    headers = [m.headerData(c, Qt.Horizontal) for c in range(m.columnCount())]
    assert "angulo (rad)" in headers and "xCoor (m)" in headers and "id" in headers
    col = headers.index("angulo (rad)")
    assert m.data(m.index(0, col), Qt.DecorationRole) is None
    text = tab.docs.doc.text
    start = text.index('"angulo"')
    end = text.index(",", start)
    assert tab.docs.set_document_text(text[:start] + '"angulo": "reto"' + text[end:])
    tab.open_table("/dutosProducao")
    m = tab.table.model
    assert m.problems("/dutosProducao/0/angulo")
    assert m.data(m.index(0, col), Qt.DecorationRole) is not None
    assert i18n.tr("table.problem") in m.data(m.index(0, col), Qt.ToolTipRole)
    font = m.data(m.index(0, col), Qt.FontRole)  # bold red, as defaults are italic; the model still runs
    assert font is not None and font.bold()
    assert m.data(m.index(0, col), Qt.ForegroundRole).name() == theme.tokens().status("error").lower()
    assert m.data(m.index(1, col), Qt.FontRole) is None or not m.data(m.index(1, col), Qt.FontRole).bold()


def test_single_object_tables_show_the_unit_beside_each_key(window, model):
    tab = window.open_path(model)
    tab.open_table("/dutosProducao/0")
    m = tab.table.model
    assert m.layout.mode == "object"
    keys = [m.data(m.index(r, 0), Qt.ItemDataRole.EditRole) for r in range(m.rowCount())]
    row = keys.index("angulo")
    assert m.data(m.index(row, 0)) == "angulo (rad)"  # displayed with the unit, copied without it
    assert m.data(m.index(keys.index("id"), 0)) == "id"


def test_tree_menu_activate_only_with_boolean_ativo(window, tmp_path):  # A15
    f = tmp_path / "m.mr3"
    f.write_text(json.dumps({"sistema": "MULTIFASICO", "ipr": [{"ativo": True}], "fonteGas": [{"x": 1}]}))
    window.open_path(f)

    def labels(ptr):
        return [a.text() for a in tree_actions.build_menu(window, window.docs, ptr, overview=False).actions()]

    assert "Desativar" in labels("/ipr/0")
    assert "Ativar" not in labels("/fonteGas/0") and "Desativar" not in labels("/fonteGas/0")
    window.docs.toggle_active("/ipr/0")
    assert window.docs.doc.value["ipr"][0]["ativo"] is False


def test_add_key_from_schema_only_missing(window, model, monkeypatch):  # A14
    window.open_path(model)
    captured = {}

    class FakeChooser:
        def __init__(self, title, options, parent=None):
            captured["keys"] = [o.key for o in options]

        def exec(self):
            return True

        def selected_key(self):
            return "saidaClassica"

    monkeypatch.setattr(tree_actions, "PropertyChooser", FakeChooser)
    present = set(window.docs.doc.value["configuracaoInicial"])
    tree_actions.add_from_schema(window, window.docs, "/configuracaoInicial", root_objects=False)
    assert captured["keys"] and not present & set(captured["keys"])
    assert window.docs.doc.value["configuracaoInicial"]["saidaClassica"] is False  # schema default


def test_copy_between_windows_keeps_key_without_saving(window, prefs, model, tmp_path, qtbot):  # A16
    other_file = tmp_path / "other.mr3"
    other_file.write_text(json.dumps({"sistema": "MULTIFASICO", "dutosProducao": []}, indent=2))
    window.open_path(model)
    tree_actions.copy_item(window.docs, "/fonteGasLift")
    other = MainWindow(prefs)
    qtbot.addWidget(other)
    other.open_path(other_file)
    tree_actions.paste_item(other, other.docs, "")
    value = other.docs.doc.value
    assert value["fonteGasLift"] == json.loads(DEMO.read_text())["fonteGasLift"]
    assert other.docs.doc.dirty and "fonteGasLift" not in json.loads(other_file.read_text())


def test_paste_into_root_without_key_asks_name(window, model, monkeypatch):
    window.open_path(model)
    QGuiApplication.clipboard().setText('{"k": 1}')
    services().clipboard.remember("something else", "x")
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("novaChave", True)))
    tree_actions.paste_item(window, window.docs, "")
    assert window.docs.doc.value["novaChave"] == {"k": 1}


# ---------------------------------------------------------------- Simulação


FAKE = """#!{python}
import os, sys, time
args = sys.argv[1:]
if "-h" in args:
    print("Marlim3 versao 9.9\\n -i entrada\\n -d saida\\n -o log\\n -p deps")
    sys.exit(0)
opt = dict(zip(args[::2], args[1::2]))
open(os.path.join(opt["-d"], "TENDP-1.dat"), "w").write("Tempo (s);P (bar) F\\n0;1\\n")
open(opt["-o"], "w").write("ok\\n")
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
"""


def _engine(tmp_path, eid):
    exe = tmp_path / f"eng-{eid}" / "Marlim3"
    exe.parent.mkdir()
    exe.write_text(FAKE.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return settings_mod.Engine(eid, eid.upper(), str(exe), default=eid == "a")


def test_two_engines_write_sibling_folders(window, model, tmp_path, qtbot):  # A25
    if sys.platform.startswith("win"):
        pytest.skip("POSIX fake engine")
    engines = [_engine(tmp_path, "a"), _engine(tmp_path, "b")]
    services().apply_settings(settings_mod.Settings(engines=engines))
    started = []
    launch(window, [model], engines, started.extend)
    qtbot.waitUntil(lambda: len(started) == 2, timeout=10000)
    qtbot.waitUntil(lambda: all(services().jobs.jobs[j.id].state == "completed" for j in started), timeout=20000)
    outs = sorted(Path(j.output).name for j in started)
    assert outs == ["producaoSimplificado_a", "producaoSimplificado_b"]


def test_batch_tab_adds_without_duplicates_and_status_filter(window, model, tmp_path, qtbot):
    sim = window.simulation
    services().add_to_batch([model, model, tmp_path / "missing.mr3"])
    assert sim.vm.batch.rowCount() == 1
    sim.batch_list.selectAll()
    sim.batch_panel.remove_selected()
    assert services().batch() == []
    assert sim.filter.currentData() == "all" and sim.vm.runs.filter == "all"  # every run shown by default


def test_logs_tab_reads_job_logs(window, model, tmp_path, qtbot):
    if sys.platform.startswith("win"):
        pytest.skip("POSIX fake engine")
    eng = _engine(tmp_path, "a")
    services().apply_settings(settings_mod.Settings(engines=[eng]))
    started = []
    launch(window, [model], [eng], started.extend)
    qtbot.waitUntil(lambda: bool(started) and services().jobs.jobs[started[0].id].state == "completed",
                    timeout=20000)
    window.show_page("simulation")
    window.simulation.show_log(started[0].id)
    assert window.simulation.log_file.count() >= 1
    window.simulation.log_filter.setText("OK")
    window.simulation.log_panel.refresh()
    assert "ok" in window.simulation.log_view.toPlainText()


# ---------------------------------------------------------------- Resultados


def _write_case(root: Path, name: str, time_values=(1.5, 3.25)) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "TENDP-1.dat").write_text("# Rotulo = PDG\n# Comprimento (m) = 100\nTempo (s);Pressao (bar) F;\n"
                                   "0;10;\n60;11;\n")
    rows = "".join(f"0;50;{t};{10 + i};\n100;150;{t};{9 + i};\n" for i, t in enumerate(time_values))
    (d / "PERFISP-0.dat").write_text("Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (bar) C;\n" + rows)
    (d / "resumoPermanente.dat").write_text("Q (m3/d);P (bar);\n1;2;\nRGO = 150\n")
    return d


def test_results_accumulate_and_plot_trends(window, tmp_path, qtbot):  # A29
    a = _write_case(tmp_path / "res", "a")
    b = _write_case(tmp_path / "res", "b", (2.0,))
    page = _folders(window)
    page.add_folders([a])
    page.add_folders([tmp_path / "res"])
    assert [c.path for c in page.results.cases] == [a, b]
    window.show_page("results")
    page.tabs.setCurrentWidget(page.trends)
    page.update_views()
    qtbot.waitUntil(lambda: bool(page.trends.plot.getPlotItem().listDataItems()), timeout=5000)
    names = [i.name() for i in page.trends.plot.getPlotItem().listDataItems()]
    assert any("PDG" in n and "a" in n for n in names) and any("b" in n for n in names)


def test_profiles_nearest_instant_and_stale_responses(window, tmp_path, qtbot, monkeypatch):  # A31, A32
    a = _write_case(tmp_path / "res", "a", (1.5, 3.25))
    b = _write_case(tmp_path / "res", "b", (2.0,))
    page = _folders(window)
    page.add_folders([a, b])
    window.show_page("results")
    page.tabs.setCurrentWidget(page.profiles)
    prof = page.profiles
    qtbot.waitUntil(lambda: prof.times == [1.5, 2.0, 3.25], timeout=5000)
    real_get = page.store.get

    def slow_get(case, path, t):
        if t == 1.5:
            time.sleep(0.6)  # the older request answers last
        return real_get(case, path, t)

    monkeypatch.setattr(page.store, "peek", lambda *_a: None)  # as when the run is too large to keep in memory
    monkeypatch.setattr(page.store, "get", slow_get)
    prof.slider.setValue(0)
    prof.draw()
    prof.slider.setValue(2)
    prof.draw()
    qtbot.wait(1500)
    names = [i.name() for i in prof.plot.getPlotItem().listDataItems()]
    assert any("t=2.0 s (-1.2 s)" in n for n in names)  # nearest instant of case b, with the difference
    assert not any("1.5" in n for n in names)  # the stale answer did not replace the new selection


def test_summary_metrics(window, tmp_path, qtbot):
    a = _write_case(tmp_path / "res", "a")
    page = _folders(window)
    page.add_folders([a])
    page.tabs.setCurrentWidget(page.summary)
    page.update_views()
    model = page.summary.details.model  # vertical: one variable per row, then the "name = value" lines
    qtbot.waitUntil(lambda: model.rowCount() == 3, timeout=5000)
    assert model.columnCount() == 3
    assert [model.data(model.index(0, c)) for c in range(3)] == ["Q", "1", "m3/d"]
    assert model.data(model.index(2, 0)) == "RGO" and model.data(model.index(2, 1)) == "150"
    assert model.headerData(1, Qt.Horizontal) == "Valor"


def _write_service(case: Path) -> None:
    (case / "TENDG-1.dat").write_text("# Rotulo = Gas lift\n# Comprimento (m) = 50\nTempo (s);Pressao (bar) F;\n"
                                      "0;80;\n60;81;\n")
    (case / "PERFISG-0.dat").write_text("Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (bar) C;\n"
                                        "0;50;1.5;70;\n100;150;1.5;69;\n")


def _choose_first(qtbot, box):
    """Serviço starts with nothing selected; choosing a variable in its list draws it."""
    qtbot.waitUntil(lambda: box.variables.count() > 0, timeout=5000)
    assert not box.variables.selectedItems()
    box.variables.item(0).setSelected(True)


def test_trends_plot_production_and_service_together_or_stacked(window, tmp_path, qtbot):
    a = _write_case(tmp_path / "res", "a")
    _write_service(a)
    page = _folders(window)
    page.add_folders([a])
    window.show_page("results")
    page.tabs.setCurrentWidget(page.trends)
    trends = page.trends
    trends.display.setCurrentIndex(trends.display.findData("same"))
    page.update_views()
    _choose_first(qtbot, trends.boxes["service"])

    def names(plot):
        return [i.name() for i in plot.getPlotItem().listDataItems()]

    qtbot.waitUntil(lambda: len(names(trends.plot)) == 2, timeout=5000)
    assert any(n.startswith("Produção") and "PDG" in n for n in names(trends.plot))
    service = next(i for i in trends.plot.getPlotItem().listDataItems() if i.name().startswith("Serviço"))
    assert service.opts["pen"].style() == Qt.DashLine
    trends.display.setCurrentIndex(trends.display.findData("stacked"))
    qtbot.waitUntil(lambda: len(names(trends.plot2)) == 1, timeout=5000)
    assert trends.plot2.isVisibleTo(trends) and len(names(trends.plot)) == 1
    assert "Gas lift" in names(trends.plot2)[0]
    trends.boxes["service"].variables.clearSelection()  # no variable chosen: the line is not drawn
    qtbot.waitUntil(lambda: not trends.plot2.isVisibleTo(trends), timeout=5000)
    trends.display.setCurrentIndex(trends.display.findData("same"))


def test_profiles_both_lines_share_the_time_slider(window, tmp_path, qtbot):
    a = _write_case(tmp_path / "res", "a", (1.5, 3.25))
    _write_service(a)  # service has only t=1.5
    page = _folders(window)
    page.add_folders([a])
    window.show_page("results")
    page.tabs.setCurrentWidget(page.profiles)
    prof = page.profiles
    prof.display.setCurrentIndex(prof.display.findData("same"))
    qtbot.waitUntil(lambda: prof.times == [1.5, 3.25], timeout=5000)
    _choose_first(qtbot, prof.boxes["service"])
    prof.slider.setValue(1)
    prof.draw()

    def names():
        return [i.name() for i in prof.plot.getPlotItem().listDataItems()]

    qtbot.waitUntil(lambda: len(names()) == 2 and any("t=" in n for n in names()), timeout=5000)
    service = next(n for n in names() if n.startswith("Serviço"))
    assert "t=1.5 s (-1.8 s)" in service  # nearest real instant of that line, no interpolation
    assert not any("t=" in n for n in names() if n.startswith("Produção"))


# ---------------------------------------------------------------- TPL/PPL batch


def test_tplppl_batch_continues_after_a_failure(window, tmp_path, qtbot, monkeypatch):  # A34
    folders = [tmp_path / n for n in ("ok1", "bad", "ok2")]
    for f in folders:
        f.mkdir()

    class Conv:
        def __init__(self, source):
            self.source, self.files, self.conflicts = source, ["x.tpl"], []
            self.target = source

        def discard(self):
            pass

    def convert(folder, cancel=None, destination=None):
        if folder.name == "bad":
            raise RuntimeError("boom")
        return Conv(folder)

    monkeypatch.setattr(tplppl, "convert", convert)
    monkeypatch.setattr(tplppl, "publish", lambda conv, cancel=None: list(conv.files))
    rows = []
    assert export_tplppl(window, folders, on_done=rows.extend)
    qtbot.waitUntil(lambda: len(rows) == 3, timeout=5000)
    assert [r[1] for r in rows] == ["converted", "failed", "converted"]
    assert not services().tplppl_busy


def test_tplppl_cancel_skips_remaining(window, tmp_path, qtbot, monkeypatch):  # A35
    folders = [tmp_path / n for n in ("a", "b", "c")]
    for f in folders:
        f.mkdir()

    def convert(folder, cancel=None, destination=None):
        services().cancel_tplppl()  # user cancels during the first conversion
        raise tplppl.Cancelled()

    monkeypatch.setattr(tplppl, "convert", convert)
    rows = []
    export_tplppl(window, folders, on_done=rows.extend)
    qtbot.waitUntil(lambda: bool(rows), timeout=5000)
    assert rows[0][1] == "cancelled" and {r[1] for r in rows[1:]} == {"skipped"}


def test_only_one_tplppl_conversion(window, tmp_path):
    services().begin_tplppl()
    try:
        assert not export_tplppl(window, [tmp_path])
    finally:
        services().end_tplppl()


# ---------------------------------------------------------------- generator


def test_generator_preview_matches_plan_and_generation_adds_batch(window, model, qtbot):  # A37
    window.open_path(model)
    gen = window.generator.cases
    gen.load_config(st.StudyConfig(mode="mixed", nameTemplate="%b_%n_%k1-%v1", columns=[
        st.StudyColumn("/configuracaoInicial/linhaGas", [True, False]),
        st.StudyColumn("/sistema", ["MULTIFASICO", "MULTIFASICO"], "grouped"),
    ]))
    gen.update_preview()
    assert gen.preview.count() == 2
    assert gen.preview.item(0).text().startswith("1. producaoSimplificado_1_linhaGas-true.mr3")
    gen.generate()
    qtbot.waitUntil(lambda: not services().tool_busy("study"), timeout=10000)
    batch = services().batch()
    assert len(batch) == 2 and batch[0].endswith("producaoSimplificado_1_linhaGas-true.mr3")
    assert json.loads(model.read_text())["configuracaoInicial"]["linhaGas"] is True  # base untouched


def test_generator_asks_before_very_many_files_and_about_a_taken_folder(window, model, qtbot, monkeypatch):
    from marlim3_ui.ui.generator import run

    window.open_path(model)
    gen = window.generator.cases
    gen.load_config(st.StudyConfig(directory="estudo", columns=[
        st.StudyColumn("/configuracaoInicial/linhaGas", [True, False])]))
    asked = []
    monkeypatch.setattr(run, "ASK_ABOVE", 1)
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text: asked.append(text) or QMessageBox.StandardButton.No)
    gen.generate()
    assert len(asked) == 1 and "2 arquivos" in asked[0] and "KB" in asked[0]
    assert not services().tool_busy("study") and not (model.parent / "estudo").exists()
    monkeypatch.setattr(run, "ASK_ABOVE", 500)

    def generate():
        gen.generate()
        qtbot.waitUntil(lambda: not services().tool_busy("study"), timeout=10000)

    generate()
    first = model.parent / "estudo"
    names = sorted(p.name for p in first.iterdir())
    assert len(names) == 3 and len(services().batch()) == 2
    answers = ["", "new", "replace"]
    monkeypatch.setattr(gen.run_row, "_taken", lambda e: asked.append(e) or answers.pop(0))
    generate()  # cancel
    assert sorted(p.name for p in first.iterdir()) == names and not (model.parent / "estudo_2").exists()
    generate()  # another folder
    assert gen.directory.text() == "estudo_2" and len(list((model.parent / "estudo_2").iterdir())) == 3
    monkeypatch.setattr(run, "to_trash", lambda _p: False)
    gen.load_config(st.StudyConfig(directory="estudo", columns=[
        st.StudyColumn("/configuracaoInicial/linhaGas", [True])]))
    gen.directory.setText("estudo")
    gen.template.setText("producaoSimplificado_1")
    generate()
    assert not answers and sorted(p.name for p in first.iterdir()) == ["producaoSimplificado_1.mr3", st.MANIFEST]


def test_generator_sequence_and_match(window, model):
    window.open_path(model)
    gen = window.generator.cases
    gen.grid.setCurrentCell(0, 0)
    gen.path.setEditText("/secaoTransversal/0/rugosidade")
    gen._path_edited()
    for k, v in (("start", "1"), ("end", "5"), ("count", "3")):
        gen.seq[k].setText(v)
    gen._fill_sequence()
    assert gen.cells(0)[:3] == ["1", "3", "5"] and gen.seq["step"].text() == "2"
    gen.match_cb.setChecked(True)
    gen.match_key.setText("rugosidade")
    gen.match_value.setText("0.000183")
    gen._search()
    assert len(gen.columns[0]["found"]) == 5 and gen.columns[0]["selected"] == set(gen.columns[0]["found"])


# ---------------------------------------------------------------- Configurações


def test_settings_draft_shared_and_invalid_import_not_applied(window, prefs, tmp_path, qtbot):  # A46
    page = window.settings_page
    page.add_engine("Motor Açaí", "/opt/m")
    assert services().has_draft
    other = MainWindow(prefs)
    qtbot.addWidget(other)
    assert [r.name.text() for r in other.settings_page.rows] == ["Motor Açaí"]  # shared draft
    page.apply()
    assert services().settings.engines[0].id == "motor-acai"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"version": 1, "settings": {"parallelism": 0}}))
    with pytest.raises(settings_mod.SettingsError):
        services().import_settings(bad)
    assert services().settings.engines[0].id == "motor-acai"  # nothing applied


def test_settings_wsl_conflict_is_reported(window):  # A47
    page = window.settings_page
    page.add_engine("W", "\\\\wsl.localhost\\Ubuntu\\opt\\M")
    row = page.rows[-1]
    row.wsl.setChecked(True)
    row.dist.setText("Debian")
    assert "contradicts" in page.problems.text()


def test_export_refuses_open_model(window, model):
    window.open_path(model)
    with pytest.raises(settings_mod.SettingsError):
        services().export_settings(settings_mod.Settings(), model, [model])


def test_trend_lines_filter_and_markers(window, tmp_path, qtbot):
    a = _write_case(tmp_path / "res", "a")
    _write_service(a)
    page = _folders(window)
    page.add_folders([a])
    window.show_page("results")
    page.tabs.setCurrentWidget(page.trends)
    trends = page.trends
    page.update_views()
    prod, serv = trends.boxes["production"], trends.boxes["service"]
    qtbot.waitUntil(lambda: prod.variables.count() > 0 and serv.variables.count() > 0, timeout=5000)
    assert prod.variables.selectedItems() and not serv.variables.selectedItems()
    assert trends.enabled_lines() == ["production"]  # no on/off box: a line with variables is drawn
    prod.filter.setText("zzz")
    assert all(prod.variables.item(i).isHidden() for i in range(prod.variables.count()))
    prod.filter.setText("press")
    assert not any(prod.variables.item(i).isHidden() for i in range(prod.variables.count()))
    trends.markers.setChecked(True)
    qtbot.waitUntil(lambda: any(i.opts.get("symbol") for i in trends.plot.getPlotItem().listDataItems()),
                    timeout=5000)
    trends.markers.setChecked(False)
    prod.variables.clearSelection()
    qtbot.waitUntil(lambda: not trends.plot.getPlotItem().listDataItems(), timeout=5000)
