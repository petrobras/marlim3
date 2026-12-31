"""New models from a template and equipment added with a form."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marlim3_ui.core import equipment, geometry, schema, templates
from marlim3_ui.core import equipment_forms as ef
from marlim3_ui.core import unit_system as us
from marlim3_ui.core.i18n import tr

SCHEMA = schema.for_language("pt")


def line_of(model: dict) -> geometry.Line:
    return geometry.build_line(model, geometry.PRODUCTION)


def first_rows(kind: ef.Kind, values: dict) -> list[list[float]]:
    return [[0, *(c.default for c in kind.columns(values))]] if kind.schedule else []


def added(model: dict, kind: ef.Kind, at: float | None = None, **changed) -> dict:
    line = line_of(model)
    values = {**ef.defaults(kind, model, line, at), **changed}
    rows = first_rows(kind, values)
    assert ef.wrong(kind, values, rows, kind.curve_rows, line) is None
    out = json.loads(json.dumps(model))
    parent, key, value, _pointer = ef.insertion(kind, out, ef.build(kind, out, values, rows, kind.curve_rows))
    if key is None:
        out[parent.strip("/")].append(value)
    else:
        out[key] = value
    return out


# ---------------------------------------------------------------- the files of a new model


def test_a_new_model_is_never_written_over(tmp_path):
    path = templates.create(templates.WELL, {}, tmp_path, "a")
    assert path == tmp_path / "a.mr3" and SCHEMA.validate(json.loads(path.read_text(encoding="utf-8"))) == []
    text = path.read_text(encoding="utf-8")
    with pytest.raises(templates.NameTaken):
        templates.create(templates.LINE, {}, tmp_path, "a")
    assert path.read_text(encoding="utf-8") == text
    assert templates.free_name(tmp_path, "a") == "a-2" and templates.free_name(tmp_path, "b") == "b"


def test_a_new_network_has_a_folder_of_its_own(tmp_path):
    path = templates.create(templates.NETWORK, {"wells": 3}, tmp_path, "campo")
    assert path == tmp_path / "campo" / "campo.mr3"
    files = json.loads(path.read_text(encoding="utf-8"))["Arquivos"]
    assert len(files) == 4 and all((path.parent / f).is_file() for f in files)
    with pytest.raises(templates.NameTaken):
        templates.create(templates.NETWORK, {}, tmp_path, "campo")
    same = templates.create(templates.NETWORK, {}, tmp_path, Path(files[-1]).stem)  # named as its line
    names = json.loads(same.read_text(encoding="utf-8"))["Arquivos"]
    assert same.name not in names and len({*names, same.name}) == 4


@pytest.mark.parametrize("name, good", [("poço 1", True), ("a.b", True), ("", False), ("..", False), ("a/b", False),
                                        ("a:b", False), ("a\nb", False)])
def test_names_of_files(name, good):
    assert templates.good_name(name) is good


# ---------------------------------------------------------------- equipment


@pytest.mark.parametrize("key", [k.key for k in ef.KINDS])
def test_every_form_writes_what_the_schema_takes(key):
    kind = ef.BY_KEY[key]
    model = templates.line({}) if key in ("fonteLiquido", "fonteGas", "fonteMassa") else templates.well({})
    if not kind.several:
        model.pop(key, None)
    if kind.service:
        model["configuracaoInicial"]["linhaGas"] = True
    assert ef.why_not(model, kind, line_of(model)) == ""
    choices = [f for f in kind.fields if f.choices]
    for choice in choices[0].choices if choices else (None,):
        out = added(model, kind, 500.0, **({choices[0].key: choice} if choices else {}))
        assert SCHEMA.validate(out) == [], key
        value = out[key][-1] if kind.several else out[key]
        assert value["ativo"] is True
        lengths = {len(v) for k, v in value.items() if isinstance(v, list) and k not in {c.key for c in kind.curve}}
        assert lengths <= {1}
    assert tr(kind.text) != kind.text and equipment.ICONS[key]


def test_equipment_shows_where_it_was_put():
    out = added(templates.well({}), ef.BY_KEY["valvula"], 700.0)
    placed = equipment.place(out, line_of(out), None)
    assert [round(a.s) for a in placed if a.key == "valvula"] == [650]  # the centre of the cell of 100 m


def test_ids_do_not_repeat_and_the_first_inflow_goes_to_the_inlet():
    model = templates.well({})
    more = added(model, ef.BY_KEY["ipr"], 500.0)
    assert [i["id"] for i in more["ipr"]] == [0, 1] and more["ipr"][1]["comprimentoMedido"] == 500
    model.pop("ipr")
    assert added(model, ef.BY_KEY["ipr"], 500.0)["ipr"][0]["comprimentoMedido"] == 0


def test_what_a_model_does_not_take():
    model = templates.well({})
    line = line_of(model)
    assert ef.why_not(model, ef.BY_KEY["separador"], line) == "equip.not.there"
    assert ef.why_not(model, ef.BY_KEY["fonteGasLift"], line) == "equip.not.service"
    assert ef.why_not({}, ef.BY_KEY["valvula"], line_of({})) == "equip.not.line"


@pytest.mark.parametrize("key, values, rows, text", [
    ("valvula", {"comprimentoMedido": 9999}, [[0, 1]], "equip.wrong.position"),
    ("valvula", {"cd": 2}, [[0, 1]], "equip.wrong.value"),
    ("valvula", {}, [[0, 1.5]], "equip.wrong.value"),
    ("valvula", {}, [], "equip.wrong.noRow"),
    ("valvula", {}, [[10, 1]], "equip.wrong.firstTime"),
    ("valvula", {}, [[0, 1], [60, 0], [60, 1]], "equip.wrong.times"),
    ("bcs", {"nestag": 10.5}, [[0, 60]], "equip.wrong.whole"),
    ("pig", {"lancador": 500, "recebedor": 400}, [], "equip.wrong.receiver"),
])
def test_values_that_cannot_be(key, values, rows, text):
    kind, model = ef.BY_KEY[key], templates.well({})
    line = line_of(model)
    found = ef.wrong(kind, {**ef.defaults(kind, model, line), **values}, rows, kind.curve_rows, line)
    assert found is not None and found.text == text


def test_a_pump_curve_grows():
    kind, model = ef.BY_KEY["bcs"], templates.well({})
    line = line_of(model)
    values = ef.defaults(kind, model, line)
    assert ef.wrong(kind, values, [[0, 60]], kind.curve_rows[:1], line).text == "equip.wrong.curve"
    assert ef.wrong(kind, values, [[0, 60]], kind.curve_rows[::-1], line).text == "equip.wrong.curveOrder"


# ---------------------------------------------------------------- the windows


@pytest.fixture
def window(qtbot, tmp_path):
    from PySide6.QtCore import QSettings

    from marlim3_ui.ui.main_window import MainWindow

    w = MainWindow(QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))
    w.resize(1400, 900)
    w.show()
    yield w
    for t in w.documents.all_tabs():
        t.docs.doc = None
    w.close()
    w.deleteLater()
    us.set_current(us.UnitSystem())


def test_creating_a_model(window, tmp_path, monkeypatch):
    from marlim3_ui.ui import new_model

    def fill(dialog):
        dialog.folder.setText(str(tmp_path / "nowhere"))
        dialog.accept()
        assert dialog.created is None and dialog.said.kind() == "error"
        dialog.folder.setText(str(tmp_path))
        field = dialog.fields["jumperDiameter"]
        field.line.setText("8 in")
        field.line.textEdited.emit("8 in")
        assert field.value() == pytest.approx(0.2032)
        dialog.fields["staticPressure"].line.textEdited.emit("abc")
        dialog.accept()
        assert dialog.created is None and tr("new.field.staticPressure") in dialog.said.text()
        dialog.fields["staticPressure"].set_value(300)
        dialog.choose(templates.LINE)  # and back: what was typed stays
        dialog.choose(templates.WELL)
        dialog.name.setText("p1")
        dialog.accept()
        return dialog.created is not None

    monkeypatch.setattr(new_model.NewModelDialog, "exec", fill)
    window.commands.action("file.new").trigger()
    tab = window.current_tab()
    assert tab.path == tmp_path / "p1.mr3" and not tab.is_dirty_now()
    model = tab.docs.model
    assert model["secaoTransversal"][1]["diametroInterno"] == pytest.approx(0.2032)
    assert model["ipr"][0]["pressaoEstatica"] == [300]


def test_adding_equipment(window, tmp_path, monkeypatch):
    from marlim3_ui.ui.edit import equipment_dialog as ed

    tab = window.open_path(templates.create(templates.WELL, {}, tmp_path, "w"))
    tab.docs.select("/dutosProducao/0")
    seen = []

    def fill(dialog):
        dialog.choose("valvula")
        form = dialog.form
        assert form.fields["comprimentoMedido"].value() == 1000  # the middle of the duct selected
        assert tab.docs.model["dutosProducao"][0]["rotulo"] in form.places["comprimentoMedido"].text()
        form.schedule.table.add_row()
        form.schedule.table.item(1, 1).setText("7")
        dialog.accept()
        seen.append(dialog.said.text())
        form.schedule.table.item(1, 1).setText("0,5")
        dialog.accept()
        return True

    monkeypatch.setattr(ed.EquipmentDialog, "exec", fill)
    assert window.commands.action("model.addEquipment").isEnabled()
    window.commands.action("model.addEquipment").trigger()
    assert seen[0]
    assert tab.docs.model["valvula"] == [{"id": 0, "ativo": True, "comprimentoMedido": 1000, "cd": 0.84,
                                          "curvaCV": 0, "tempo": [0, 3600], "abertura": [1, 0.5]}]
    assert tab.docs.selection == "/valvula/0"
    tab.docs.undo()
    assert "valvula" not in tab.docs.model


def test_the_columns_follow_the_choice_and_a_curve_is_pasted(window, tmp_path):
    from marlim3_ui.ui.edit.equipment_dialog import EquipmentDialog

    tab = window.open_path(templates.create(templates.WELL, {}, tmp_path, "w"))
    dialog = EquipmentDialog(tab.docs, window)
    dialog.choose("ipr")
    table = dialog.form.schedule.table
    table.item(0, 1).setText("333")
    combo = dialog.form.fields["tipoIPR"]
    combo.setCurrentIndex(combo.findData(ef.VOGEL))
    assert [c.hint for c in table.columns_] == ["tempo", "pressaoEstatica", "temperaturas", "qMax"]
    assert table.rows() == [[0, 333, 80, 3000]]
    dialog.choose("bcs")
    curve = dialog.form.curve.table
    curve.setCurrentCell(0, 0)
    curve.paste("0\t60,5\t1\t0\n10000\t50\t1,2\t45\n20000\t40\t1,4\t60\n30000\t30\t1,5\t60\n"
                "40000\t20\t1,5\t50\n50000\t10\t1,4\t30\n60000\t5\t1,3\t10\n")
    assert curve.rowCount() == 7 and curve.rows()[0] == [0, 60.5, 1, 0]
    assert dialog.form.problem() == ""
    curve.clearSelection()
    for row in (0, 2, 4):
        curve.item(row, 2).setSelected(True)
    curve.paste("1,3\n")  # one value: every cell selected
    assert [r[2] for r in curve.rows()] == [1.3, 1.2, 1.3, 1.5, 1.3, 1.4, 1.3]
    dialog.close()
    dialog.deleteLater()


def test_the_forms_follow_the_units(window, tmp_path):
    from marlim3_ui.ui import live
    from marlim3_ui.ui.new_model import NewModelDialog

    dialog = NewModelDialog(tmp_path, window)
    field = dialog.fields["jumperDiameter"]
    us.set_current(us.UnitSystem(us.FIELD))
    live.broadcast_units()
    assert field.shown_unit.text() == "in" and field.line.text() == "6" and field.value() == 0.1524
    dialog.close()
    dialog.deleteLater()


def test_an_english_model_takes_equipment_with_its_own_keys(window, tmp_path):
    from marlim3_ui.core import translation
    from marlim3_ui.ui.edit.equipment_dialog import EquipmentDialog

    path = tmp_path / "en.mr3"
    path.write_text(json.dumps(translation.to_en(templates.well({}))), encoding="utf-8")
    tab = window.open_path(path)
    dialog = EquipmentDialog(tab.docs, window)
    dialog.choose("bcs")
    dialog.accept()
    assert dialog.result() == 1 and "bcs" not in tab.docs.value
    assert tab.docs.model["bcs"][0]["nestag"] == 60 and tab.docs.model_pointer(tab.docs.selection) == "/bcs/0"
    dialog.deleteLater()


def test_a_network_takes_no_equipment(window, tmp_path):
    tab = window.open_path(templates.create(templates.NETWORK, {}, tmp_path, "net"))
    assert not window.commands.action("model.addEquipment").isEnabled() and tab.kind.is_network
