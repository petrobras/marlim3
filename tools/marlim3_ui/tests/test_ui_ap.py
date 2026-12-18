"""Gerador de casos › AP / VFP: the parametric analysis input file (leituraAP.json).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_ap.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import ap_input as ap

REPO = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((REPO / "docs" / "schemas" / ap.SCHEMA_NAME).read_text(encoding="utf-8"))
SECTIONS = ap.sections(SCHEMA)
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")
VFP = {"tipoAP": 1, "combinacao": True, "psep": {"pressao": [10, 20]},
       "FonteLiquido": [{"indiceFL": 0, "vazLiq": [500, 1000, 2000]}],
       "RGO-fluido0": {"RGO": [100, 200]}, "BSW-fluido0": {"BSW": [0, 0.5]}}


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
    (folder / ap.DEFAULT_FILE).write_text(json.dumps(VFP), encoding="utf-8")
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
    assert page.path == case.parent / ap.DEFAULT_FILE and page.history.data == VFP  # the model's file, loaded
    assert tr("ap.cases", cases="24", sweeps=4) == page.checks.cases.text()
    page.list.setCurrentRow(_row(page, "FonteLiquido"))
    table = page.editor.table
    vaz = page.editor.columns().index("vazLiq")
    table.item(0, vaz).setText("100:300:100")
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [100, 200, 300]
    table.item(0, vaz).setText("1, abc")  # rejected: nothing changes
    assert page.history.data["FonteLiquido"][0]["vazLiq"] == [100, 200, 300]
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


def test_vfp_forces_every_combination(window, case):
    window.open_path(case)
    page = window.generator.ap
    page.new_file()
    general = page.general
    page.list.setCurrentRow(0)
    general.combinacao.setChecked(False)
    assert page.history.data["combinacao"] is False
    general.write("tipoAP", 1)
    assert page.history.data["combinacao"] is True and not general.combinacao.isEnabled()
    assert general.vfp.isEnabled() and not general.imprime.isEnabled()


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
    assert header == "FonteLiquido[indiceFL 0] · vazLiq" and table.rowCount() == 4  # 3 values + a row to add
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
