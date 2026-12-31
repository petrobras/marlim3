"""Modelos › Fluidos: the fluid objects, the fluid options of configuracaoInicial and where fluids are used.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_fluids.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import fluids as fl

REPO = Path(__file__).resolve().parents[3]
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")

MODEL = {
    "sistema": "MULTIFASICO",
    "configuracaoInicial": {"linhaGas": True, "iniFluidoP": 1, "condicaoInicial": 0,
                            "condicaoPressao": {"indFluido": 7}},
    "fluidosProducao": [{"id": 3, "rotulo": "Poço", "api": 20}, {"id": 5, "api": 30, "ativo": False}],
    "fluidoComplementar": {"massaEspecifica": 1000},
    "fluidoGas": {"densidadeGas": 0.6},
    "ipr": [{"indiFluidoPro": 3}, {"indFluidoPro": 5, "ativo": False}],
    "fonteGas": [{"seco": True, "indiFluidoPro": 3}, {"seco": False, "indiFluidoPro": 5,
                                                      "vazaoFluidoComplementar": [0, 0.1]}],
    "fonteLiquido": [{"indiFluidoPro": 3, "beta": [0, 0]}],
    "fontePressao": [{"tipoFluido": 1, "indiFluidoPro": 3, "beta": 0.2}],
    "fonteLiquido_reserva": [{"indiFluidoPro": 9}],
}


# ---------------------------------------------------------------- core


def test_fluid_objects_production_first():
    found = fl.fluids(MODEL)
    assert [(f.kind, f.pointer, f.id) for f in found] == [
        (fl.PRODUCTION, "/fluidosProducao/0", 3), (fl.PRODUCTION, "/fluidosProducao/1", 5),
        (fl.COMPLEMENTARY, "/fluidoComplementar", None), (fl.GAS, "/fluidoGas", None)]
    assert found[0].label == "Poço" and not found[1].active
    assert fl.next_id(MODEL) == 6 and fl.fluids([]) == []


def test_uses_follow_the_engine_rules():
    uses = {(u.key, u.kind): u for u in fl.uses(MODEL)}
    # iniFluidoP = 1: no fluid has id 1, so the engine takes it as the position in the list
    init = uses[("/configuracaoInicial/iniFluidoP", fl.PRODUCTION)]
    assert init.fluid == "/fluidosProducao/1" and init.note == "fluids.note.position"
    assert uses[("/configuracaoInicial/condicaoPressao/indFluido", fl.PRODUCTION)].fluid is None  # dangling
    assert uses[("/configuracaoInicial/linhaGas", fl.GAS)].fluid == "/fluidoGas"
    assert uses[("/ipr/0/indiFluidoPro", fl.PRODUCTION)].fluid == "/fluidosProducao/0"
    legacy = uses[("/ipr/1/indFluidoPro", fl.PRODUCTION)]
    assert legacy.fluid == "/fluidosProducao/1" and not legacy.active
    # a dry gas source uses fluidoGas, not its indiFluidoPro; a rich one uses the production fluid
    assert ("/fonteGas/0/seco", fl.GAS) in uses and ("/fonteGas/0/indiFluidoPro", fl.PRODUCTION) not in uses
    assert ("/fonteGas/1/indiFluidoPro", fl.PRODUCTION) in uses
    assert uses[("/fonteGas/1/vazaoFluidoComplementar", fl.COMPLEMENTARY)].fluid == "/fluidoComplementar"
    assert ("/fonteLiquido/0/beta", fl.COMPLEMENTARY) not in uses  # zero all along
    # fontePressao with tipoFluido 1 takes the fluid in the pipe; its beta is complementary fluid
    assert ("/fontePressao/0/indiFluidoPro", fl.PRODUCTION) not in uses
    assert ("/fontePressao/0/beta", fl.COMPLEMENTARY) in uses
    assert not any("_reserva" in u.owner for u in uses.values())  # the engine ignores those keys
    production = fl.fluids(MODEL)[0]
    assert fl.use_count(fl.uses(MODEL), production) == 2  # ipr/0 and fonteLiquido/0


def test_flash_table_models_do_not_use_inifluidop():
    model = json.loads(json.dumps(MODEL))
    model["configuracaoInicial"]["modeloFluidoTabelaFlash"] = True
    assert not any(u.key.endswith("iniFluidoP") for u in fl.uses(model))


def test_the_demos_have_no_dangling_fluid():
    for path in REPO.glob("demos/**/*.mr3"):
        try:
            model = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        assert all(u.fluid is not None for u in fl.uses(model)), path.name


# ---------------------------------------------------------------- the view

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
    app.setApplicationName(f"fluids-{tmp_path.name}")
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
def tab(window, tmp_path, qtbot):
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    t = window.open_path(folder / DEMO.name)
    t.show_view("fluids")
    qtbot.waitUntil(lambda: t.fluids.table.rowCount() == 3, timeout=5000)
    return t


def _column(table, key):
    return table.FIXED + table.keys.index(key)


def test_fluidos_is_a_view_with_three_panes(tab):
    from marlim3_ui.core.i18n import tr

    view = tab.fluids
    assert tab.view_buttons["fluids"].text() == tr("edit.tab.fluids") and tab.current_view() == "fluids"
    tab.view_bar.fill_panels()
    titles = [a.text() for a in tab.panels_menu.actions() if a.isCheckable()]
    assert titles == [tr("timeline.title"), tr("fluids.title"), tr("fluids.options"), tr("fluids.usage")]
    table = view.table
    assert [table.item(r, 1).text() for r in range(3)] == [tr("fluids.kind.production"),
                                                           tr("fluids.kind.complementary"), tr("fluids.kind.gas")]
    assert table.item(0, 2).text() == "2" and table.item(2, 2).text() == "1"  # iniFluidoP and ipr; linhaGas
    assert view.usage.rowCount() == 3
    form = view.form
    assert list(form.fields)[0] == "pvtsimArq" and form._edit_of("pvtsimArq").text() == "PVTSIM-MARLIM.tab"


def test_editing_a_cell_writes_the_model_and_undo_restores_it(tab):
    table = tab.fluids.table
    table.item(0, _column(table, "api")).setText("25")
    assert tab.docs.value["fluidosProducao"][0]["api"] == 25
    tab.docs.undo()
    assert tab.docs.value["fluidosProducao"][0]["api"] == 20
    table.item(0, _column(table, "api")).setText("abc")  # rejected: the model and the cell stay
    assert tab.docs.value["fluidosProducao"][0]["api"] == 20
    assert table.item(0, _column(table, "api")).text() == "20"


def test_a_value_copied_is_pasted_in_the_fluids_selected(tab, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox

    table = tab.fluids.table
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    api = _column(table, "api")
    table.setCurrentCell(0, api)
    QTest.keyClick(table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == "20"  # the cell, not the row
    QApplication.clipboard().setText("31")
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert tab.docs.value["fluidosProducao"][0]["api"] == 31
    assert (table.currentRow(), table.currentColumn()) == (0, api)  # ready for the next one
    table.selectAll()
    table.setCurrentCell(0, api, QItemSelectionModel.SelectionFlag.NoUpdate)
    QApplication.clipboard().setText("32")
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert tab.docs.value["fluidosProducao"][0]["api"] == 32


def test_the_form_writes_options_and_keeps_file_names_relative(tab, tmp_path):
    form = tab.fluids.form
    box = form.fields["tabelaRSPB"]  # not in the model: its default, the label in italics
    assert form.labels["tabelaRSPB"].font().italic() and not box.isChecked()
    box.setChecked(True)
    assert tab.docs.value["configuracaoInicial"]["tabelaRSPB"] is True
    assert not form.labels["tabelaRSPB"].font().italic()
    form.set_file("compArq", tmp_path / "case" / "tabelas" / "fluido.ctm")
    assert tab.docs.value["configuracaoInicial"]["compArq"] == "tabelas/fluido.ctm"
    edit = form._edit_of("compArq")
    edit.setText("")
    edit.editingFinished.emit()  # emptied: the key goes
    assert "compArq" not in tab.docs.value["configuracaoInicial"]


def test_add_and_remove_a_production_fluid(tab):
    table = tab.fluids.table
    assert table.add_production()
    assert [f["id"] for f in tab.docs.value["fluidosProducao"]] == [0, 1]
    assert table.rowCount() == 4
    form = tab.fluids.form
    combo = form.fields["iniFluidoP"]
    assert [combo.itemData(i) for i in range(combo.count())] == [0, 1]
    tab.docs.remove("/fluidosProducao/1")
    assert table.rowCount() == 3


def test_a_use_selects_its_key_and_a_dangling_id_is_flagged(tab):
    from marlim3_ui.core.i18n import tr

    usage = tab.fluids.usage
    row = next(r for r, u in enumerate(usage.uses) if u.owner == "/ipr/0")
    usage.cellClicked.emit(row, 0)
    assert tab.docs.selection == "/ipr/0/indiFluidoPro"
    tab.docs.edit_text("/ipr/0/indiFluidoPro", "8")
    row = next(r for r, u in enumerate(usage.uses) if u.owner == "/ipr/0")
    assert usage.item(row, 3).text() == tr("fluids.state.dangling")
    assert usage.item(row, 0).text() == tr("fluids.dangling", id="8")
    assert tab.fluids.table.item(0, 2).text() == "1"  # one use left for fluid 0
