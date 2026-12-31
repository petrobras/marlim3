"""The cooldown time of a shutdown (``core.cooldown``) and Resultados › Resfriamento.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_cooldown.py``
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.services import services  # noqa: E402
from marlim3_ui.core import cooldown as cd  # noqa: E402
from marlim3_ui.core import dat  # noqa: E402
from marlim3_ui.core import library as lib  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import unit_prefs  # noqa: E402

FLAT = ((20.0, 0.0), (20.0, 300.0))  # the envelope at 20 °C whatever the pressure
HOUR = 3600.0


# ---------------------------------------------------------------- the shut-in


def test_the_choke_is_the_last_valve_and_counts_when_fully_closed():
    model = {"chokeSup": {"tempo": [0, 7200, 7260, 9000], "abertura": [1, 1, 0, 0]},
             "master1": {"comprimentoMedido": 900, "tempo": [0, 100, 110], "abertura": [1, 1, 0]},
             "valvula": [{"comprimentoMedido": 2000, "tempo": [0, 50, 60], "abertura": [1, 1, 0]}]}
    found = cd.closings(model)
    assert [(c.key, c.start, c.end) for c in found] == [
        ("chokeSup", 7260, None), ("valvula", 60, None), ("master1", 110, None)]
    assert found[1].pointer == "/valvula/0" and found[1].position == 2000


def test_a_choke_that_never_closes_leaves_it_to_the_valve_before():
    model = {"chokeSup": {"tempo": [0, 100], "abertura": [1, 0.2]},
             "master1": {"comprimentoMedido": 900, "tempo": [0, 100, 110], "abertura": [1, 1, 0]},
             "valvula": [{"ativo": False, "comprimentoMedido": 2000, "tempo": [0], "abertura": [0]}]}
    assert [c.key for c in cd.closings(model)] == ["master1"]
    assert cd.closings({}) == cd.closings(None) == []


def test_the_longest_closing_comes_first_and_the_one_the_run_starts_with_last():
    model = {"chokeSup": {"tempo": [0, 10, 20, 100, 110, 200, 210, 900, 910], "abertura": [0, 0, 1, 1, 0, 0, 1, 1, 0]}}
    assert [(c.start, c.end, c.from_start) for c in cd.closings(model)] == [
        (910, None, False), (110, 200, False), (0, 10, True)]


def test_a_valve_box_is_closed_by_either_of_its_valves():
    box = {"comprimentoMedido": 500, "caixaValvula": True, "tempoAberturaMon": [0, 100, 110], "aberturaMon": [1, 1, 0],
           "tempoAberturaJus": [0, 300, 310, 400], "aberturaJus": [1, 1, 0, 1]}
    assert [(c.start, c.end) for c in cd.closings({"valvula": [box], "master1": {"comprimentoMedido": 100}})] == [
        (110, None), (310, 310)]


# ---------------------------------------------------------------- the calculation


def history(times, temperature, holdup, pressure=100.0) -> cd.History:
    """Sections of 100 m; ``temperature`` and ``holdup``: a row for each instant."""
    temperature, holdup = np.array(temperature, float), np.array(holdup, float)
    n = temperature.shape[1]
    return cd.History(np.array(times, float), np.arange(n + 1) * 100.0, np.arange(n) * 100.0 + 50, None,
                      np.full(temperature.shape, pressure), temperature, holdup)


def test_a_wet_section_counts_and_the_crossing_is_in_a_straight_line():
    h = history([0, HOUR, 2 * HOUR], [[60, 40], [50, 30], [40, 10]], [[0.5, 0.5]] * 3)
    c = cd.work_out(h, FLAT, 0)
    assert c.first == c.wet and c.first is not None
    assert c.first.after == pytest.approx(1.5 * HOUR) and c.first.length == 150 and not c.first.pocket
    assert c.first.temperature == pytest.approx(20) and c.first.between == (HOUR, 2 * HOUR)
    assert cd.work_out(h, FLAT, 0, margin=5).first.after == pytest.approx(1.25 * HOUR)
    assert cd.work_out(h, FLAT, HOUR).first.after == pytest.approx(0.5 * HOUR)  # from the shut-in, not from 0
    assert cd.work_out(h, FLAT, 1.25 * HOUR).first.after == pytest.approx(0.25 * HOUR)  # and between two profiles


def test_a_dry_section_counts_only_with_liquid_downstream():
    cold_middle = [[60, 60, 60], [60, 10, 60]]
    drained = cd.work_out(history([0, HOUR], cold_middle, [[0.6, 0.0, 0.05]] * 2), FLAT, 0)
    assert drained.first is None and drained.wet is None and drained.until == HOUR  # only gas ahead
    pocket = cd.work_out(history([0, HOUR], cold_middle, [[0.0, 0.0, 0.6]] * 2), FLAT, 0)
    assert pocket.first is not None and pocket.first.pocket and pocket.first.length == 150 and pocket.wet is None
    assert cd.work_out(history([0, HOUR], cold_middle, [[0.0, 0.0, 0.6]] * 2), FLAT, 0, threshold=0.7).first is None


def test_the_two_conditions_are_looked_at_together():
    """Cold while it was dry, and wet only later: it counts from when the liquid comes."""
    h = history([0, HOUR, 2 * HOUR], [[60], [10], [10]], [[0.0], [0.0], [0.2]])
    first = cd.work_out(h, FLAT, 0).first
    assert first is not None and first.after == pytest.approx(1.5 * HOUR) and first.holdup == pytest.approx(0.1)
    # the liquid left before it was cold
    assert cd.work_out(history([0, HOUR, 2 * HOUR], [[60], [50], [10]], [[0.5], [0.0], [0.0]]), FLAT, 0).first is None


def test_inside_at_the_shut_in_is_zero_and_what_is_after_the_reopening_is_left():
    assert cd.work_out(history([0, HOUR], [[10], [5]], [[0.5]] * 2), FLAT, 0).first.after == 0
    h = history([0, HOUR, 2 * HOUR], [[60], [50], [10]], [[0.5]] * 3)
    c = cd.work_out(h, FLAT, 0, HOUR)
    assert c.first is None and c.reopened and c.until == HOUR
    late = cd.work_out(history([HOUR, 4 * HOUR], [[60], [10]], [[0.5]] * 2), FLAT, 0)
    assert late.late and late.uncertain
    with pytest.raises(cd.NoProfiles):
        cd.work_out(h, FLAT, 3 * HOUR)


def test_the_map_and_its_readings():
    h = history([0, HOUR], [[60, 60, 10, 10], [10, 10, 10, 10]], [[0.5, 0.0, 0.5, 0.0]] * 2)
    c = cd.work_out(h, FLAT, 0)
    states = cd.picture(h, c, width=4, height=10)
    assert states[0].tolist() == [cd.WET, cd.DRY, cd.INSIDE, cd.IGNORED]
    assert states[-1].tolist() == [cd.INSIDE, cd.POCKET, cd.INSIDE, cd.IGNORED]
    r = cd.reading(h, c, HOUR / 2, 120)
    assert r is not None and (r.length, r.temperature, r.inside, r.state) == (150, 35, -15, cd.DRY)
    assert cd.reading(h, c, HOUR / 2, 900) is None and cd.reading(h, c, 2 * HOUR, 120) is None


# ---------------------------------------------------------------- the files


def text(instants, header=None, bsw=0.3) -> str:
    """Four sections of 100 m that cool 10 °C an hour from 60, 50, 40 and 30 °C, the last two drained."""
    header = header or ("Comprimento (m) Fronteira F;Comprimento (m) Centro Volume C;Tempo (s);Pressao (kgf/cm2) C;"
                        "Temperatura (C) C;Holdup de liquido (-) C;BSW (-) C;\n")
    return header + "".join(
        f"{100 * k};{100 * k + 50};{t};{100 - k};{60 - 10 * k - 10 * t / HOUR};{(0.8, 0.6, 0.0, 0.0)[k]};{bsw};\n"
        for t in instants for k in range(4))


def test_the_profiles_are_read_in_either_language(tmp_path):
    english = "Length (m) F;Length (m) C;Time (s);Pressure (bar) C;Temperature (C) C;Liquid Holdup (-) C;BSW (-) C;\n"
    path = tmp_path / "PERFISP-0.dat"

    def read(_t: float) -> dat.Dataset:
        return dat.read(path)

    for header, scale in ((None, 1.0), (english, 1 / 0.980665)):
        path.write_text(text([0], header), encoding="utf-8")
        h = cd.history([0], read)
        assert h.edges.tolist() == [0, 100, 200, 300, 400] and h.length.tolist() == [50, 150, 250, 350]
        assert h.pressure[0] == pytest.approx(np.array([100, 99, 98, 97]) * scale, rel=1e-4)
        assert h.temperature[0].tolist() == [60, 50, 40, 30] and not h.dry_oil
    path.write_text(text([0], bsw=0), encoding="utf-8")
    assert cd.history([0], read).dry_oil
    path.write_text(text([0]).replace("Holdup de liquido", "Outra"), encoding="utf-8")
    with pytest.raises(cd.NoColumns, match="holdup de liquido"):
        cd.history([0], read)


def test_the_profiles_asked_for_keep_those_there_are():
    model = {"tempo": {"tempoFinal": 40 * HOUR}, "perfilProducao": {"tempo": [0, 7200], "pressao": True, "holdup": False}}
    changes = dict(cd.profile_changes(model, 7200))
    times = changes["/perfilProducao/tempo"]
    assert times[:3] == [0, 7200, 9000] and times[-1] == 40 * HOUR and max(np.diff(times[1:])) <= 1800
    asked = {**model["perfilProducao"], **{k.rsplit("/", 1)[1]: v for k, v in changes.items()}}
    assert all(asked[k] is True for k in cd.NEEDED)
    done = {**model, "perfilProducao": asked}
    assert cd.profile_changes(done, 7200) == []  # nothing left to ask for
    short = dict(cd.profile_changes(model, 7200, 7200 + HOUR))["/perfilProducao/tempo"]
    assert max(np.diff(short[1:])) <= 180 and short[-1] == 7200 + HOUR  # until it opens again
    assert cd.profile_changes({}, 0) == [] and cd.profile_changes(model, 50 * HOUR) == []


# ---------------------------------------------------------------- the view


@pytest.fixture
def case(tmp_path) -> Path:
    folder = tmp_path / "stop"
    folder.mkdir()
    for i in range(6):
        t = i * HOUR
        (folder / f"PERFISP-{t:g}.dat").write_text(text([t]), encoding="utf-8")
    folder.with_suffix(".mr3").write_text(json.dumps({
        "configuracaoInicial": {"transiente": True}, "tempo": {"tempoFinal": 5 * HOUR},
        "chokeSup": {"ativo": True, "tempo": [0, 3000, HOUR], "abertura": [1, 1, 0]},
        "perfilProducao": {"tempo": [i * HOUR for i in range(6)], "pressao": True}}), encoding="utf-8")
    return folder


@pytest.fixture
def curve(prefs, tmp_path):  # noqa: F811
    """The hydrate curve in use: 25 °C at every pressure of the line."""
    folder = tmp_path / "library"
    path = lib.save_profile(folder, lib.Profile("hydrate", "flat", [0, 25, 25.001], [1, 1, 400]))
    prefs.setValue(pref.LIBRARY_FOLDER.name, str(folder))
    prefs.setValue(pref.RESULTS_PT_HYDRATE.name, str(path))
    return path


def shown(window, qtbot, folder: Path):  # noqa: F811
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("cooldown")
    qtbot.waitUntil(lambda: ws.cooldown.found is not None, timeout=5000)
    return ws.cooldown


def test_the_view_says_the_time_and_where(window, curve, case, qtbot):  # noqa: F811
    v = shown(window, qtbot, case)
    assert v.start.currentText() == tr("cooldown.start.valve", valve=tr("equip.chokeSup"), time="1 h")
    # the second section, 50 °C at 0 s, gets to 25 °C at 2.5 h: 1.5 h after the choke closes; the drained two do not count
    assert v.answer.text() == tr("cooldown.answer", time="1.5 h") and v.result.first.length == 150
    assert "150 m" in v.first.text() and "0.60" in v.first.text() and not v.wet.isVisibleTo(v) and not v.notes.text()
    assert v.map.states is not None and set(np.unique(v.map.states)) == {cd.WET, cd.DRY, cd.INSIDE, cd.IGNORED}
    v.margin.setValue(5)
    assert v.answer.text() == tr("cooldown.answer", time="1.0 h")
    v.holdup.setValue(0.7)
    assert v.result.first.length == 50 and services().prefs.get(pref.RESULTS_COOLDOWN_HOLDUP) == 0.7
    v.start.setCurrentIndex(v.start.findData(-1))
    assert v.instant.isVisibleTo(v) and v.instant.value() == 1  # it goes on from the one shown
    v.instant.setValue(0)
    assert v.answer.text() == tr("cooldown.answer", time="3.0 h")
    v.holdup.setValue(0.9)
    assert v.answer.text() == tr("cooldown.answer.more", time="5.0 h")


def test_the_view_follows_the_units(window, curve, case, qtbot):  # noqa: F811
    v = shown(window, qtbot, case)
    v.margin.setValue(5)
    unit_prefs.choose(services().prefs, us.UnitSystem(us.FIELD))
    try:
        assert v.margin.value() == pytest.approx(9) and v.margin.suffix().strip() == "°F"
        assert "492 ft" in v.first.text() and "°F" in v.first.text()
        v.margin.setValue(18)
        assert services().prefs.get(pref.RESULTS_COOLDOWN_MARGIN) == pytest.approx(10)
    finally:
        unit_prefs.choose(services().prefs, us.UnitSystem())


def test_the_instants_follow_the_unit_of_time(window, curve, case, qtbot):  # noqa: F811
    v = shown(window, qtbot, case)
    v.start.setCurrentIndex(v.start.findData(-1))
    answer = v.answer.text()
    assert v.unit.currentData() == "h"  # at first here
    v.unit.choose("h")
    assert v.instant.suffix() == " h" and v.instant.value() == 1 and v.answer.text() == answer
    assert v.start.itemText(0) == tr("cooldown.start.valve", valve=tr("equip.chokeSup"), time="1 h")
    v.instant.setValue(0)
    assert v.interval() == (0, None) and v.answer.text() == tr("cooldown.answer", time="2.5 h")
    v.unit.choose("min")
    assert v.answer.text() == tr("cooldown.answer", time="150 min")
    assert tr("cooldown.axis.time", unit="min") in v.map.getAxis("left").labelText
    v.instant.setValue(0.5)
    assert v.interval() == (30, None)
    v.unit.choose("s")
    assert v.instant.value() == 30 and tr("cooldown.axis.time", unit="s") in v.map.getAxis("left").labelText
    assert v.answer.text().endswith(" s")


def test_the_view_says_what_is_missing(window, case, qtbot):  # noqa: F811
    v = shown(window, qtbot, case)
    assert v.first.text() == tr("cooldown.noHydrate") and v.result is None and not v.answer.isVisibleTo(v)
    case.with_suffix(".mr3").write_text("{}", encoding="utf-8")
    v.page.refresh()
    qtbot.waitUntil(lambda: v.found is not None and not v.found.closings, timeout=5000)
    assert v.start.count() == 1 and v.instant.isVisibleTo(v)


def test_the_profiles_are_added_to_the_model(window, curve, case, qtbot):  # noqa: F811
    v = shown(window, qtbot, case)
    v.add_btn.click()
    tab = window.current_tab()
    assert tab.path == case.with_suffix(".mr3") and tab.docs.doc.dirty
    profile = tab.docs.model["perfilProducao"]
    assert len(profile["tempo"]) > 20 and all(profile[k] for k in cd.NEEDED)
    assert v.notes.text() == tr("cooldown.add.done")
    v.add_btn.click()
    assert v.notes.text() == tr("cooldown.add.none")
    tab.docs.undo()
    assert not tab.docs.doc.dirty  # one step
