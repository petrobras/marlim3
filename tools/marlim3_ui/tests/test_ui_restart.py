"""Going on from a saved state (``core/restart.py``, ``ui/continue_run.py``)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from marlim3_ui.core import restart, templates  # noqa: E402
from marlim3_ui.core import schema as schema_mod  # noqa: E402

CELLS = 24  # of the well of the template


def state_text(time: float = 600, cells: int = CELLS, gas: int = 0, pig: int | None = None) -> str:
    def row(kind: str, i: int) -> str:
        values = ["1.5"] * 120
        values[restart.PIG_PLACE] = "1" if i == pig else "0"
        return f"Celula de {kind}= {i} -> " + " ; ".join(values)

    lines = ["****", "Quem vive de navegar", "****", "", "variavel de Sistema de Escoamento=  -> 100.0 ; 100"]
    lines += [row("producao", i) for i in range(cells)] + [row("servico", i) for i in range(gas)]
    return "\n".join([*lines, "", f" Tempo =  {time:g}"])


def write_state(folder: Path, time: float = 600, **kw) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Saida{time:.0f}-well.snp"
    path.write_text(state_text(time, **kw), encoding="latin-1")
    return path


def transient(**more) -> dict:
    model = templates.well({})
    model["configuracaoInicial"]["transiente"] = True
    model["tempo"] = {"tempoFinal": 1200, "tempos": [0, 1000], "dtmax": [1, 5]}
    model.update(more)
    return model


# ---------------------------------------------------------------- the files


def test_a_state_says_its_time_and_its_cells(tmp_path):
    state = restart.read_state(write_state(tmp_path, 600.5, gas=3))
    assert (state.time, state.cells, state.gas_cells, state.pig, state.origin) == (600.5, CELLS, 3, False, None)
    assert restart.read_state(write_state(tmp_path, 700, pig=4)).pig


@pytest.mark.parametrize("text", ["", "no state", state_text().replace("Tempo", "x"), state_text(cells=0),
                                  state_text().replace("1.5", "nan", 1), state_text().replace("1.5 ;", "-nan ;", 3)])
def test_what_cannot_be_gone_on_from_is_refused(text, tmp_path):
    (tmp_path / "a.snp").write_text(text, encoding="latin-1")
    with pytest.raises(restart.BadState):
        restart.read_state(tmp_path / "a.snp")


def test_the_states_of_a_run_come_latest_first(tmp_path):
    for t in (600, 1200, 90):
        write_state(tmp_path, t)
    (tmp_path / "Tramo0-Saida5-net.snp").write_text("a branch of a network")
    names = [p.name for p in restart.states_in(tmp_path)]
    assert names == ["Saida1200-well.snp", "Saida600-well.snp", "Saida90-well.snp"]
    assert restart.states_in(tmp_path / "none") == []


def test_a_copy_keeps_the_time_of_the_whole_simulation(tmp_path):
    first = restart.read_state(write_state(tmp_path))
    restart.save_state(first, tmp_path / "b.snp", 600)
    copy = restart.read_state(tmp_path / "b.snp")
    assert (copy.time, copy.origin, copy.cells) == (600, 600, CELLS)
    restart.save_state(copy, tmp_path / "c.snp", 1800)
    assert (tmp_path / "c.snp").read_text().count("Origem") == 1
    assert restart.read_state(tmp_path / "c.snp").origin == 1800
    model = {"configuracaoInicial": {"condicaoInicial": 2, "SnapShotArq": "c.snp"}}
    assert restart.origin_of(model, tmp_path) == 1800
    assert restart.origin_of({"configuracaoInicial": {}}, tmp_path) == 0
    assert restart.origin_of({"configuracaoInicial": {"condicaoInicial": 2, "SnapShotArq": "x.snp"}}, tmp_path) == 0


# ---------------------------------------------------------------- the model


def test_a_schedule_goes_on_where_it_was():
    model = transient(separador={"tempo": [0, 400, 800, 1200], "pressao": [80, 80, 100, 90]},
                      master1={"comprimentoMedido": 2000, "tempo": [0, 300], "abertura": [0, 1], "x1": [0, 1],
                               "cv1": [0, 5]})
    before = json.dumps(model)
    made = restart.continuation(model, 600, 900, "s.snp")
    assert json.dumps(model) == before
    assert made.model["separador"] == {"tempo": [0, 200, 600], "pressao": [90, 100, 90]}
    valve = made.model["master1"]  # its Cv curve is as long as its schedule, and is not one
    assert (valve["tempo"], valve["abertura"], valve["x1"], valve["cv1"]) == ([0], [1], [0, 1], [0, 5])
    assert made.model["tempo"] == {"tempoFinal": 900, "tempos": [0, 400], "dtmax": [3.4, 5]}
    assert made.changing == ("tempo", "separador")
    cfg = made.model["configuracaoInicial"]
    assert (cfg["condicaoInicial"], cfg["SnapShotArq"], cfg["transiente"]) == (2, "s.snp", True)


def test_each_schedule_of_an_ipr_has_its_own_instants():
    model = transient()
    model["ipr"][0].update({"tempoPressaoEstatica": [0, 1000], "pressaoEstatica": [300, 200], "tempoip": [0, 100],
                            "ip": [10, 20]})
    ipr = restart.continuation(model, 500, 100, "s.snp").model["ipr"][0]
    assert (ipr["tempoPressaoEstatica"], ipr["pressaoEstatica"]) == ([0, 500], [250, 200])
    assert (ipr["tempoip"], ipr["ip"]) == ([0], [20])


def test_instants_to_write_at_and_pigs_move_too():
    model = transient(pig=[{"tempo": 100, "lancador": 1}, {"tempo": 900, "lancador": 1}])
    model["perfilProducao"]["tempo"] = [0, 300, 600, 900, 1200]
    model["tempo"]["gravaMomento"] = [600, 1000]
    made = restart.continuation(model, 600, 400, "s.snp")
    assert made.model["perfilProducao"]["tempo"] == [0, 300]
    assert made.model["tempo"]["gravaMomento"] == [400]
    assert [p["tempo"] for p in made.model["pig"]] == [300] and made.pigs_gone == 1
    assert "pig" not in restart.continuation(model, 1000, 400, "s.snp").model


def test_every_schedule_of_the_schema_is_known():
    """A new one in the engine must be moved too."""
    schema = schema_mod.for_language("pt")
    assert schema is not None
    timed = {(k, t) for k, pairs in restart.SCHEDULES.items() for t, _c in pairs}
    timed |= {(child, t) for (_p, child), pairs in restart.NESTED.items() for t, _c in pairs} | set(restart.INSTANTS)
    columns = {(k, c) for k, pairs in restart.SCHEDULES.items() for _t, cs in pairs for c in cs}
    found: set[tuple[str, str]] = set()

    def walk(owner: str, node: dict) -> None:
        for name, child in (node.get("properties") or {}).items():
            timed_name = name.startswith("tempo") or name in ("Tsonico", "TcorrecaoModComp")
            if child.get("type") == "array" and timed_name:
                found.add((owner, name))
            walk(name if child.get("properties") or child.get("items") else owner, child)
        items = node.get("items")
        if isinstance(items, dict):
            walk(owner, items)

    walk("", schema.schema)
    assert found and found <= timed, found - timed
    for key, column in columns:
        help_ = schema.subschema(f"/{key}/{column}") or schema.subschema(f"/{key}/0/{column}")
        assert help_ is not None or (key, column) == ("fontePressao", "check"), (key, column)


# ---------------------------------------------------------------- the window

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog  # noqa: E402

from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import continue_run  # noqa: E402


@pytest.fixture
def well(tmp_path) -> Path:
    path = templates.write_new(tmp_path / "well.mr3", transient(separador={"tempo": [0, 800], "pressao": [80, 100]}))
    write_state(tmp_path / "well", 600)
    write_state(tmp_path / "well", 1200)
    return path


def dialog(path: Path, qtbot, folder: Path | None = None) -> continue_run.ContinueDialog:
    d = continue_run.ContinueDialog(path, json.loads(path.read_text(encoding="utf-8")),
                                    folder or path.parent / path.stem)
    qtbot.addWidget(d)
    return d


def test_the_new_model_goes_beside_the_first_with_its_state(well, qtbot):
    d = dialog(well, qtbot)
    assert d.states.count() == 2 and d.state.time == 1200 and d.name.text() == "well-1200s"
    d.states.setCurrentIndex(1)
    assert d.name.text() == "well-600s" and "separador" in d.what.text()
    d.duration.set_value(900)
    d.accept()
    assert d.result() == QDialog.DialogCode.Accepted and d.created == well.parent / "well-600s.mr3"
    made = json.loads(d.created.read_text(encoding="utf-8"))
    assert made["separador"] == {"tempo": [0, 200], "pressao": [95, 100]}
    assert made["configuracaoInicial"]["SnapShotArq"] == "well-600s.snp"
    assert restart.origin_of(made, well.parent) == 600
    # and from that one, once more
    write_state(well.parent / "well-600s", 900)
    again = dialog(d.created, qtbot)
    assert again.name.text() == "well-1500s"
    again.accept()
    assert restart.origin_of(json.loads(again.created.read_text(encoding="utf-8")), well.parent) == 1500


def test_what_was_there_is_never_written_over(well, qtbot):
    (well.parent / "mine.snp").write_text("mine")
    d = dialog(well, qtbot)
    d.name.setText("mine")
    d.accept()
    assert d.created is None and "mine.snp" in d.said.text()
    assert (well.parent / "mine.snp").read_text() == "mine" and not (well.parent / "mine.mr3").exists()


@pytest.mark.parametrize("kw, key", [({"pig": 3}, "continue.pig"), ({"cells": 10}, "continue.cells"),
                                     ({"gas": 5}, "continue.cells")])
def test_a_state_that_does_not_fit_cannot_be_chosen(kw, key, well, qtbot):
    folder = well.parent / "other"
    write_state(folder, 50, **kw)
    d = dialog(well, qtbot, folder)
    assert not d.ok.isEnabled() and d.said.text().startswith(tr(key).split("{")[0])


def test_a_model_that_changed_after_its_run_says_so(well, qtbot):
    import hashlib

    from marlim3_ui.core.results import MANIFEST_FILE

    manifest = well.parent / "well" / MANIFEST_FILE
    manifest.write_text(json.dumps({"input": str(well), "inputHash": hashlib.sha256(well.read_bytes()).hexdigest()}))
    assert dialog(well, qtbot).said.text() == ""
    well.write_text(well.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    d = dialog(well, qtbot)
    assert d.said.text() == tr("continue.changed") and d.ok.isEnabled()  # told, not refused


def test_without_a_state_it_says_where_one_comes_from(well, qtbot):
    d = dialog(well, qtbot, well.parent / "none")
    assert not d.ok.isEnabled() and d.said.text() == tr("continue.none")


def test_the_command_opens_the_model_it_makes(window, well, monkeypatch):  # noqa: F811
    window.open_path(well)
    assert window.state().is_branch

    def accept(d) -> bool:
        d.accept()
        return d.created is not None

    monkeypatch.setattr(continue_run.ContinueDialog, "exec", accept)
    window.continue_run()
    assert window.current_tab().path.name == "well-1200s.mr3"


def test_a_case_of_results_goes_on_too(window, well, monkeypatch):  # noqa: F811
    from marlim3_ui.core import translation

    english = templates.write_new(well.parent / "en.mr3", translation.to_en(json.loads(well.read_text())))
    write_state(well.parent / "en", 600)
    monkeypatch.setattr(continue_run.ContinueDialog, "exec", lambda d: d.accept() or d.created is not None)
    window.continue_case(english, well.parent / "en")
    made = json.loads(window.current_tab().path.read_text(encoding="utf-8"))
    assert made["initialConfig"]["initialCondition"] == 2 and "configuracaoInicial" not in made
    told: list = []
    window.svc.problem.connect(lambda _area, text: told.append(text))
    (well.parent / "bad.mr3").write_text("{")
    window.continue_case(well.parent / "bad.mr3", well.parent)
    assert told and "bad.mr3" in told[0]


def test_the_states_to_save_are_typed_in_output(window, well):  # noqa: F811
    from marlim3_ui.ui.edit.output_view import SavedStates

    tab = window.open_path(well)
    tab.show_view("output")
    field = tab.findChild(SavedStates)
    try:
        us.set_current(us.UnitSystem(us.ENGINE, {"time": "h"}))
        field.line.setText("1, 0.5")
        field._typed()
        assert tab.docs.model["tempo"]["gravaMomento"] == [1800, 3600] and field.line.text() == "0.5, 1"
    finally:
        us.set_current(us.UnitSystem())
    field.line.setText("soon")
    field._typed()
    assert tab.docs.model["tempo"]["gravaMomento"] == [1800, 3600]


def test_trends_go_on_where_the_earlier_run_was(window, well, qtbot):  # noqa: F811
    d = dialog(well, qtbot)
    d.states.setCurrentIndex(1)
    d.accept()
    for folder in (well.parent / "well", well.parent / "well-600s"):
        folder.mkdir(exist_ok=True)
        (folder / "TENDP-10.dat").write_text(
            "# Label = Fundo\n Time (s) ; Pressure (kgf/cm2) ;\n0 ; 30 ;\n600 ; 50 ;\n")
        (folder / "resultado.log").write_text("{}")
        (folder / "marlim3-ui-job.json").write_text("{}")
    from marlim3_ui.core.results import MANIFEST_FILE
    for name in ("well", "well-600s"):
        (well.parent / name / MANIFEST_FILE).write_text(json.dumps({"input": str(well.parent / f"{name}.mr3")}))
    window.show_results([well.parent / "well", well.parent / "well-600s"])
    ws = window.results.folders
    ws.show_view("trends")
    qtbot.waitUntil(lambda: len(ws.trends.plot.getPlotItem().listDataItems()) == 2, timeout=5000)
    ends = lambda: sorted(float(c.xData[-1]) for c in ws.trends.plot.getPlotItem().listDataItems())  # noqa: E731
    assert ends() == [600, 1200] and not ws.trends.whole_time.isHidden() and "600" in ws.trends.status.text()
    ws.trends.whole_time.setChecked(False)
    qtbot.waitUntil(lambda: ends() == [600, 600], timeout=5000)
