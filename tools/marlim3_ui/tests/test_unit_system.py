"""The units the interface shows (``core.unit_system``) over the engine's fixed units (``core.units``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marlim3_ui.core import unit_system as us
from marlim3_ui.core import units
from marlim3_ui.core.presentation import CellError, parse_cell, parse_number

REPO = Path(__file__).resolve().parents[3]
# engine units with no common alternative: shown as they are
FIXED = {"(gal/min)/(psi)", "g/(kg água)", "ppm", "kgf/(cm2.s)", "kg/(s.m)",
         "(kgf/cm2)^2/(sm3/d)", "(kgf/cm2)^2/(sm3/d)^2"}  # gas-well inflow coefficients: shown as they are


def _schema_units() -> set[str]:
    found: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("unit"), str):
                found.add(node["unit"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for path in (REPO / "docs" / "schemas").glob("*.json"):
        walk(json.loads(path.read_text(encoding="utf-8")))
    return found


def test_every_unit_of_the_engine_schemas_is_known():
    unknown = sorted(u for u in _schema_units() if us.quantity_of(u) is None and u not in FIXED)
    assert not unknown, f"add these to core/units.py (or to FIXED here): {unknown}"


def test_presets_name_units_of_their_quantity():
    for name, preset in us.PRESETS.items():
        for quantity, unit in preset.items():
            assert units.family(unit) == us.QUANTITIES[quantity], (name, quantity, unit)
    assert set(us.PRESETS[us.SI]) == set(us.PRESETS[us.FIELD]) == set(us.QUANTITIES)


def test_the_engine_preset_shows_every_value_as_it_is():
    system = us.UnitSystem(us.ENGINE)
    assert not system.converts
    assert system.to_display(123.456, "kgf/cm2") == 123.456 and system.shown("degC") == "°C"
    assert system.from_display(5, "kgf/cm2") == 5


def test_si_and_field_convert_and_come_back_exactly():
    si, field = us.UnitSystem(us.SI), us.UnitSystem(us.FIELD)
    assert si.to_display(100, "kgf/cm2") == pytest.approx(98.0665) and si.shown("kgf/cm2") == "bar"
    assert si.from_display(98.0665, "kgf/cm2") == 100  # tidied: no 99.99999999999
    assert field.to_display(100, "degC") == 212 and field.shown("degC") == "°F"
    assert field.from_display(212, "degC") == 100
    assert field.to_display(1, "m") == pytest.approx(3.28083989501)
    assert si.to_display(0.5, "rad") == pytest.approx(28.6478897565) and si.shown("rad") == "°"
    assert si.display_unit("m") is None and si.shown("m") == "m"  # already in the unit chosen
    assert si.to_display(5, "ppm") == 5 and si.shown("ppm") == "ppm"  # no alternative
    # coefficients per degree are differences: a factor, never the 32 °F offset
    assert field.to_display(1, "W/(m.K)") == pytest.approx(0.577789316867)
    assert field.to_display(1.8, "1/K") == pytest.approx(1)


def test_standard_flow_rates_follow_what_they_measure():
    field = us.UnitSystem(us.FIELD)
    assert us.quantity_of("sm3/d", "vazaoGas") == "stdgas" and us.quantity_of("sm3/d", "vazaoLiquido") == "stdliquid"
    assert field.shown("sm3/d", "vazaoGas") == "Mscf/d" and field.shown("sm3/d", "vazLiq") == "STB/d"
    assert field.to_display(1000, "sm3/d", "Vazao de gas") == pytest.approx(35.3146667)


def test_overrides_win_over_the_preset():
    system = us.UnitSystem(us.SI, {"pressure": "psi", "fraction": "%"})
    assert system.shown("kgf/cm2") == "psi" and system.shown("degC") == "°C"
    assert system.to_display(0.25, "m^3/m^3") == 25 and system.from_display(25, "m^3/m^3") == 0.25
    assert us.UnitSystem(us.ENGINE, {"pressure": "bar"}).converts


def test_typed_units_are_read_and_checked():
    assert us.parse("10 bar") == ("10", "bar") and us.parse("-3.5°F") == ("-3.5", "°F")
    assert us.parse("1,5 psi") == ("1,5 psi", None)  # a decimal comma is no number
    assert us.parse("1.5e3") == ("1.5e3", None) and us.parse("abc") == ("abc", None)
    si = us.UnitSystem(us.SI)
    assert si.from_display(10, "kgf/cm2", typed="bar") == pytest.approx(10.1971621298)
    assert si.from_display(32, "degC", typed="°F") == 0
    with pytest.raises(us.UnitError):
        si.from_display(1, "kgf/cm2", typed="m")  # another quantity
    with pytest.raises(us.UnitError):
        si.from_display(1, "kgf/cm2", typed="furlong")
    with pytest.raises(us.UnitError):
        si.from_display(1, "ppm", typed="bar")


def test_units_read_on_screen_with_their_symbols():
    assert units.label("degC") == "°C" and units.label("degree") == "°" and units.label("bar") == "bar"
    assert units.label("weird") == "weird" and units.label(None) == ""
    assert units.canonical("(sm3/d)/(kgf/cm2)") == "(Sm3/d)/(kgf/cm2)" and units.canonical("dias") == "d"


def test_a_dataset_is_shown_in_the_units_chosen_with_its_names_saying_so():
    from marlim3_ui.core import dat

    columns = [dat.make_column(n) for n in ("Tempo (s)", "Pressao (kgf/cm2) C", "Temperatura (C) C")]
    ds = dat.Dataset("f.dat", "f", "trend", "", columns=columns,
                     rows=[[0.0, 1.0, 100.0]], metrics=[dat.Metric("Volume", 1.0, "(m3)")])
    assert us.shown_dataset(ds, us.UnitSystem()) is ds
    shown = us.shown_dataset(ds, us.UnitSystem(us.FIELD))
    assert [c.name for c in shown.columns] == ["Tempo (s)", "Pressao (psi) C", "Temperatura (°F) C"]
    assert shown.rows[0][0] == 0 and shown.rows[0][1] == pytest.approx(14.2233, rel=1e-5)
    assert shown.rows[0][2] == pytest.approx(212)
    assert shown.metrics[0].unit == "(bbl)" and shown.metrics[0].value == pytest.approx(6.28981, rel=1e-5)
    assert "Pressao (psi) C" in dat.csv_rows(shown)[0]
    assert ds.columns[1].name == "Pressao (kgf/cm2) C"  # the engine's dataset as it was


def test_lists_use_a_comma_and_numbers_a_point_in_every_preset():
    """A comma separates values, never a decimal: the same text means the same in every preset (C1, C2)."""
    field = us.UnitSystem(us.FIELD)
    shown = us.display_text([20, 25], "degC", system=field)
    assert shown == "68, 77"
    assert json.loads("[" + us.engine_text("68,80", "degC", system=field, previous=[20, 25]) + "]") == [
        20, pytest.approx(26.6666666667)]
    for system in (us.UnitSystem(), us.UnitSystem(us.SI), field):
        text = us.engine_text("30,5", "s", system=system)
        assert json.loads("[" + text + "]") == [30, 5]
    with pytest.raises(CellError):
        parse_number("1,500")
    with pytest.raises(CellError):
        parse_cell("1,500", 1.0)
    assert us.engine_number("1,5", "kgf/cm2", system=field) is None


def test_values_the_user_did_not_change_keep_their_stored_text():
    """M8: editing the last element of a list converts that one only."""
    field = us.UnitSystem(us.FIELD)
    stored = [530, 600, 700]
    shown = us.display_text(stored, "kg/m3", system=field)
    parts = shown.split(", ")
    parts[-1] = "40"
    out = json.loads("[" + us.engine_text(", ".join(parts), "kg/m3", system=field, previous=stored) + "]")
    assert out[:2] == [530, 600] and out[2] == pytest.approx(640.73853, rel=1e-6)
    assert us.engine_text(us.display_text(7.25, "kgf/cm2", system=field), "kgf/cm2", system=field,
                          previous=7.25) == "7.25"


def test_temperature_differences_convert_without_the_offset():
    """C4: 2 °C of a step is 3.6 °F; a subcooling of 5 °C is 9 °F (and 5 K)."""
    field = us.UnitSystem(us.FIELD)
    assert us.is_difference("degC", "miniTabDinDt") and us.is_difference("C", "Subresfriamento")
    assert not us.is_difference("degC", "temperatura") and not us.is_difference("s", "dt")
    assert field.to_display(2, "degC", "miniTabDinDt") == pytest.approx(3.6)
    assert field.from_display(3.6, "degC", "miniTabDinDt") == pytest.approx(2)
    assert field.to_display(5, "C", "Subresfriamento") == 9
    assert us.UnitSystem(us.ENGINE, {"temperature": "K"}).to_display(5, "C", "Subresfriamento") == 5
    assert field.to_display(100, "degC", "temperatura") == 212
    assert us.engine_number("9", "degC", "temperatura", system=field, difference=True) == 5


def test_small_values_are_not_lost_to_the_noise_cut():
    """L7: the cut is relative: 5e-10 1/psi is not 0 1/Pa; 32 °F is still exactly 0 °C."""
    pa = us.UnitSystem(us.ENGINE, {"compressibility": "1/psi"})
    assert pa.from_display(5e-10, "1/Pa") == pytest.approx(5e-10 / 6894.757293)
    assert us.UnitSystem(us.FIELD).from_display(32, "degC") == 0


def _raw_schemas() -> dict[str, dict]:
    from marlim3_ui import resources

    paths = {lang: resources.schema_path(lang) for lang in ("pt", "en")}
    if None in paths.values():
        pytest.skip("the engine schemas are not here")
    return {lang: json.loads(path.read_text(encoding="utf-8")) for lang, path in paths.items() if path is not None}


def test_the_units_put_over_the_engines_schemas_are_still_wrong_or_missing_there():
    """C5: the engine reads the calibration in kgf/cm2 (gauge) and °C (SisProd.cpp); the schemas say psi and degF,
    and give no unit to the others. When this fails a schema was corrected: remove its entry of ``UNIT_FIXES``."""
    from marlim3_ui.core import schema

    raw = _raw_schemas()
    said = {}
    for where, unit in schema.UNIT_FIXES.items():
        nodes = [n for n in (schema.fix_node(raw[lang], where) for lang in raw) if n is not None]
        assert len(nodes) == 1, where  # a key of one of the two languages, still in its schema
        assert nodes[0].get("unit") != unit and units.canonical(unit), where
        if nodes[0].get("unit"):
            said[where] = nodes[0]["unit"]
    assert said == {"/fonteGasLift/*/pressaoCalibracao": "psi", "/fonteGasLift/*/temperaturaCalibracao": "degF",
                    "/gasLiftSource/*/calibrationPressure": "psi", "/gasLiftSource/*/calibrationTemperature": "degF"}


def test_every_place_of_the_interface_reads_the_corrected_units():
    from marlim3_ui.core import schema
    from marlim3_ui.ui.edit.full_help import schema_rows

    _raw_schemas()
    pt, en = schema.for_language("pt"), schema.for_language("en")
    calibration = pt.help("/fonteGasLift/0/pressaoCalibracao"), en.help("/gasLiftSource/0/calibrationPressure")
    assert [h.unit for h in calibration] == ["kgf/cm2", "kgf/cm2"]
    assert pt.help("/secaoTransversal/2/diametroInterno").unit == en.help("/crossSection/2/innerDiameter").unit == "m"
    assert pt.help("/tendS/1/dt").unit == "s"
    # a list has the unit of its items; a list of objects has none
    assert pt.help("/fonteLiquido/0/vazaoLiquido").unit == pt.help("/fonteLiquido/0/vazaoLiquido/3").unit == "sm3/d"
    assert pt.help("/tempo/tempoSegrega/3").unit == "s" and pt.help("/fonteLiquido").unit is None
    table = {r.path: r.unit for r in schema_rows(pt.schema)}  # the help's table of every key
    assert table["fonteGasLift[].pressaoCalibracao"] == "kgf/cm2" and table["fonteLiquido[].vazaoLiquido"] == "sm3/d"


def test_diameters_and_efficiencies_are_not_lengths_and_volume_fractions():
    field = us.UnitSystem(us.FIELD)
    assert us.quantity_of("m", "diametroInterno") == us.quantity_of("m", "roughness") == "diameter"
    assert us.quantity_of("m", "comprimentoMedido") == us.quantity_of("m") == "length"
    assert field.to_display(0.1524, "m", "diametroInterno") == 6 and field.shown("m", "Espessura") == "in"
    assert field.shown("m", "comprimentoMedido") == "ft"
    assert us.UnitSystem(us.ENGINE, {"length": "km"}).display_unit("m", "rugosidade") is None
    for name in ("eficiencia", "EficienciaMotor", "eficLiq", "motorEfficiency"):  # 80 % is not 0.8 m³/m³
        assert field.shown("%", name) == "%" and field.to_display(80, "%", name) == 80
    assert field.to_display(80, "%", "coeficiente") == field.to_display(80, "%", "bsw") == 0.8


def test_heat_transfer_coefficients_convert_without_an_offset():
    field = us.UnitSystem(us.FIELD)
    assert field.to_display(5.678263341, "W/(m2.K)") == 1 and field.shown("W/(m2.K)") == "Btu/(h.ft².°F)"
    assert units.label("W/(m2.K)") == "W/(m².K)" and units.canonical("W/(m-K)") == "W/(m.K)"


def test_a_value_typed_in_the_unit_shown_reads_back_as_typed():
    """Twelve digits are not always enough: 9.1 STB/d would read 9.09999999997."""
    field = us.UnitSystem(us.FIELD)
    for typed in (9.1, 0.1, 33.3, 1234.5, 0.07):
        for unit, hint in (("sm3/d", "vazaoLiquido"), ("sm3/d", "vazaoGas"), ("kgf/cm2", ""), ("degC", ""), ("m", "")):
            assert field.to_display(field.from_display(typed, unit, hint), unit, hint) == typed, (typed, unit)
    assert field.from_display(212, "degC") == 100  # no digits added to a value that needs none


def test_a_length_in_a_sentence_has_its_unit():
    assert us.measure(7000.0004, "m") == "7000 m"
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        assert us.measure(7000, "m") == "22965.879 ft" and us.titled("x", None) == "x"
    finally:
        us.set_current(us.UnitSystem())
