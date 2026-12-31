"""Parametrização › AP: the parametric analysis input file (leituraAP.json). Its rules, shared with the VFP tab
(``test_ui_vfp.py``), and the AP page.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_ap.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import ap_input as ap
from marlim3_ui.core import unit_system as us

REPO = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((REPO / "docs" / "schemas" / ap.SCHEMA_NAME).read_text(encoding="utf-8"))
SECTIONS = ap.sections(SCHEMA)
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")
VFP = {"tipoAP": 1, "combinacao": True, "psep": {"pressao": [10, 20]},
       "FonteLiquido": [{"indiceFL": 0, "vazLiq": [500, 1000, 2000]}],
       "RGO-fluido0": {"RGO": [100, 200]}, "BSW-fluido0": {"BSW": [0, 0.5]}}
AP = {**VFP, "tipoAP": 0}  # the same sweeps, as a standard parametric analysis


@pytest.fixture
def field_units():
    us.set_current(us.UnitSystem(us.FIELD))
    yield
    us.set_current(us.UnitSystem())


# ---------------------------------------------------------------- core


def test_sections_come_from_the_schema():
    by_key = {s.key: s for s in SECTIONS}
    assert by_key["IPR"].multiple and by_key["IPR"].index_key == "indiceIPR"
    assert "presEstatica" in by_key["IPR"].sweeps and "indiceIPR" not in by_key["IPR"].sweeps
    assert not by_key["psep"].multiple and by_key["psep"].required == ("pressao",)
    assert "fluido" in by_key["IPR"].integer_sweeps
    assert not any(s.key in ap.GENERAL for s in SECTIONS)


def test_series_text_with_lists_and_ranges():
    assert ap.parse_series("10, 20;30 40") == [10, 20, 30, 40]
    assert ap.parse_series("10:50:10") == [10, 20, 30, 40, 50]
    assert ap.parse_series("0.5:1:0.25") == [0.5, 0.75, 1.0]
    assert ap.parse_series("1.5, 2") == [1.5, 2]
    assert ap.parse_series("0:2:1", integer=True) == [0, 1, 2]
    for bad in ("1, x", "10:0:5", "0:1:0", "1.5"):
        with pytest.raises(ap.SeriesError):
            ap.parse_series(bad, integer=bad == "1.5")
    assert ap.format_series([500, 1000.0, 0.5]) == "500, 1000, 0.5"


def test_series_text_with_multiples():
    """``start::end::multiplier``: the end is reached or the last multiple before it; below 1 it goes down."""
    assert ap.parse_series("1::1000::10") == [1, 10, 100, 1000]
    assert ap.parse_series("1::500::10") == [1, 10, 100]
    assert ap.parse_series("1000::1::0.1") == [1000, 100, 10, 1]
    assert ap.parse_series("0.1::100::10") == [0.1, 1, 10, 100]  # no 0.30000000000000004
    assert ap.parse_series("100::350::1.5") == [100, 150, 225, 337.5]
    assert ap.parse_series("5, 1::100::10; 10:30:10 7") == [5, 1, 10, 100, 10, 20, 30, 7]  # together with the others
    assert ap.parse_series("1 :: 8 :: 2") == ap.parse_series("1::8::2", integer=True) == [1, 2, 4, 8]
    assert all(isinstance(v, int) for v in ap.parse_series("1::1000::10"))
    for bad in ("1000::1::10", "0::10::2", "1::-10::2", "1::10::1", "1::10::0", "1::10::-2", "1::10", "1::1e300::1.0001"):
        with pytest.raises(ap.SeriesError):
            ap.parse_series(bad)
    with pytest.raises(ap.SeriesError):
        ap.parse_series("1::8::1.5", integer=True)  # 1.5 is no index
    assert ap.has_range("10:30:10") and ap.has_range("5, 1 :: 10 :: 2 bar") and not ap.has_range("10, 20")
    assert not ap.has_range("1:2") and not ap.has_range("")


def test_every_sweep_has_its_unit_or_none_on_purpose():
    """The AP schema declares no units: they come from the engine (LerAP.cpp)."""
    unitless = {"fluido", "abertura", "CD", "beta", "estagio", "fatorPoli", "fator", "titulo"}
    for s in SECTIONS:
        for sweep in s.sweeps:
            unit = ap.sweep_unit(s.key, sweep)
            assert (unit is None) == (sweep in unitless), f"{s.key}.{sweep}: {unit}"  # a new sweep: add its unit
            assert unit is None or us.quantity_of(unit, sweep), f"{s.key}.{sweep}: {unit}"
    assert {k for k, v in ap.SWEEP_UNITS.items() if set(v) - set(next(s for s in SECTIONS if s.key == k).sweeps)} == set()
    # LerAP.cpp uses these two in other units than the model's keys (cm3 and ppm)
    assert ap.sweep_unit("BVol", "capacidade") == "m3" and ap.sweep_unit("FonteGas", "vazComp") == "m3/m3"


def test_series_are_shown_and_typed_in_the_units_chosen(field_units):
    assert ap.shown_series([1, 2], "kgf/cm2", "pressao") == "14.2233433075, 28.4466866149"
    values = ap.typed_series("100:300:100", "kgf/cm2", "pressao")  # the steps are in psi
    assert values == [pytest.approx(psi * 0.0703069579) for psi in (100, 200, 300)]
    assert ap.shown_series(values, "kgf/cm2", "pressao") == "100, 200, 300"
    assert ap.typed_series("10, 20 bar", "kgf/cm2", "pressao") == [pytest.approx(10.1971621298), pytest.approx(20.3943242596)]
    assert ap.typed_series("10:30:10 kgf/cm2", "kgf/cm2", "pressao") == [10, 20, 30]
    stored = [100 / 3, 7]  # more digits than the text shows: a value left as it was keeps them
    text = ap.shown_series(stored, "sm3/d", "vazLiq")
    assert ap.typed_series(f"5, {text}", "sm3/d", "vazLiq", previous=stored)[1:] == stored
    assert ap.typed_series("0.5, 1", None, "abertura") == [0.5, 1]  # no unit: as typed
    for text, unit in (("10 m", "kgf/cm2"), ("10, 20 furlong", "kgf/cm2"), ("1 bar", None)):
        with pytest.raises(us.UnitError):
            ap.typed_series(text, unit)
    with pytest.raises(ap.SeriesError):
        ap.typed_series("10, x", "kgf/cm2")


def test_values_put_in_the_file_make_and_remove_what_they_need():
    by_key = {s.key: s for s in SECTIONS}
    data = ap.new(vfp=True)
    ap.put_values(data, by_key["FonteLiquido"], "/FonteLiquido/0/vazLiq", 0, [500, 1000])
    ap.put_values(data, by_key["psep"], "/psep/pressao", 9, [20])  # past the end: added
    assert data["FonteLiquido"] == [{"indiceFL": 0, "vazLiq": [500, 1000]}] and data["psep"] == {"pressao": [20]}
    ap.put_values(data, by_key["FonteLiquido"], "/FonteLiquido/0/vazLiq", 1, [600, 700], replace=0)
    assert data["FonteLiquido"][0]["vazLiq"] == [500, 600, 700, 1000]
    before = ap.dumps(data)
    ap.put_values(data, by_key["choke"], "/choke/CD", 0, [])  # nothing there, nothing made
    assert ap.dumps(data) == before
    ap.put_values(data, by_key["psep"], "/psep/pressao", 0, [])  # the last value takes its sweep
    assert data["psep"] == {}
    ap.drop_empty(data, by_key["psep"])
    ap.put_values(data, by_key["FonteLiquido"], "/FonteLiquido/0/vazLiq", 0, [], replace=4)
    ap.drop_empty(data, by_key["FonteLiquido"])
    assert data == ap.new(vfp=True)


def test_cases_multiply_with_combination_and_go_together_without():
    assert ap.count(VFP, SECTIONS).cases == 2 * 3 * 2 * 2
    grouped = {"combinacao": False, "psep": {"pressao": [1, 2]}, "BCS": [{"indiceBCS": 0, "frequencia": [50, 60]}]}
    assert ap.count(grouped, SECTIONS).cases == 2
    grouped["BCS"][0]["frequencia"].append(55)
    n = ap.count(grouped, SECTIONS)
    assert n.mismatch
    assert any(i.message == "ap.issue.lengths" for i in ap.check(grouped, SCHEMA, SECTIONS))
    assert ap.count(ap.new(), SECTIONS).cases == 0


def test_vfp_rules_and_schema_errors():
    assert ap.check(VFP, SCHEMA, SECTIONS) == []
    data = dict(VFP)
    del data["psep"]
    data["IPR"] = [{"indiceIPR": 0, "IP": [1]}]
    data["combinacao"] = False
    messages = {(i.pointer, i.message, i.severity) for i in ap.check(data, SCHEMA, SECTIONS)}
    assert ("/psep", "ap.issue.vfpRequired", "error") in messages
    assert ("/IPR", "ap.issue.vfpNotRecommended", "warning") in messages
    assert any(p == "/combinacao" and s == "error" for p, _m, s in messages)  # the schema: VFP needs combinacao
    extra = {**VFP, "FonteGas": [{"indiceFG": 0, "vazGas": [0], "temperatura": [20]}],
             "BCS": [{"indiceBCS": 0, "frequencia": [50]}]}
    messages = {(i.pointer, i.message, i.severity) for i in ap.check(extra, SCHEMA, SECTIONS)}
    assert messages == {("", "ap.issue.vfpLift", "warning"),  # one lift quantity, and no axis for a temperature
                        ("/FonteGas/0/temperatura", "ap.issue.vfpExtra", "warning")}
    data = {**VFP, "FonteLiquido": [{"indiceFL": 0, "temperatura": [60]}]}  # the engine sizes its tables by vazLiq
    assert ("/FonteLiquido/0", "ap.issue.vfpLiquid") in {(i.pointer, i.message) for i in ap.check(data, SCHEMA, SECTIONS)}
    bad = {"psep": {"pressao": []}, "extra": 1}
    assert {i.pointer for i in ap.check(bad, SCHEMA, SECTIONS)} >= {"", "/psep/pressao"}


def test_indexes_and_regime_are_checked_against_the_model():
    model = json.loads(DEMO.read_text(encoding="utf-8"))
    data = {"IPR": [{"indiceIPR": 0, "IP": [1]}, {"indiceIPR": 4, "IP": [2]}]}
    issues = ap.check(data, SCHEMA, SECTIONS, model)
    assert [i.pointer for i in issues if i.message == "ap.issue.index"] == ["/IPR/1/indiceIPR"]
    assert any(i.message == "ap.issue.transient" for i in issues)  # parada-longo is transient
    assert any(i.message == "ap.issue.notEnabled" and i.severity == "info" for i in issues)
    model["configuracaoInicial"].update(transiente=False, AP=True)
    assert not [i for i in ap.check({"IPR": [{"indiceIPR": 0, "IP": [1]}]}, SCHEMA, SECTIONS, model)]
    threads = {"nthread": 4, "IPR": [{"indiceIPR": 0, "IP": [1]}]}  # counts only when the model runs them in parallel
    assert [i.message for i in ap.check(threads, SCHEMA, SECTIONS, model)] == ["ap.issue.serial"]
    model["configuracaoInicial"]["paralelizaAP"] = True
    assert not ap.check(threads, SCHEMA, SECTIONS, model)


def test_a_section_taken_out_comes_back_with_its_values_in_its_place():
    h = ap.History(json.loads(json.dumps(VFP)))
    before = ap.dumps(h.data)
    h.take_out("FonteLiquido")
    assert "FonteLiquido" not in h.data
    h.put_back("FonteLiquido", [{"indiceFL": 0}])
    assert ap.dumps(h.data) == before  # the file as it was, in the same order
    assert h.undo() and "FonteLiquido" not in h.data and h.undo() and ap.dumps(h.data) == before
    h.put_back("choke", {})  # never there: empty, last
    assert h.data["choke"] == {} and list(h.data)[-1] == "choke"


def test_a_section_with_no_values_says_so():
    data = {**VFP, "psep": {}, "FonteLiquido": [{"indiceFL": 0}], "BCS": [{}]}
    issues = {(i.pointer, i.message) for i in ap.check(data, SCHEMA, SECTIONS)}
    assert issues == {("/psep", "ap.issue.noValues"), ("/FonteLiquido/0", "ap.issue.noValues"),
                      ("/BCS/0", "ap.issue.noValues"), ("/BCS/0", "'indiceBCS' is a required property")}


def test_model_file_and_history():
    model = {"configuracaoInicial": {"arquivoAP": "ap/varredura.json"}}
    assert ap.model_file(model, Path("/m/caso.mr3")) == Path("/m/ap/varredura.json")
    assert ap.model_file({}, Path("/m/caso.mr3")) == Path("/m/leituraAP.json")
    assert ap.model_file({}, None) is None
    h = ap.History()
    h.change(lambda d: d.update(tipoAP=1))
    h.change(lambda d: None)  # no change: no step
    assert h.dirty and h.data["tipoAP"] == 1 and h.undo() and h.data["tipoAP"] == 0 and not h.can_undo
    assert h.redo() and h.data["tipoAP"] == 1


# ---------------------------------------------------------------- the page

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def window(tmp_path):
    pytest.importorskip("PySide6")
    pytest.importorskip("pytestqt")
    from PySide6.QtCore import QSettings, QStandardPaths
    from PySide6.QtWidgets import QApplication

    from marlim3_ui.app.context import AppContext, install
    from marlim3_ui.ui.main_window import MainWindow, windows
    from marlim3_ui.ui.services import Services, services

    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    app.setApplicationName(f"ap-{tmp_path.name}")
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(p)
    w.resize(1500, 900)
    w.show()
    yield w
    w.hide()
    services().jobs.stop_all()
    for win in list(windows()):
        for t in win.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    w.deleteLater()


@pytest.fixture
def case(tmp_path):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    (folder / ap.DEFAULT_FILE).write_text(json.dumps(AP), encoding="utf-8")
    return folder / DEMO.name


def _row(page, key):
    from PySide6.QtCore import Qt

    return next(i for i in range(page.list.count()) if page.list.item(i).data(Qt.ItemDataRole.UserRole) == key)


def test_the_page_loads_the_models_ap_file_and_edits_it(window, case):
    from marlim3_ui.core.i18n import tr

    tab = window.open_path(case)
    window.show_page("generator")
    page = window.generator.ap
    window.generator.show_tab("ap")
    assert page.path == case.parent / ap.DEFAULT_FILE and page.history.data == AP  # the model's file, loaded
    assert tr("ap.cases", cases="24", sweeps=4) == page.checks.cases.text()
    page.list.setCurrentRow(_row(page, "FonteLiquido"))
    table = page.editor.table
    vaz = page.editor.columns().index("vazLiq")
    table.item(0, vaz).setText("100:300:100")
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [100, 200, 300]
    table.item(0, vaz).setText("1, abc")  # rejected: nothing changes
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [100, 200, 300]
    table.item(0, 0).setText("-1")  # no index
    assert page.history.data["FonteLiquido"][0]["indiceFL"] == 0 and table.item(0, 0).text() == "0"
    page.editor.add()
    assert [i["indiceFL"] for i in page.history.data["FonteLiquido"]] == [0, 1]
    item = page.list.item(_row(page, "choke"))  # a section turned on from the list
    from PySide6.QtCore import Qt
    item.setCheckState(Qt.CheckState.Checked)
    assert page.history.data["choke"] == {}
    item.setCheckState(Qt.CheckState.Unchecked)
    assert "choke" not in page.history.data
    page.undo_btn.click()
    assert "choke" in page.history.data
    assert page.save()
    saved = json.loads((case.parent / ap.DEFAULT_FILE).read_text(encoding="utf-8"))
    assert saved == page.history.data and not page.history.dirty
    assert tab.docs.value["fluidosProducao"]  # the model was not touched


def test_unticking_and_ticking_a_section_keeps_its_values(window, case):
    from PySide6.QtCore import Qt

    window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab("ap")
    page = window.generator.ap
    before, cases, columns = ap.dumps(page.history.data), page.checks.cases.text(), list(page.sweeps.pointers)
    for key in VFP:
        if key in ap.GENERAL:
            continue
        item = page.list.item(_row(page, key))
        item.setCheckState(Qt.CheckState.Unchecked)
        assert key not in page.history.data and len(page.sweeps.pointers) == len(columns) - 1
        item.setCheckState(Qt.CheckState.Checked)
        assert ap.dumps(page.history.data) == before and page.checks.cases.text() == cases
        assert page.sweeps.pointers == columns
    page.list.setCurrentRow(_row(page, "psep"))
    page.editor.remove()  # removed on purpose: a new, empty one
    page.list.item(_row(page, "psep")).setCheckState(Qt.CheckState.Checked)
    assert page.history.data["psep"] == {}


def test_vfp_forces_every_combination(window, case):
    window.open_path(case)
    page = window.generator.ap
    page.new_file()
    general = page.general
    general.combinacao.setChecked(False)
    assert page.history.data["combinacao"] is False
    general.write("tipoAP", 1)
    assert page.history.data["combinacao"] is True and not general.combinacao.isEnabled()
    assert general.vfp.isEnabled() and not general.imprime.isEnabled()


def test_geral_is_a_pane_of_its_own_beside_the_section_edited(window, case):
    window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab("ap")
    page = window.generator.ap
    assert [key for _sp, key in page.panes()] == ["general", "sections", "edit", "table", "checks"]
    page.select_section("psep")
    assert page.general.isVisible() and page.editor.isVisible() and page.editor.section.key == "psep"
    assert page.list.count() == len(SECTIONS)  # Seções lists sections alone
    page.general.nthread.setValue(3)
    assert page.history.data["nthread"] == 3 and page.editor.section.key == "psep"
    page.left.set_collapsed("general", True)
    assert not page.general.isVisible() and page.list.isVisible()


def test_use_in_model_turns_ap_on_with_a_relative_name(window, case):
    tab = window.open_path(case)
    page = window.generator.ap
    target = case.parent / "ap" / "vfp.json"
    target.parent.mkdir()
    assert page.write(target)
    assert page.use_in_model()
    cfg = tab.docs.value["configuracaoInicial"]
    assert cfg["AP"] is True and cfg["arquivoAP"] == "ap/vfp.json"
    tab.docs.undo()  # one step
    assert "arquivoAP" not in tab.docs.value["configuracaoInicial"]


def test_transient_models_get_a_warning_with_a_way_out(window, case):
    from marlim3_ui.core.i18n import tr

    tab = window.open_path(case)
    window.show_page("generator")
    page = window.generator
    assert page.tabs.tabText(0) == tr("gen.tab.cases") == "Gerador de casos"
    page.show_tab("ap")
    ap_page = page.ap
    assert ap_page.note.text() == tr("ap.steadyOnly")  # always said
    assert ap_page.banner.isVisible() and ap_page.banner.text.text() == tr("ap.transientBanner")
    assert ap_page.make_steady()
    assert tab.docs.value["configuracaoInicial"]["transiente"] is False and not ap_page.banner.isVisible()
    tab.docs.undo()  # transient again: the warning is back
    assert ap_page.banner.isVisible()


def test_tabela_shows_every_sweep_and_edits_it(window, case):
    window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab("ap")  # a hidden page reads the model when shown
    page = window.generator.ap
    table = page.sweeps
    assert table.pointers == ["/psep/pressao", "/FonteLiquido/0/vazLiq", "/RGO-fluido0/RGO", "/BSW-fluido0/BSW"]
    header = table.horizontalHeaderItem(1).text()
    assert header == "FonteLiquido[0] · vazLiq (Sm3/d)" and table.rowCount() == 4  # 3 values + a row to add
    table.item(1, 0).setText("12")  # change a value
    assert page.history.data["psep"]["pressao"] == [10, 12]
    table.item(2, 0).setText("30")  # the free row adds one
    assert page.history.data["psep"]["pressao"] == [10, 12, 30]
    table.item(0, 1).setText("100:300:100")  # a range typed in one cell takes its place
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [100, 200, 300, 1000, 2000]
    table.item(0, 2).setText("")  # emptied: that value goes
    assert page.history.data["RGO-fluido0"]["RGO"] == [200]
    table.horizontalHeader().sectionClicked.emit(3)  # a header click shows its section in Edição
    assert page.list.currentItem().data(256) == "BSW-fluido0"


def test_the_tables_show_and_take_the_units_chosen_and_the_file_keeps_the_engines(window, case):
    from marlim3_ui.ui.live import broadcast_units

    window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab("ap")
    page = window.generator.ap
    page.select_section("psep")
    try:
        us.set_current(us.UnitSystem(us.SI))
        broadcast_units()
        assert page.sweeps.horizontalHeaderItem(0).text() == "psep · pressao (bar)"
        assert page.editor.table.horizontalHeaderItem(0).text() == "pressao (bar)"
        assert page.sweeps.item(0, 0).text() == "9.80665" and page.editor.table.item(0, 0).text() == "9.80665, 19.6133"
        page.sweeps.item(1, 0).setText("30:50:10")  # bar
        assert page.history.data["psep"]["pressao"] == [10, *(pytest.approx(b / 0.980665) for b in (30, 40, 50))]
        assert page.editor.table.item(0, 0).text() == "9.80665, 30, 40, 50"
        page.editor.table.item(0, 0).setText("20:40:20 kgf/cm2")  # with its own unit
        assert page.history.data["psep"]["pressao"] == [20, 40]
        assert '"pressao": [\n      20,\n      40\n    ]' in page.checks.preview.toPlainText()  # as it will be written
        page.sweeps.item(0, 0).setText("20 m")  # another quantity: refused
        assert page.history.data["psep"]["pressao"] == [20, 40] and page.sweeps.item(0, 0).text() == "19.6133"
    finally:
        us.set_current(us.UnitSystem())
        broadcast_units()
    assert page.sweeps.item(0, 0).text() == "20" and page.sweeps.horizontalHeaderItem(0).text() == "psep · pressao (kgf/cm2)"


def test_tabela_pastes_spreadsheet_columns_and_clears_cells(window, case):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab("ap")
    page = window.generator.ap
    table = page.sweeps
    QGuiApplication.clipboard().setText("30\t700\n40\t800\n50\t\n")
    table.setCurrentCell(1, 0)
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert page.history.data["psep"]["pressao"] == [10, 30, 40, 50]  # 20 gave way, the others were added
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [500, 700, 800]
    page.undo_btn.click()  # one step
    assert page.history.data == AP
    table.setCurrentCell(0, 1)
    table.item(2, 1).setSelected(True)
    QTest.keyClick(table, Qt.Key.Key_Delete)
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [1000]
    QGuiApplication.clipboard().setText("1\t2")
    table.setCurrentCell(0, 3)  # the last column: no room for two
    table.paste()
    assert page.history.data["BSW-fluido0"]["BSW"] == [0, 0.5]
