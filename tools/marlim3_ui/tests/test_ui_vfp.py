"""Parametrização › VFP: the parametric analysis file as VFP tables (tipoAP always 1).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_vfp.py``
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.app.services import services  # noqa: E402
from marlim3_ui.core import ap_input as ap  # noqa: E402
from marlim3_ui.core import settings as settings_mod  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_ap import AP, REPO, VFP, window  # noqa: E402,F401  (fixtures)
from marlim3_ui.ui import launcher  # noqa: E402

DEMO = REPO / "demos" / "VFP-parallel" / "VFP-parallel.mr3"


@pytest.fixture
def case(tmp_path):
    """The VFP demo: a steady model whose AP file builds VFP tables, with a gas-lift rate."""
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    return folder / DEMO.name


def _open(window, case, tab="vfp"):  # noqa: F811
    doc = window.open_path(case)
    window.show_page("generator")
    window.generator.show_tab(tab)
    QApplication.processEvents()
    return doc, window.generator.vfp


def _headers(table):
    return [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]


def test_the_models_vfp_file_opens_in_its_tab_with_every_axis_as_a_column(window, case):  # noqa: F811
    _doc, page = _open(window, case)
    assert page.path == case.parent / "VFP.json" and not page.history.dirty
    assert [key for _sp, key in page.panes()] == ["options", "table", "checks"]
    assert _headers(page.sweeps) == [f"{tr('vfp.col.' + key)} ({unit})" for key, unit in (
        ("FonteLiquido", "Sm3/d"), ("psep", "kgf/cm2"), ("RGO-fluido0", "Sm3/Sm3"), ("BSW-fluido0", "m³/m³"),
        ("FonteGas", "Sm3/d"))]
    assert page.checks.cases.text() == tr("ap.cases", cases="32", sweeps=5)
    options = page.options
    assert options.vfp.currentData() == 1 and options.nthread.value() == 4 and options.lift.currentData() == "FonteGas"
    assert "bhpsEclipse.ecp" in options.files.text() and "thtsEclipse.ecp" in options.files.text()
    assert options.liquid.currentText() == "0 · res" and options.lift_source.currentText() == "0 · VGL"  # the model's
    options.vfp.setCurrentIndex(2)
    options.vfp.activated.emit(2)
    options.nthread.setValue(8)
    assert page.history.data["vfp"] == 2 and page.history.data["nthread"] == 8 and "bhpsIMEXnew.imx" in options.files.text()


@pytest.mark.parametrize("threads, shown", [(10**12, 256), (-3, 1), (0, 1), ("x", 1), (None, 1)])
def test_a_file_with_any_number_of_threads_opens(window, case, threads, shown):  # noqa: F811
    data = json.loads((case.parent / "VFP.json").read_text())
    (case.parent / "VFP.json").write_text(json.dumps({**data, "nthread": threads}))
    _doc, page = _open(window, case)
    assert page.options.nthread.value() == shown and not page.history.dirty


def test_the_ap_tab_says_where_the_models_vfp_file_is(window, case):  # noqa: F811
    _doc, vfp = _open(window, case, "ap")
    page = window.generator.ap
    assert page.path is None and page.banner.isVisible()  # not opened there by itself
    assert page.banner.text.text() == tr("ap.modelFileIsVFP", name="VFP.json")
    page.banner.extra.itemAt(0).widget().click()
    assert window.generator.current_tab() == "vfp" and vfp.path == case.parent / "VFP.json"
    window.generator.show_tab("ap")
    page.load_model_file()  # asked for: opened there, and the message goes
    assert page.path == vfp.path and not page.banner.isVisible() and page.general.tipo.currentData() == 1


def test_a_new_file_is_always_for_vfp_and_the_table_makes_its_sections(window, case):  # noqa: F811
    _doc, page = _open(window, case)
    page.new_file()
    assert page.path is None and page.history.data == {"tipoAP": 1, "vfp": 1, "combinacao": True, "nthread": 1}
    table = page.sweeps
    assert table.columnCount() == 4 and table.rowCount() == 1  # what every table needs, ready to fill
    assert {i.message for i in ap.check(page.history.data, page.schema, page.sections)} == {"ap.issue.vfpRequired"}
    for column, text in enumerate(("500::4000::2", "10, 20", "100", "0:0.8:0.4")):
        table.item(0, column).setText(text)
    data = page.history.data
    assert data["FonteLiquido"] == [{"indiceFL": 0, "vazLiq": [500, 1000, 2000, 4000]}]
    assert data["psep"] == {"pressao": [10, 20]} and data["RGO-fluido0"] == {"RGO": [100]}
    assert data["BSW-fluido0"] == {"BSW": [0, 0.4, 0.8]}
    assert not ap.check(data, page.schema, page.sections)
    assert page.suggested_path() == case.parent / "VFP.json"  # the model's own name
    page.history.dirty = False


def test_undo_and_save_act_on_the_file_shown_not_on_the_model_behind_it(window, case):  # noqa: F811
    """Ctrl+Z and Ctrl+S in the VFP table changed and saved the model, which isn't on the screen."""
    doc, page = _open(window, case)
    assert doc.docs.set_values([("/configuracaoInicial/paralelizaAP", False)])
    model, vfp = doc.docs.doc.text, page.path.read_text(encoding="utf-8")
    action = window.commands.action
    assert not action("edit.undo").isEnabled() and not action("file.save").isEnabled()  # nothing to undo in the file
    before = page.history.data["psep"]
    page.change(lambda data: data.update(psep={"pressao": [7]}))
    assert action("edit.undo").isEnabled() and action("file.save").isEnabled()
    action("edit.undo").trigger()
    assert page.history.data["psep"] == before and doc.docs.doc.text == model
    action("edit.redo").trigger()
    action("file.save").trigger()
    assert ap.load(page.path)["psep"] == {"pressao": [7]} and not page.history.dirty and doc.docs.doc.dirty
    page.path.write_text(vfp, encoding="utf-8")
    window.show_page("models")
    assert action("file.save").isEnabled()
    action("edit.undo").trigger()  # the model is shown: its own edit
    assert not doc.docs.doc.dirty and page.history.data["psep"] == {"pressao": [7]}


def test_a_decimal_comma_is_pasted_as_one_value_and_refused_when_typed(window, case):  # noqa: F811
    from marlim3_ui.app.services import services

    _doc, page = _open(window, case)
    table, told = page.sweeps, []
    services().problem.connect(lambda _about, text: told.append(text))
    before = page.history.data["psep"]
    table.item(0, 1).setText("1,5")  # was written as 1 and 5
    assert page.history.data["psep"] == before and tr("edit.commaNumber", text="1,5") in told[0]
    table.item(0, 1).setText("1e3")  # was refused, as a unit "e3"
    assert page.history.data["psep"]["pressao"][0] == 1000
    table.clearSelection()
    table.setCurrentCell(0, 1)
    QApplication.clipboard().setText("10,5\r\n1.234\r\n30,5\r\n")
    table.paste()
    assert page.history.data["psep"]["pressao"][:3] == [10.5, 1234, 30.5]
    table.tools.set_hidden(1, True)
    table.setCurrentCell(0, 0)
    QApplication.clipboard().setText("500\t100")  # the separator pressure isn't on the screen: GOR comes next
    table.paste()
    assert page.history.data["FonteLiquido"][0]["vazLiq"][0] == 500
    assert page.history.data["RGO-fluido0"]["RGO"][0] == 100 and page.history.data["psep"]["pressao"][0] == 10.5
    table.tools.show_all()
    page.history.dirty = False


def test_one_value_fills_the_cells_selected_of_the_sweeps(window, case, monkeypatch):  # noqa: F811
    _doc, page = _open(window, case)
    table, told = page.sweeps, []
    services().problem.connect(lambda _about, text: told.append(text))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    before = json.loads(json.dumps(page.history.data))
    assert len(before["psep"]["pressao"]) == 2
    table.clearSelection()
    for row in (0, 1):
        table.item(row, 1).setSelected(True)
    QApplication.clipboard().setText("12,5")
    table.paste()
    assert page.history.data["psep"]["pressao"] == [12.5, 12.5]
    page.undo_btn.click()  # one step
    assert page.history.data == before
    table.clearSelection()
    for row in (0, 1):
        table.item(row, 1).setSelected(True)
    QApplication.clipboard().setText("1 2 3")  # a list of values has no place in each cell
    table.paste()
    assert page.history.data == before and told
    page.history.dirty = False


def test_a_run_asks_about_the_unsaved_vfp_file_its_model_reads(window, case, monkeypatch):  # noqa: F811
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit

    from marlim3_ui.ui import launcher

    _doc, page = _open(window, case)
    table = page.sweeps
    table.setCurrentCell(0, 1)
    table.setFocus()
    QTest.keyClicks(table, "1")  # opens the cell
    QTest.keyClicks(table.findChild(QLineEdit), "2")  # typed, Enter not pressed yet
    assert not page.history.dirty
    asked = []
    answer = QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box.text()) or answer)
    assert not launcher._save_dirty(window, [case])
    assert page.history.dirty and len(asked) == 1 and "VFP.json" in asked[0]
    answer = QMessageBox.StandardButton.Save
    assert launcher._save_dirty(window, [case]) and ap.load(page.path)["psep"]["pressao"][0] == 12
    page.change(lambda data: data.update(nthread=2))
    other = case.with_name("outro.mr3")  # a model that doesn't read this file
    other.write_text("{}", encoding="utf-8")
    assert launcher._save_dirty(window, [other]) and len(asked) == 2
    page.history.dirty = False


def test_the_lift_quantity_is_one_and_its_values_wait_while_another_is_chosen(window, case):  # noqa: F811
    _doc, page = _open(window, case)
    before = ap.dumps(page.history.data)
    page.options.choose_lift("BCS")
    assert "FonteGas" not in page.history.data and page.history.data["BCS"] == [{"indiceBCS": 0}]
    assert _headers(page.sweeps)[-1] == f"{tr('vfp.col.BCS')} (Hz)"
    page.sweeps.item(0, 4).setText("40:60:10")
    assert page.history.data["BCS"][0]["frequencia"] == [40, 50, 60]
    page.options.choose_lift(None)
    assert page.sweeps.columnCount() == 4 and page.options.lift_source.isHidden()
    page.options.choose_lift("FonteGas")
    assert ap.dumps(page.history.data) == before  # as it was, in its place
    page.options.choose_source("FonteGas", 2)
    assert page.history.data["FonteGas"] == [{"indiceFG": 2, "vazGas": [0, 200000]}]
    page.options.choose_source("FonteLiquido", 1)
    assert page.history.data["FonteLiquido"][0]["indiceFL"] == 1
    assert page.options.liquid.currentData() == 1 and page.options.lift_source.currentData() == 2
    page.history.dirty = False


def test_a_standard_file_opened_here_becomes_a_vfp_one_once_saved(window, case):  # noqa: F811
    _doc, page = _open(window, case)
    other = case.parent / "padrao.json"
    text = json.dumps({**AP, "combinacao": False, "IPR": [{"indiceIPR": 0, "IP": [1, 2]}]})
    other.write_text(text, encoding="utf-8")
    assert page.load(other)
    assert page.history.data["tipoAP"] == 1 and page.history.data["combinacao"] is True
    assert page.history.dirty and other.read_text(encoding="utf-8") == text  # the file waits for Salvar
    assert _headers(page.sweeps)[4] == "IPR[0] · IP ((Sm3/d)/(kgf/cm2))"  # shown, after the tables' own
    page.sweeps.setCurrentCell(0, 4)
    page.sweeps.item(1, 4).setSelected(True)
    page.sweeps.clear_cells()
    assert "IPR" not in page.history.data and page.sweeps.columnCount() == 4  # emptied: gone
    assert page.save() and ap.load(other) == page.history.data


def test_a_standard_ap_file_of_the_model_opens_in_ap(window, case):  # noqa: F811
    (case.parent / "VFP.json").write_text(json.dumps(AP), encoding="utf-8")
    _doc, page = _open(window, case)
    assert page.path is None and page.banner.text.text() == tr("ap.modelFileIsAP", name="VFP.json")
    window.generator.show_tab("ap")
    assert window.generator.ap.path == case.parent / "VFP.json"
    assert page.suggested_path() == case.parent / ap.DEFAULT_VFP


def test_use_in_model_runs_the_cases_in_parallel_when_asked_for_more_than_one(window, case):  # noqa: F811
    doc, page = _open(window, case)
    cfg = doc.docs.model["configuracaoInicial"]
    assert cfg["AP"] is True and cfg["paralelizaAP"] is True  # the demo has them
    assert doc.docs.set_values([("/configuracaoInicial/paralelizaAP", False), ("/configuracaoInicial/AP", False)])
    said = [page.checks.issues.item(i).text() for i in range(page.checks.issues.count())]
    assert any(tr("ap.issue.serial", n=4) in text for text in said)
    assert page.use_in_model()
    cfg = doc.docs.model["configuracaoInicial"]
    assert cfg["AP"] is True and cfg["paralelizaAP"] is True and cfg["arquivoAP"] == "VFP.json"


def test_both_files_are_asked_about_and_a_file_saved_in_one_tab_is_read_again_in_the_other(
        window, case, monkeypatch):  # noqa: F811
    _doc, page = _open(window, case, "ap")
    other = window.generator.ap
    other.load_model_file()
    window.generator.show_tab("vfp")
    page.sweeps.item(0, 1).setText("15")
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Cancel)
    assert not window._confirm_unsaved() and len(asked) == 1  # the AP file has no change, the VFP one has
    assert page.save() and window._confirm_unsaved() and len(asked) == 1
    window.generator.show_tab("ap")
    assert other.history.data["psep"]["pressao"] == [15, 70]
    other.general.tipo.setCurrentIndex(0)
    other.general.tipo.activated.emit(0)  # a standard analysis from now on
    assert other.save()
    window.generator.show_tab("vfp")  # not turned back into VFP behind the user's back
    assert page.path is None and not page.history.dirty and ap.load(other.path)["tipoAP"] == 0
    assert page.banner.isVisible() and page.banner.text.text() == tr("ap.modelFileIsAP", name="VFP.json")


def test_the_vfp_rules_of_the_files_keys():
    assert ap.vfp_series(ap.new(vfp=True), ap.sections(json.loads(
        (REPO / "docs" / "schemas" / ap.SCHEMA_NAME).read_text(encoding="utf-8")))) == [
            ("/FonteLiquido/0/vazLiq", []), ("/psep/pressao", []), ("/RGO-fluido0/RGO", []), ("/BSW-fluido0/BSW", [])]
    assert ap.lift_of(VFP) is None and ap.lift_of({"BCS": [], "FonteGas": []}) == "FonteGas"
    assert ap.is_vfp(VFP) and not ap.is_vfp(AP) and ap.as_vfp(AP) == VFP and not ap.is_vfp([])


# ---------------------------------------------------------------- the question before a run


def test_the_question_before_a_run_can_be_asked_for_the_last_time(window, monkeypatch):  # noqa: F811
    boxes = []

    def answer(button: QMessageBox.StandardButton, always: bool):
        def exec_(box: QMessageBox) -> int:
            boxes.append(box.text())
            assert box.checkBox().text() == tr("dialog.saveBeforeRun.always")
            box.checkBox().setChecked(always)
            return button

        monkeypatch.setattr(QMessageBox, "exec", exec_)

    svc = services()
    svc.save_draft(settings_mod.Settings(python="outro"))  # being changed in Preferências
    answer(QMessageBox.StandardButton.Cancel, True)
    assert not launcher._save_first(window, "a.mr3") and svc.settings.confirmSave  # cancelled: nothing kept
    answer(QMessageBox.StandardButton.Save, False)
    assert launcher._save_first(window, "a.mr3") and svc.settings.confirmSave
    answer(QMessageBox.StandardButton.Save, True)
    assert launcher._save_first(window, "a.mr3") and len(boxes) == 3
    assert launcher._save_first(window, "b.mr3") and len(boxes) == 3  # no longer asked
    assert not settings_mod.load(svc.settings_path).confirmSave
    assert svc.draft().python == "outro" and not svc.draft().confirmSave
