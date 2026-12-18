"""Command bar: Transiente / Permanente and BlackOil / Tabela / Composicional of the open model.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_run_mode.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import run_mode as rm
from marlim3_ui.core.editing import Editor
from marlim3_ui.core.jsondoc import Document

REPO = Path(__file__).resolve().parents[3]
DEMO = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
        / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")
STEADY = '{\n  "sistema": "MULTIFASICO",\n  "configuracaoInicial": {\n    "transiente": false\n  }\n}\n'


def _value(doc: Document):
    return doc.parsed.root.to_python()


# ---------------------------------------------------------------- core


def test_regime_and_fluid_read_as_the_engine_does():
    assert rm.regime({"configuracaoInicial": {"transiente": True}}) == "transient"
    assert rm.regime({"configuracaoInicial": {}}) == rm.regime({}) == "steady"
    assert rm.regime([]) is None
    cfg = {"modeloFluidoTabelaFlash": True, "modeloFluidoComposicional": True}
    assert rm.fluid({"configuracaoInicial": cfg}) == "table"  # the table flag is read first
    assert rm.fluid({"configuracaoInicial": {"modeloFluidoComposicional": True}}) == "compositional"
    assert rm.fluid({"configuracaoInicial": {}}) == "blackoil"
    assert rm.fluid({"sistema": "INJETOR"}) is None  # an injector picks its fluid elsewhere


def test_transient_adds_a_tempo_object_only_when_missing():
    doc = {"configuracaoInicial": {"transiente": False}}
    assert rm.regime_changes(doc, "transient") == [("/configuracaoInicial/transiente", True),
                                                   ("/tempo", rm.DEFAULT_TIME)]
    doc["tempo"] = {"tempoFinal": 10}
    assert rm.regime_changes(doc, "transient") == [("/configuracaoInicial/transiente", True)]
    assert rm.regime_changes(doc, "steady") == []  # already steady: nothing to write
    assert rm.regime_changes({}, "transient")[0] == ("/configuracaoInicial", {"transiente": True})


def test_a_fluid_choice_writes_both_flags():
    doc = {"configuracaoInicial": {"modeloFluidoTabelaFlash": True}}
    assert rm.fluid_changes(doc, "compositional") == [("/configuracaoInicial/modeloFluidoTabelaFlash", False),
                                                      ("/configuracaoInicial/modeloFluidoComposicional", True)]
    assert rm.fluid_changes(doc, "table") == [("/configuracaoInicial/modeloFluidoComposicional", False)]
    with pytest.raises(ValueError):
        rm.fluid_changes(doc, "gas")


def test_set_values_is_one_edit_and_one_undo_step():
    doc = Document(STEADY)
    editor = Editor(doc, None)
    editor.set_values(rm.regime_changes(_value(doc), "transient") + rm.fluid_changes(_value(doc), "table"),
                      doc.revision)
    value = json.loads(doc.text)
    assert value["configuracaoInicial"] == {"transiente": True, "modeloFluidoTabelaFlash": True,
                                            "modeloFluidoComposicional": False}
    assert value["tempo"] == rm.DEFAULT_TIME
    assert '\n  "tempo": {\n    "tempoFinal": 3600,' in doc.text  # laid out like the file
    assert doc.undo() and doc.text == STEADY


# ---------------------------------------------------------------- the command bar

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
    app.setApplicationName(f"mode-{tmp_path.name}")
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


def test_the_bar_shows_and_changes_the_open_model(window, tmp_path, qtbot):
    from marlim3_ui.core.i18n import tr

    mode = window.command_bar.mode
    assert not mode.action.isVisible()  # no model open
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    tab = window.open_path(folder / DEMO.name)
    qtbot.waitUntil(lambda: mode.regime_btn.text() == tr("mode.regime.transient"), timeout=5000)
    assert mode.action.isVisible() and mode.fluid_btn.text() == tr("mode.fluid.blackoil")
    assert not mode.regime_btn.icon().isNull() and not mode.fluid_btn.icon().isNull()  # a clock, a droplet
    mode.fluid_btn.menu().aboutToShow.emit()
    texts = [a.text() for a in mode.fluid_btn.menu().actions()]
    assert texts[-1] == tr("mode.edit.fluid")  # Editar fluidos…, last
    mode.fluid_btn.menu().actions()[-1].trigger()
    assert tab.current_view() == "fluids"
    actions = {a.data(): a for a in mode.fluid_btn.menu().actions() if a.data()}
    assert list(actions) == list(rm.FLUIDS) and actions["blackoil"].isChecked()
    actions["compositional"].trigger()
    cfg = tab.docs.value["configuracaoInicial"]
    assert cfg["modeloFluidoComposicional"] is True and cfg["modeloFluidoTabelaFlash"] is False
    assert mode.fluid_btn.text() == tr("mode.fluid.compositional") and tab.docs.doc.dirty
    tab.docs.undo()
    assert mode.fluid_btn.text() == tr("mode.fluid.blackoil")
    # Permanente, then back to Transiente: the model's own tempo is kept
    tempo = tab.docs.value["tempo"]
    assert mode.choose("regime", "steady") and mode.regime_btn.text() == tr("mode.regime.steady")
    assert mode.choose("regime", "transient") and tab.docs.value["tempo"] == tempo


def test_transient_without_tempo_adds_one_and_says_so(window, tmp_path, qtbot):
    from marlim3_ui.core.i18n import tr

    path = tmp_path / "steady.mr3"
    path.write_text(STEADY, encoding="utf-8")
    tab = window.open_path(path)
    mode = window.command_bar.mode
    qtbot.waitUntil(lambda: mode.regime_btn.text() == tr("mode.regime.steady"), timeout=5000)
    notices: list[str] = []
    window.svc.notice.connect(notices.append)
    assert mode.choose("regime", "transient")
    assert tab.docs.value["tempo"] == rm.DEFAULT_TIME and tab.docs.value["configuracaoInicial"]["transiente"]
    assert notices and "tempo" in notices[-1]
    assert not mode.choose("regime", "transient")  # nothing left to change
