"""Calculated variables of Resultados (``core.calculated``, ``ui.calculated``).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_calculated.py``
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

from PySide6.QtWidgets import QDialog  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.services import services  # noqa: E402
from marlim3_ui.core import calculated as calc  # noqa: E402
from marlim3_ui.core import dat, i18n  # noqa: E402
from marlim3_ui.core import library as lib  # noqa: E402
from marlim3_ui.core import results_service as rs  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import calculated as ui  # noqa: E402

ENVELOPE = ((0.0, 10.0), (10.0, 50.0), (20.0, 250.0))  # °C, kgf/cm²
TITLE = "ƒ Subresfriamento de hidrato"


def profile(folder: Path, pressures=(5, 30, 150), temperature=4.0, times=(0, 100)) -> Path:
    """Three cells of 100 m; the gas goes at 1, 2 and 3 m/s at their boundaries."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "PERFISP-0.dat").write_text(
        "Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (kgf/cm2) C;Temperatura (C) C;"
        "Velocidade superficial de gas (m/s) F;Velocidade superficial do liquido (m/s) F;\n" + "".join(
            f"{100 * i};{100 * i + 50};{t};{p};{temperature + t / 100};{i + 1};1;\n"
            for t in times for i, p in enumerate(pressures)))
    return folder


def trend(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "TENDP-10.dat").write_text(
        "# Label = Fundo\n Time (s) ; Pressure (kgf/cm2) ; Temperature (C) ;\n0 ; 30 ; 4 ;\n1 ; 50 ; 12 ;\n")
    return folder


def column(ds: dat.Dataset, start: str) -> list[float]:
    i = ds.column_index(lambda name: name.startswith(start))
    assert i >= 0, [c.name for c in ds.columns]
    return [row[i] for row in ds.rows]


def test_the_subcooling_is_the_envelope_at_the_pressure_of_the_point_less_its_temperature(tmp_path):
    folder = profile(tmp_path / "case")
    store = rs.ProfileStore()
    store.calculator = calc.Calculator((calc.BUILT_INS[0],), ENVELOPE)
    case = rs.ResultSet().add_folder(folder)[0]
    ps = store.profiles(case, "production")
    values = column(store.get(case, ps.where[0.0], 0.0), TITLE)
    assert values == pytest.approx([0 - 4, 5 - 4, 15 - 4])  # 5 kgf/cm² is under the curve: its end, 0 °C
    name = f"{TITLE} (C) C"
    assert name in ps.columns and ps.ranges[name] == pytest.approx((-5, 11))  # over the whole run
    reads = store.reads
    store.calculator = calc.Calculator((calc.BUILT_INS[0],), ENVELOPE, floor=-2)
    store.profiles(case, "production")
    assert column(store.get(case, ps.where[0.0], 0.0), TITLE) == pytest.approx([-2, 1, 11]) and store.reads == reads
    assert calc.envelope_temperature(ENVELOPE, np.array([1.0, 400.0])).tolist() == [0, 20]
    text = trend(tmp_path / "t") / "TENDP-10.dat"
    assert column(store.calculator.trend(dat.read_trend(text)), TITLE) == pytest.approx([1, -2])  # in English


def test_the_mixture_density_weighs_each_phase_by_its_volume_in_the_pipe():
    names = "Tempo (s);Holdup de liquido (-);Massa Especifica do Gas (kg/m3);Massa Especifica do Liquido (kg/m3);"
    ds = calc.Calculator(calc.BUILT_INS).trend(dat.parse(f"{names}\n0;0.25;100;900;\n1;0;80;900;\n", "TENDP-1.dat"))
    assert column(ds, "ƒ Massa específica da mistura (kg/m3)") == pytest.approx([300, 80])
    assert ds.column_index(lambda name: name.startswith(TITLE)) < 0  # no pressure, no subcooling


HEAD = ("Tempo (s);Temperatura (C);Temperatura Ambiente (C);Velocidade superficial do gas (m/s);"
        "Velocidade superficial do liquido (m/s);Velocidade do gas (m/s);Velocidade do liquido (m/s);"
        "Massa Especifica do Gas (kg/m3);Massa Especifica do Liquido (kg/m3);Termo Hidrostatico (Pa/m);Termo Friccao (Pa/m);"
        "Vazao volumetrica standard de oleo morto + agua (Sm3/d);"
        "Vazao volumetrica standard de gas livre + dissolvido (Sm3/d);")


def test_the_calculations_that_come_with_the_interface():
    rows = ("0;40;4;3;1;6;2;100;800;5000;-1000;500;75000;", "1;25;4;0;2;0;2;100;800;0;0;0;0;",
            "2;25;4;0;0;0;0;100;800;0;0;0;0;")
    text = "\n".join((HEAD, *rows)) + "\n"
    ds = calc.Calculator(calc.BUILT_INS).trend(dat.parse(text, "TENDP-1.dat"))

    def of(key: str) -> list:
        """Its values; None for a blank."""
        title = next(c.title for c in calc.BUILT_INS if c.key == key)
        assert "calc." not in title
        return [None if v != v else pytest.approx(v) for v in column(ds, title + " (")]

    assert of("mixtureVelocity") == [4, 2, 0]
    assert of("slipVelocity") == [4, None, 0]  # there is no gas in the second: its 0 is no velocity
    limit = 1.22 * 100 / (1100 / 4) ** 0.5  # 14E with the no-slip density, (3 x 100 + 1 x 800) / 4
    assert of("erosionalRatio") == [4 / limit, 2 / (122 / 800 ** 0.5), 0]
    assert of("pressureGradient")[0] == 4000 / 98066.5 * 1000
    assert of("frictionShare") == [100 / 6, None, None]
    assert of("ambientDifference") == [36, 21, 21] and of("waxMargin") == [10, -5, -5]
    assert of("gasLiquidRatio") == [150, None, None]
    ds = calc.Calculator(calc.BUILT_INS, wax=20, erosional_c=200).trend(dat.parse(text, "TENDP-1.dat"))
    assert of("waxMargin")[0] == 20 and of("erosionalRatio")[0] == 2 / limit
    for language in ("en", "pt-BR"):  # °F without the 32, in both
        i18n.set_language(language)
        assert all(us.is_difference("C", c.title) for c in calc.BUILT_INS if c.unit == "C")


def test_what_a_calculation_takes_from_the_options_is_there_and_is_said(window, library, tmp_path, qtbot):  # noqa: F811
    folder = tmp_path / "case"
    folder.mkdir()
    (folder / "TENDP-10.dat").write_text(
        f"{HEAD}\n0;40;4;3;1;6;2;100;800;5000;1000;500;75000;\n1;25;4;3;1;6;2;100;800;5;1;5;7;\n")
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("trends")
    view = ws.trends
    qtbot.waitUntil(lambda: bool(view.plot.named_curves()), timeout=5000)

    def drawn() -> list:
        return [float(v) for v in view.plot.named_curves()[0].getData()[1]]

    choose(view, "production", "ƒ Margem de temperatura")
    qtbot.waitUntil(lambda: drawn() == pytest.approx([10, -5]), timeout=5000)
    view.calculated.boxes["wax"].setValue(35)
    qtbot.waitUntil(lambda: drawn() == pytest.approx([5, -10]), timeout=5000)
    assert "35" in view.status.text() and services().prefs.get(pref.RESULTS_WAX_TEMPERATURE) == 35
    choose(view, "production", "ƒ Razão de velocidade erosional")
    qtbot.waitUntil(lambda: "C = 100" in view.status.text(), timeout=5000)
    before = drawn()
    view.calculated.boxes["erosion"].setValue(125)
    qtbot.waitUntil(lambda: "C = 125" in view.status.text(), timeout=5000)
    assert drawn() == pytest.approx([v * 0.8 for v in before])


def test_the_window_says_what_to_record_for_a_calculation_of_the_interface(window, qtbot):  # noqa: F811
    dialog = ui.CalculationsDialog((), ["Holdup de liquido (-) C", "Pressao (kgf/cm2) C", "Temperatura (C) C"], window)
    qtbot.addWidget(dialog)
    dialog.list.setCurrentRow(0)
    assert dialog.said.text() == tr("results.calc.builtIn")
    dialog.list.setCurrentRow(1)  # the mixture density
    assert dialog.said.text() == tr("results.calc.unrecorded", names="[Liquid density], [Gas density]")
    assert not dialog.remove_btn.isEnabled() and dialog.calculations() == []


def test_a_calculation_of_the_user_with_the_name_of_a_new_one_of_the_interface_stays(window, library, tmp_path):  # noqa: F811
    own = calc.Calculation("Massa específica da mistura", "kg/m3", "[Massa Especifica do Liquido]")
    calc.save(library, [own])
    ws = window.results.folders
    ui.refresh_calculator(ws)
    assert ws.store.calculator.calculations == (calc.BUILT_INS[0], *calc.BUILT_INS[2:], own)


def test_other_calculations_read_no_file_again(tmp_path):
    store, case = rs.ProfileStore(), rs.ResultSet().add_folder(profile(tmp_path / "case"))[0]
    written = store.profiles(case, "production").columns
    mixture = calc.Calculation("Mistura", "km/h", "([Velocidade superficial do gas] + [Liquid superficial velocity]) * 3.6")
    momentum = calc.Calculation("P x V", "", "[pressão] * [Gas superficial velocity]")
    store.calculator = calc.Calculator((mixture, momentum, calc.Calculation("Falta", "", "[Holdup de liquido]")))
    ps = store.profiles(case, "production")
    assert ps.columns == [*written, "ƒ Mistura (km/h) F", "ƒ P x V (-) C"]  # one variable is not in the file
    ds = store.get(case, ps.where[0.0], 0.0)
    assert column(ds, "ƒ Mistura") == pytest.approx([7.2, 10.8, 14.4])
    assert column(ds, "ƒ P x V") == pytest.approx([5 * 1.5, 30 * 2.5, 150 * 3])  # the boundaries brought to the centres
    store.calculator = calc.Calculator()
    assert store.profiles(case, "production").columns == written and store.reads == 1


@pytest.mark.parametrize("expression", [
    "", "2", "[a", "[]", "[a] + b", "[a], 1", "0,5 * [a]", "__import__('os')", "[a].real", "min([a])", "sqrt([a], 1)",
    "[a] if 1 else 2", "'x' * [a]", "_v0 + [a]", "(lambda: 1)()", "[a] and 1", "abs(x=[a])", "9" * 1000 + "*[a]",
    "(" * 900 + "[a]" + ")" * 900])
def test_an_expression_is_arithmetic_and_nothing_else(expression):
    with pytest.raises(calc.ExpressionError) as error:
        calc.read(expression)
    assert str(error.value) and "calc." not in str(error.value)


def test_functions_and_what_cannot_be_worked_out(tmp_path):
    ds = dat.parse(" Time (s) ; Pressure (bar) ; Temperature (C) ;\n0 ; 98.0665 ; 0 ;\n1 ; 196.133 ; -4 ;\n", "TENDP-1.dat")

    def of(expression: str) -> list[float]:
        return column(calc.Calculator((calc.Calculation("x", "", expression),)).trend(ds), "ƒ x")

    assert of("[Pressure]") == pytest.approx([100, 200])  # in kgf/cm², whatever the file has
    assert of("where([Pressure] > 150, 1, 0) + max(1, 2, [Temperature])^2") == pytest.approx([4, 5])
    assert of("-ln(exp([Time])) + pi*0 + log10(100)") == pytest.approx([2, 1])
    for undefined in ("1 / [Temperature]", "sqrt([Temperature] - 1)", "ln([Temperature])"):
        assert of(undefined)[0] != of(undefined)[0]


def test_the_user_s_calculations_are_a_file_of_the_library(tmp_path):
    own = calc.Calculation("Dobro da velocidade", "m/s", "[Velocidade superficial de gas] * 2")
    assert calc.load(tmp_path) == ()
    calc.save(tmp_path / "nova", [own])
    assert calc.load(tmp_path / "nova") == (own,) and not calc.problem(own)
    assert calc.problem(own, [own]) == tr("calc.error.sameName", name=own.name)
    for bad in (calc.Calculation("", "", "[a]"), calc.Calculation("a (b)", "", "[a]"), calc.Calculation("a", "(m", "[a]"),
                calc.Calculation("a", "m", "[a] +"), calc.Calculation("subresfriamento DE HIDRATO", "", "[a]")):
        assert calc.problem(bad)
    for text in ("{", "[]", json.dumps({"format": 1, "calculations": [{"name": 1}]})):
        (tmp_path / calc.FILE).write_text(text)
        with pytest.raises(ValueError):
            calc.load(tmp_path)


# ---------------------------------------------------------------- in Resultados


@pytest.fixture
def library(tmp_path, window):  # noqa: F811
    folder = tmp_path / "biblioteca"
    services().prefs.set(pref.LIBRARY_FOLDER, str(folder))
    lib.save_profile(folder, lib.Profile("hydrate", "Gás", [t for t, _p in ENVELOPE], [p for _t, p in ENVELOPE]))
    return folder


def choose(view, line: str, start: str) -> None:
    lw = view.boxes[line].variables
    lw.clearSelection()
    next(lw.item(i) for i in range(lw.count()) if lw.item(i).text().startswith(start)).setSelected(True)


def test_profiles_and_trends_draw_the_subcooling_with_the_curve_chosen(window, library, tmp_path, qtbot):  # noqa: F811
    window.show_results([trend(profile(tmp_path / "case"))])
    ws = window.results.folders
    ws.show_view("profiles")
    view = ws.profiles
    qtbot.waitUntil(lambda: bool(view.plot.named_curves()), timeout=5000)
    choose(view, "production", TITLE)
    qtbot.waitUntil(lambda: tr("results.calc.noHydrate") in view.status.text(), timeout=5000)
    view.calculated.hydrate.setCurrentIndex(1)
    outside = tr("results.calc.outside", low="10", high="250")
    qtbot.waitUntil(lambda: outside in view.status.text(), timeout=5000)
    assert view.selected_variables("production") == [f"{TITLE} (C) C"]  # still chosen
    assert list(view.plot.named_curves()[0].getData()[1]) == pytest.approx([-4, 1, 11])
    assert list(view.plot._views) == ["C|Δ"]  # a difference of temperatures: no 32 when shown in °F
    view.calculated.boxes["floor"].setValue(-3)
    qtbot.waitUntil(lambda: list(view.plot.named_curves()[0].getData()[1]) == pytest.approx([-3, 1, 11]), timeout=5000)
    assert services().prefs.get(pref.RESULTS_SUBCOOLING_FLOOR) == -3
    ws.show_view("trends")
    trends = ws.trends
    qtbot.waitUntil(lambda: bool(trends.plot.named_curves()), timeout=5000)
    choose(trends, "production", TITLE)
    qtbot.waitUntil(lambda: bool(trends.plot.named_curves())
                    and list(trends.plot.named_curves()[0].getData()[1]) == pytest.approx([1, -2]), timeout=5000)
    assert trends.calculated.boxes["floor"].value() == -3 and outside not in trends.status.text()
    us.set_current(us.UnitSystem(overrides={"temperature": "F"}))
    trends.calculated.apply_units()
    assert trends.calculated.boxes["floor"].value() == pytest.approx(-5.4)  # a difference: no 32
    us.set_current(us.UnitSystem())
    ws.show_view("pt")  # the same curve there
    assert ws.pt.hydrate.currentText() == "Gás"


def test_a_calculation_written_in_its_window_is_a_variable_of_the_charts(
        window, library, tmp_path, qtbot, monkeypatch):  # noqa: F811
    window.show_results([profile(tmp_path / "case")])
    ws = window.results.folders
    ws.show_view("profiles")
    view = ws.profiles
    qtbot.waitUntil(lambda: bool(view.plot.named_curves()), timeout=5000)

    def write(dialog: ui.CalculationsDialog) -> int:
        qtbot.addWidget(dialog)
        assert dialog.name.isReadOnly() and not dialog.remove_btn.isEnabled()  # the one of the interface
        dialog.add()
        dialog.accept()
        assert dialog.result() != QDialog.DialogCode.Accepted and dialog.said.kind() == "error"  # nothing written yet
        dialog.name.setText("Dobro")
        dialog.unit.setText("m/s")
        dialog.expression.setPlainText("2 * ")
        dialog.expression.moveCursor(dialog.expression.textCursor().MoveOperation.End)
        texts = [dialog.variables.item(i).text() for i in range(dialog.variables.count())]
        assert not any(t.startswith("ƒ") for t in texts)
        dialog.insert(dialog.variables.item(next(i for i, t in enumerate(texts) if "gas" in t)))
        assert dialog.expression.toPlainText() == "2 * [Velocidade superficial de gas]" and dialog.said.kind() == "success"
        dialog.copy()
        assert dialog.name.text() == "Dobro 2"
        dialog.expression.setPlainText("[Holdup de liquido]")
        assert dialog.said.kind() == "warning"  # these results do not have it
        dialog.remove()
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(ui.CalculationsDialog, "exec", write)
    view.calculated.button.click()
    assert [c.name for c in calc.load(library)] == ["Dobro"]
    names = view.boxes["production"].variables
    qtbot.waitUntil(lambda: any(names.item(i).text() == "ƒ Dobro (m/s) F" for i in range(names.count())), timeout=5000)
    choose(view, "production", "ƒ Dobro")
    qtbot.waitUntil(lambda: list(view.plot.named_curves()[0].getData()[1]) == [2, 4, 6], timeout=5000)
    (library / calc.FILE).write_text("{")  # broken by hand: said, never written over
    said = []
    services().problem.connect(lambda _about, text: said.append(text))
    monkeypatch.setattr(ui.CalculationsDialog, "exec", lambda _d: pytest.fail("opened"))
    view.calculated.button.click()
    assert said and (library / calc.FILE).read_text() == "{"
