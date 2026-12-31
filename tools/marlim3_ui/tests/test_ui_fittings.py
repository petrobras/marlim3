"""The equipment along the line of Resultados › 3D, what it does at an instant, the gas in the annulus, and how both
drawings show them.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_fittings.py``
"""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.core import dat  # noqa: E402
from marlim3_ui.core import fittings as ft  # noqa: E402
from marlim3_ui.core import flow_scene as fs  # noqa: E402
from marlim3_ui.core import pigs  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_flow_scene import (  # noqa: E402, F401 (fixtures)
    OFFSHORE_CELLS, drawing_of, flow_at, gas_lifted, layout_of, offshore, scene_of,
)
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.tests.test_ui_results_3d import shown, write_case  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui.design.flow import flow_colors, scene_colors  # noqa: E402
from marlim3_ui.ui.scene3d import fittings, labels  # noqa: E402
from marlim3_ui.ui.scene3d.scenery import VERTEX, Shown, rgb  # noqa: E402

LOWER, UPPER = 350.0, 650.0  # m from the bottom: the two gas-lift valves, at 3150 and 2850 m of the gas line
COLORS = scene_colors("dark")


def valve(at: float, kind: int = 0) -> dict:
    return {"comprimentoMedidoProducao": at, "comprimentoMedidoServico": 3500 - at, "tipoValvula": kind,
            "diametroOrificio": 0.008, "razaoArea": 0.1, "colunaEanular": False}


def lifted(kind: int = 0, **over) -> dict:
    return gas_lifted(**{"fonteGasLift": [valve(LOWER, kind), valve(UPPER, kind)],
                         "master1": {"ativo": True, "comprimentoMedido": 1000, "tempo": [0, 100, 200], "abertura": [1, 1, 0]},
                         "master2": {"ativo": True, "comprimentoMedido": 2500, "tempo": [0], "abertura": [1]}, **over})


def service_text(pressure: float = 220.0, through: tuple[float, float] = (60000.0, 40000.0), total: float = 100000.0,
                 instants=(0,), rate: bool = True, speed: bool = True) -> str:
    """The gas line of ``gas_lifted``: 33 cells of 100 m, with what goes through the (lower, upper) valve."""
    head = ["Comprimento (m) F", "Comprimento (m) C", "Tempo (s)", "Pressao (kgf/cm2) C", "Temperatura (C) C"]
    head += ["Velocidade superficial do gas (m/s) F"] if speed else []
    head += ["Vazao volumetrica standard de gas (sm3/d) F"] if rate else []
    rows = []
    for t in instants:
        for i in range(33):
            s = 100.0 * i
            q = total - (through[1] if s >= 2850 else 0) - (through[0] if s >= 3150 else 0)
            row = [s, s + 50, t, pressure, 40] + ([q / 200000] if speed else []) + ([q] if rate else [])
            rows.append(";".join(map(str, row)) + ";\n")
    return ";".join(head) + ";\n" + "".join(rows)


def gas_at(**kw) -> ft.Gas:
    found = ft.gas_of(dat.parse(service_text(**kw), "PERFISG-0.dat"))
    assert found is not None
    return found


def works(doc: dict, gas: ft.Gas | None = None, time: float = 0.0) -> ft.Work:
    drawing = fs.draw(layout_of(doc))
    flow = replace(flow_at(OFFSHORE_CELLS, 2), time=time)
    return ft.work(drawing, ft.find(doc, drawing.layout), flow, gas,
                   gas.fastest(drawing.layout) if gas is not None else 0.0)


def said(work: ft.Work) -> dict[str, str]:
    """What each piece does, the gas-lift valves by their position."""
    return {f.key if f.asked is None else f"{f.key} {f.asked:g}": state.word for f, state in work.fittings}


# ---------------------------------------------------------------- what they do


def test_the_equipment_is_found_along_the_line_and_the_gas_line():
    doc = lifted(bcs=[{"comprimentoMedido": 150, "tempo": [0], "frequencia": [60]}],
                 chokeInj={"ativo": True, "tempo": [0], "abertura": [0.5]})
    found = {f.key: f for f in ft.find(doc, layout_of(doc)) if f.kind != ft.GAS_LIFT}
    assert found["bcs"].kind == ft.PUMP and found["bcs"].s == pytest.approx(200)  # between two cells
    assert found["master1"].s == pytest.approx(1000) and found["master2"].beside and found["master2"].s == 1000
    assert found["chokeInj"].s is None  # on the gas line, which is not drawn
    lifts = [f for f in ft.find(doc, layout_of(doc)) if f.kind == ft.GAS_LIFT]
    assert [(f.s, f.service, f.asked) for f in lifts] == [(350, 3150, 350), (650, 2850, 650)]
    without_opening = offshore(master1={"ativo": True, "comprimentoMedido": 1000})
    assert "master1" not in {f.key for f in ft.find(without_opening, layout_of(without_opening))}


def test_a_gas_lift_valve_is_open_while_the_annulus_has_the_higher_pressure():
    work = works(lifted(), gas_at())
    assert said(work)["fonteGasLift 350"] == said(work)["fonteGasLift 650"] == ft.OPEN
    passing = [state.passing for f, state in work.fittings if f.kind == ft.GAS_LIFT]
    assert passing == [pytest.approx(60000), pytest.approx(40000)]
    # the tubing has 193 kgf/cm2 at the lower valve and 187 at the upper one
    between = works(lifted(), gas_at(pressure=190, through=(0, 100000)))
    assert (said(between)["fonteGasLift 350"], said(between)["fonteGasLift 650"]) == (ft.CLOSED, ft.OPEN)
    assert said(works(lifted(), gas_at(pressure=100, through=(0, 0), total=0)))["fonteGasLift 650"] == ft.CLOSED


def test_the_bellows_of_a_calibrated_valve_can_keep_it_closed_with_the_higher_pressure():
    work = works(lifted(kind=ft.CALIBRATED), gas_at(through=(100000, 0)))
    assert (said(work)["fonteGasLift 350"], said(work)["fonteGasLift 650"]) == (ft.OPEN, ft.CLOSED)
    assert said(works(lifted(kind=ft.CALIBRATED), gas_at(rate=False)))["fonteGasLift 350"] == ft.UNKNOWN
    assert said(works(lifted(kind=ft.CALIBRATED), gas_at(pressure=100, rate=False)))["fonteGasLift 350"] == ft.CLOSED


def test_without_the_profile_of_the_gas_line_the_valves_are_not_known_and_no_gas_is_drawn():
    work = works(lifted())
    assert said(work)["fonteGasLift 350"] == ft.UNKNOWN and work.gas is None and work.pace == 0
    assert said(work)["master1"] == ft.OPEN  # the schedule tells


@pytest.mark.parametrize("time, word, opening", [(0, ft.OPEN, 1), (150, ft.PARTIAL, 0.5), (200, ft.CLOSED, 0),
                                                 (900, ft.CLOSED, 0)])
def test_a_valve_follows_its_schedule_in_straight_lines(time, word, opening):
    state = next(state for f, state in works(lifted(), time=time).fittings if f.key == "master1")
    assert (state.word, state.opening) == (word, pytest.approx(opening))


def test_pumps_and_sources_are_on_or_off():
    doc = offshore(bcs=[{"comprimentoMedido": 150, "tempo": [0, 10], "frequencia": [60, 0], "FrequenciaMinima": 20}],
                   fonteGas=[{"comprimentoMedido": 1500, "tempo": [0, 10], "vazaoGas": [0, 50000]}])
    assert said(works(doc)) | {} == {**said(works(doc)), "bcs": ft.ON, "fonteGas": ft.OFF}
    assert said(works(doc, time=9))["bcs"] == ft.OFF  # 6 Hz, below its lowest speed
    assert said(works(doc, time=10))["fonteGas"] == ft.ON


def test_the_gas_goes_down_the_annulus_and_stands_still_below_the_last_valve_that_takes_it():
    gas = works(lifted(), gas_at(through=(0, 100000), pressure=190)).gas
    assert gas is not None
    s = np.linspace(200, 1000, len(gas.along))
    assert np.all(gas.speed[s > 760] < 0) and np.all(gas.speed[s < 600] == 0)  # against the production
    assert np.all(np.diff(gas.phase) > 0)
    slower = works(lifted(), gas_at()).gas
    assert slower is not None and abs(slower.speed[-1]) > abs(slower.speed[len(s) // 4]) > 0  # some left at the upper one


# ---------------------------------------------------------------- how it is drawn


def test_what_is_near_another_is_drawn_aside_and_nothing_leaves_the_line():
    doc = lifted(valvula=[{"comprimentoMedido": 1000 + k, "tempo": [0], "abertura": [1]} for k in (5, 10)],
                 chokeSup={"ativo": True, "tempo": [0], "abertura": [0.2]})
    drawing = fs.draw(layout_of(doc))
    work = works(doc)
    places = [s for (f, _state), s in zip(work.fittings, fittings.positions(drawing, work)) if f.kind == ft.VALVE and s]
    along = np.sort(np.interp(places, drawing.s, drawing.along))
    assert len(along) == 4 and np.all(np.diff(along) >= 3.8 * drawing.radius.min())
    assert max(places) <= drawing.s[-1]


def test_the_colours_say_what_each_piece_does():
    opened, closed, partly = (ft.State(word, 0.5) for word in (ft.OPEN, ft.CLOSED, ft.PARTIAL))
    master, lift = (ft.Fitting("x", "", kind, {}, 0.0) for kind in (ft.VALVE, ft.GAS_LIFT))
    assert [fittings.colour(master, s, COLORS) for s in (opened, closed, partly)] == [
        COLORS.open, COLORS.closed, COLORS.partial]
    assert [fittings.colour(lift, s, COLORS) for s in (opened, closed)] == [COLORS.lift, COLORS.lift_shut]


def test_an_open_gas_lift_valve_lets_the_gas_through_and_a_closed_one_does_not():
    doc = lifted()
    drawing, eye = fs.draw(layout_of(doc)), np.array((0.0, 0.0, 3.0))
    for gas, blue in ((gas_at(), True), (gas_at(pressure=100, through=(0, 0), total=0), False)):
        work = works(doc, gas)
        picture = fittings.gas_lift(drawing, work, 0.3, eye, 0.001, COLORS)
        assert picture.shape[1] == VERTEX and np.isfinite(picture).all()
        assert bool(np.isclose(picture[:, 6:9], rgb(COLORS.lift)).all(axis=1).any()) is blue
        assert bool(len(fittings.gas_marks(drawing, work.gas, 0.3, eye, 0.001, COLORS))) is blue


def test_an_orifice_and_a_venturi_are_simpler_than_a_calibrated_valve_and_told_apart():
    eye = np.array((0.0, 0.0, 3.0))
    for gas in (gas_at(), gas_at(pressure=100, through=(0, 0), total=0)):
        drawn = {}
        for kind in (ft.ORIFICE, ft.CALIBRATED, ft.VENTURI):
            doc = lifted(kind=kind)
            drawing = fs.draw(layout_of(doc))
            drawn[kind] = fittings.gas_lift(drawing, works(doc, gas), 0.3, eye, 0.001, COLORS)
        reach = {kind: float(np.abs(picture[:, 0] - fs.draw(layout_of(lifted())).at(LOWER)[0]).max())
                 for kind, picture in drawn.items()}
        assert max(reach[ft.ORIFICE], reach[ft.VENTURI]) < reach[ft.CALIBRATED]  # they stay in the annulus
        assert len(drawn[ft.ORIFICE]) == len(drawn[ft.VENTURI]) < len(drawn[ft.CALIBRATED])
        assert not np.allclose(drawn[ft.ORIFICE][:, :3], drawn[ft.VENTURI][:, :3])


def test_both_drawings_show_the_equipment_and_the_gas_moving(drawing_of):  # noqa: F811 - the fixture
    doc = lifted()
    scene = scene_of(doc)
    drawing_of.set_colors(flow_colors("dark"), COLORS)
    drawing_of.set_scene(scene.scenery, scene.drawing, scene.stage)
    drawing_of.set_stations(fs.stations(scene.drawing, flow_at(OFFSHORE_CELLS, 2)))
    camera = scene.close_up(int(np.argmin(np.abs(scene.drawing.s - LOWER))), 20.0, 0.0)

    def picture(work: ft.Work, gas: float = 0.0, equipment: bool = True):
        drawing_of.set_work(work)
        drawing_of.set_shown(Shown(equipment=equipment))
        return drawing_of.image(camera, 240, 240, 0.0, 1.0, gas)

    bare = picture(ft.Work())
    opened, shut = works(doc, gas_at()), works(doc, gas_at(pressure=100, through=(0, 0), total=0))
    assert picture(opened) != bare and picture(shut) != bare and picture(opened) != picture(shut)
    assert picture(opened, 0.0) != picture(opened, 0.4)  # the gas has moved
    assert picture(shut, 0.0) == picture(shut, 0.4)
    assert picture(shut, equipment=False) == bare


# ---------------------------------------------------------------- the tab


def lifted_case(folder, instants=(0,), service=(0,), doc=None, **kw):
    write_case(folder, doc or lifted(), instants=instants)
    if service:
        (folder / "PERFISG-0.dat").write_text(service_text(instants=service, **kw), encoding="utf-8")
    return folder


def rows(view) -> list[str]:
    return [view.fittings.item(i).text() for i in range(view.fittings.count())]


def test_the_tab_lists_the_equipment_and_goes_to_it(shown, tmp_path):  # noqa: F811 - the fixture
    view = shown(lifted_case(tmp_path / "caso"))
    assert view.status.isHidden() and view.canvas.gas_pace > 0 and view.canvas.moves()
    assert "VGL 350 m: aberta · 60000 Sm3/d" in rows(view) and "Master 1: aberta" in rows(view)
    tips = [view.fittings.item(i).toolTip() for i in range(view.fittings.count())]
    assert sum(tr("results.scene.lift.orifice") in tip for tip in tips) == 2
    names = {(label.name, label.strong): label.color for label in view.canvas.labels}
    assert names["VGL 650 m", "aberta"] == scene_colors("").lift
    assert names["ANM", "181 kgf/cm2"] == COLORS.open  # the wellhead says what its valve does
    view.fittings.itemClicked.emit(view.fittings.item(rows(view).index("VGL 350 m: aberta · 60000 Sm3/d")))
    assert not view.canvas.whole and view.canvas.camera.target[1] < 0
    under = view.canvas.describe(350)
    assert "VGL 350 m: aberta · 60000 Sm3/d" in under and any(x.startswith("Anular: 220 kgf/cm2") for x in under)
    view.parts[pref.RESULTS_3D_EQUIPMENT].click()
    assert not view.canvas.shown.equipment and {x.name for x in view.canvas.labels} == {"ANM", "Plataforma", "Fundo"}


def test_the_equipment_follows_the_instant(shown, tmp_path):  # noqa: F811 - the fixture
    view = shown(lifted_case(tmp_path / "caso", instants=(0, 150, 200), service=(0,)))
    assert "Master 1: aberta" in rows(view) and "anular" not in view.canvas.caption
    view.time.slider.setValue(1)
    assert "Master 1: aberta 50 %" in rows(view)
    assert tr("results.scene.annulusTime", time="0.0 s") in view.canvas.caption  # its nearest instant is another
    view.time.slider.setValue(2)
    assert "Master 1: fechada" in rows(view)


def test_a_run_without_the_profile_of_the_gas_line_says_so(shown, tmp_path):  # noqa: F811 - the fixture
    view = shown(lifted_case(tmp_path / "caso", service=()))
    assert tr("results.scene.noService") in view.status.text()
    assert "VGL 350 m: estado desconhecido" in rows(view)


def test_a_line_without_equipment_has_no_list(shown, tmp_path):  # noqa: F811 - the fixture
    view = shown(write_case(tmp_path / "caso"))
    assert view.fittings.isHidden() == (view.fittings.count() == 0)
    assert not view.fittings.findItems("VGL", Qt.MatchFlag.MatchContains)


# ---------------------------------------------------------------- the pigs


def pigged(**over) -> dict:
    return offshore(pig=[{"ativo": True, "id": 0, "lancador": 1000, "recebedor": 3000, "tempo": 100, "folgaArea": 0.0,
                          "deltaPressao": 0.1, "cdPig": 0.84, **over}])


def trips_of(doc: dict, gas: float = 3.0, times=(0, 100, 300, 2000)):
    flows = [replace(flow_at(OFFSHORE_CELLS, 2, gas=gas), time=float(t)) for t in times]
    return pigs.trips(ft.find(doc, layout_of(doc)), flows)


def test_a_pig_goes_as_fast_as_the_mixture_from_its_launcher_to_its_receiver():
    (trip,) = trips_of(pigged())  # 3 m/s of gas and 1 of liquid
    start, end = trip.start, trip.end
    assert trip.at(50) == (pigs.WAITING, start) and trip.arrived and not trip.leaks
    word, s = trip.at(200)
    assert word == pigs.MOVING and s == pytest.approx(start + 400, abs=1)
    assert trip.times[-1] == pytest.approx(100 + (end - start) / 4, abs=1) and trip.at(1999) == (pigs.ARRIVED, end)
    assert trip.gap == 1700  # s without a profile
    (stopped,) = trips_of(pigged(folgaArea=0.1), gas=-1.0)
    assert stopped.at(2000) == (pigs.MOVING, start) and not stopped.arrived and stopped.leaks
    assert trips_of(pigged(tempo=5000)) == () and trips_of(offshore()) == ()  # after the run; no pig


def test_the_pig_is_drawn_where_it_is_while_it_travels():
    doc = pigged()
    drawing, found = fs.draw(layout_of(doc)), trips_of(doc)
    eye = np.array((0.0, 0.0, 3.0))
    for time, there in ((50, False), (200, True), (1999, False)):
        work = ft.Work(pigs.travelling(found, time))
        picture = fittings.pigs(drawing, work, eye, 1e-6, COLORS)
        assert bool(len(picture)) == there
        assert not len(fittings.solids(drawing, work, COLORS, ("#000000", "#ffffff")))
        if there:
            s = found[0].at(time)[1]
            assert np.abs(picture[:, :3].mean(0) - drawing.at(s)).max() < 2 * drawing.radius.max()


def test_the_view_says_where_the_pig_is_and_that_it_is_an_estimate(shown, tmp_path, qtbot):  # noqa: F811
    view = shown(write_case(tmp_path / "case", pigged(), instants=(0, 200, 2000)))

    def row() -> str:
        texts = [view.fittings.item(i).text() for i in range(view.fittings.count())]
        return next(t for t in texts if t.startswith(tr("results.scene.kit.pig.traveller") + ":"))

    assert row().endswith(tr("results.scene.state.waiting")) and not view.status.text()
    view.time.slider.setValue(1)
    qtbot.waitUntil(lambda: "≈" in row(), timeout=5000)
    assert "200" in view.status.text() or "1800" in view.status.text()
    pig = next(label for label in view.canvas.labels if "≈" in label.strong)
    placed = labels.place(view.canvas.labels, view.canvas.camera, 800, 600, labels.Fonts.of_window())
    where = next(item.anchor for item in placed if item.label is pig)
    assert not any(item.plate is not None and item.plate.contains(where) for item in placed)  # the pig is seen
    view.time.slider.setValue(2)
    qtbot.waitUntil(lambda: row().endswith(tr("results.scene.state.arrived")), timeout=5000)
    assert not view.status.text()
