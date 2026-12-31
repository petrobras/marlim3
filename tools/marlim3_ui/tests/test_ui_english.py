"""Models with English keys: read with Portuguese keys as the engine reads them, written with their own.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_english.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import fluids, geometry, run_mode, timeline, translation

REPO = Path(__file__).resolve().parents[3]
FOLDER = REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
EN = FOLDER / "extended-shutdown-combined-ESP-CGL-PIG-complete.mr3"
PT = FOLDER / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3"


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- core


def test_the_engine_table_translates_the_english_twin_like_the_portuguese_demo():
    en, pt = _load(EN), _load(PT)
    model = translation.to_pt(en)
    assert model["sistema"] == "MULTIFASICO" and "configuracaoInicial" in model
    assert timeline.build(model).change_count == timeline.build(pt).change_count == 18
    assert len(fluids.uses(model)) == len(fluids.uses(pt))
    assert run_mode.regime(model) == "transient" and run_mode.fluid(model) == "blackoil"
    a, b = geometry.build_line(model, geometry.PRODUCTION), geometry.build_line(pt, geometry.PRODUCTION)
    assert a.total_length == b.total_length and a.cell_count == b.cell_count
    assert translation.to_en(model) == en  # back to the document's keys


def test_pointers_both_ways():
    en = _load(EN)
    assert translation.doc_pointer(en, "/configuracaoInicial/transiente") == "/initialConfig/transient"
    assert translation.doc_pointer(en, "/fluidosProducao/0/api") == "/productionFluid/0/api"
    assert translation.doc_pointer(en, "/configuracaoInicial/modeloFluidoComposicional") == \
        "/initialConfig/compositionalFluidModel"  # a key not written yet: its English name
    assert translation.model_pointer("/initialConfig/transient") == "/configuracaoInicial/transiente"
    assert translation.doc_pointer({"sistema": 1}, "/sistema") == "/sistema"  # Portuguese documents unchanged


def test_a_large_model_is_translated_in_one_pass():
    """The inverse table was built again at each level: 436 ms with 1,000 ducts."""
    table = translation.table()
    assert table.back is table.back
    assert translation.to_en(translation.to_pt({"system": "x"})) == {"system": "x"}


def test_the_frozen_build_ships_the_table():
    from marlim3_ui.resources import ENGINE_FILES

    assert ("tools/marlim3/translations.json", "marlim3") in ENGINE_FILES  # the spec ships every ENGINE_FILES entry


# ---------------------------------------------------------------- the window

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
    app.setApplicationName(f"en-{tmp_path.name}")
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
    shutil.copytree(FOLDER, folder)
    t = window.open_path(folder / EN.name)
    qtbot.waitUntil(lambda: bool(t.xy.xy.icons), timeout=5000)
    return t


def test_xy_draws_and_selects_with_the_documents_keys(tab, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    xy = tab.xy.xy
    assert {i.accessory.key for i in xy.icons} >= {"master1", "bcs", "separador"}
    xy.fit()
    QApplication.processEvents()
    icon = next(i for i in xy.icons if i.accessory.key == "master1")
    qtbot.mouseClick(xy.plot.viewport(), Qt.MouseButton.LeftButton, pos=xy.plot.mapFromScene(icon.scenePos()))
    assert tab.docs.selection == "/masterValve" and icon.selected  # its own key; the symbol marked


def test_indicators_and_fluids_write_english_keys(tab, window):
    mode = window.command_bar.mode
    assert mode.regime_btn.isEnabled() and mode.fluid_btn.isEnabled()
    assert mode.choose("fluid", "compositional")
    cfg = tab.docs.value["initialConfig"]
    assert cfg["compositionalFluidModel"] is True and cfg["flashTableFluidModel"] is False
    assert "configuracaoInicial" not in tab.docs.value  # no Portuguese key written
    tab.show_view("fluids")
    view = tab.fluids
    view.refresh()
    assert view.table.rowCount() == 3 and view.usage.rowCount() == 3
    table = view.table
    table.item(0, table.FIXED + table.keys.index("api")).setText("27")
    assert tab.docs.value["productionFluid"][0]["api"] == 27
    assert table.add_production()
    assert [f["id"] for f in tab.docs.value["productionFluid"]] == [0, 1]


def test_regime_edit_opens_time_in_tabela(tab, window):
    mode = window.command_bar.mode
    assert mode.edit("regime")
    assert tab.current_view() == "table" and tab.docs.selection == "/time"
    assert mode.edit("fluid") and tab.current_view() == "fluids"
