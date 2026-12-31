"""Two models side by side (``core/model_diff.py``, ``core/case_diff.py``, ``ui/compare_models.py``)."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from marlim3_ui.core import case_diff as cd  # noqa: E402
from marlim3_ui.core import model_diff as md  # noqa: E402
from marlim3_ui.core import schema as schema_mod  # noqa: E402
from marlim3_ui.core import templates, translation  # noqa: E402

SCHEMA = schema_mod.for_language("pt")


def ducts(*lengths: int, first: int = 0) -> list[dict]:
    return [{"id": i + first, "rotulo": "Pipe", "idCorte": 1, "discretizacao": [{"nCelulas": 1, "comprimento": n}]}
            for i, n in enumerate(lengths)]


def told(a, b, schema=None) -> list[tuple]:
    return [(c.kind, c.section, c.where, c.key, c.a, c.b) for c in md.compare(a, b, schema)]


# ---------------------------------------------------------------- the models


def test_the_same_model_has_no_changes():
    model = templates.well({})
    again = json.loads(json.dumps(model))
    again["dutosProducao"][0] = dict(reversed(again["dutosProducao"][0].items()))  # the order of the keys
    assert md.compare(model, again, SCHEMA) == []
    assert md.compare(model, translation.to_pt(translation.to_en(model)), SCHEMA) == []
    assert told({"a": 1}, {"a": 1.0}) == [] and told({"a": 0.1 + 0.2}, {"a": 0.3}) == []
    assert told({"a": 1}, {"a": True}) == [("changed", "a", (), "", 1, True)]


def test_a_value_that_changed_says_where():
    model = templates.well({})
    other = copy.deepcopy(model)
    other["dutosProducao"][0]["angulo"] = 1.2
    other["separador"]["pressao"] = [10, 20]
    found = md.compare(model, other, SCHEMA)
    assert [(c.section, c.key) for c in found] == [("dutosProducao", "angulo"), ("separador", "pressao")]
    assert found[0].pointer_b == "/dutosProducao/0/angulo" and found[0].where == (model["dutosProducao"][0]["rotulo"],)
    assert found[1].b == [10, 20]


def test_a_duct_in_the_middle_is_one_item_more():
    a, b = ducts(10, 20, 30, 40), ducts(10, 25, 20, 30, 40)
    kinds = [(c.kind, c.key) for c in md.compare({"dutosProducao": a}, {"dutosProducao": b})]
    assert kinds.count(("added", "")) == 1 and all(k == ("changed", "id") for k in kinds if k[0] != "added")
    back = [(c.kind, c.key) for c in md.compare({"dutosProducao": b}, {"dutosProducao": a})]
    assert back.count(("removed", "")) == 1


def test_items_are_paired_by_their_identifier_when_that_tells_less():
    a = [{"id": 1, "k": 1, "rho": 5}, {"id": 2, "k": 2, "rho": 6}, {"id": 3, "k": 3, "rho": 7}]
    b = [a[0], {"id": 3, "k": 3.5, "rho": 7}]
    assert told({"material": a}, {"material": b}) == [
        ("changed", "material", ("3",), "k", 3, 3.5), ("removed", "material", ("2",), "", a[1], None)]
    moved = told({"material": a}, {"material": [a[1], a[0], a[2]]})
    assert [t[0] for t in moved] == ["order"] and moved[0][5] == ["2", "1", "3"]


def test_the_default_of_the_schema_is_no_change():
    key = "transiente"
    help_ = SCHEMA.help(f"/configuracaoInicial/{key}")
    assert help_.has_default
    assert md.compare({"configuracaoInicial": {}}, {"configuracaoInicial": {key: help_.default}}, SCHEMA) == []
    found = md.compare({"configuracaoInicial": {}}, {"configuracaoInicial": {key: not help_.default}}, SCHEMA)
    assert [(c.kind, c.a, c.b, c.default) for c in found] == [("changed", help_.default, not help_.default, "a")]


def test_a_list_in_one_model_tells_each_item():
    found = [t[:3] for t in told({}, {"valvula": [{"id": 0}, {"id": 1}]})]
    assert found == [("added", "valvula", ("0",)), ("added", "valvula", ("1",))]
    assert told({}, {"valvula": []}) == []


# ---------------------------------------------------------------- the results


def results(folder: Path, oil: float, pressure: float, english: bool = False) -> Path:
    folder.mkdir(parents=True)
    (folder / "resumoPermanente.dat").write_text(
        f"Vazao volumetrica standard de oleo morto (Sm3/d); P_ANM (kgf/cm2);\n{oil} ; 20 ;\n")
    time, p = ("Time", "Pressure") if english else ("Tempo", "Pressao")
    (folder / "TENDP-30.dat").write_text(f"# Label = PDG\n {time} (s) ; {p} (kgf/cm2) ;\n0 ; 1 ;\n60 ; {pressure} ;\n")
    return folder


def test_results_are_compared_whatever_their_language(tmp_path):
    folders = results(tmp_path / "a", 1000, 100), results(tmp_path / "b", 1100, 90, english=True)
    a, b = (cd.quantities(cd.case_of(f)) for f in folders)
    rows = {(r.of.name, r.of.where): r for r in cd.compare(a, b)}
    oil = rows["Vazao volumetrica standard de oleo morto", ""]
    assert oil.difference == 100 and oil.relative == pytest.approx(0.1)
    assert [(r.difference, r.of.time) for r in rows.values() if r.of.where == "PDG"] == [(-10, 60)]
    alone = cd.compare(a, [])
    assert all(r.b is None and r.difference is None and r.relative is None for r in alone)
    assert cd.case_of(tmp_path / "none") is None


# ---------------------------------------------------------------- the window

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QFileDialog  # noqa: E402

from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)


@pytest.fixture
def pair(tmp_path) -> tuple[Path, Path]:
    model = templates.well({})
    a = templates.write_new(tmp_path / "a.mr3", model)
    model["separador"]["pressao"] = [30]
    model["material"].append({"id": 77, "rotulo": "Foam", "condutividade": 0.1})
    b = templates.write_new(tmp_path / "b.mr3", translation.to_en(model))
    results(tmp_path / "a", 1000, 100)
    results(tmp_path / "b", 1100, 90)
    return a, b


def cells(table, row: int) -> list[str]:
    return [table.item(row, c).text() for c in range(table.columnCount())]


def compared(window, qtbot, *paths):  # noqa: F811
    d = window.compare_models(*paths)
    qtbot.waitUntil(lambda: len(d.sides) == 2, timeout=5000)
    return d


def test_the_window_tells_the_changes_and_the_results(window, pair, qtbot):  # noqa: F811
    d = compared(window, qtbot, *pair)
    assert [c.section for c in d.changes] == ["material", "separador"]
    assert cells(d.changes_table, 0)[1:4] == ["Foam", tr("compare.wholeItem"), "—"]
    assert cells(d.changes_table, 1)[4] == "30"
    assert d.changes_table.horizontalHeaderItem(3).text() == "a"
    row = next(cells(d.results_table, r) for r in range(d.results_table.rowCount())
               if d.results_table.item(r, 1).text() == "PDG")
    assert row[3:6] == ["100", "90", "-10"] and row[6] == "-10.00%"
    try:
        us.set_current(us.UnitSystem(us.ENGINE, {"pressure": "bar"}))
        d.apply_units()
        assert "bar" in cells(d.changes_table, 1)[2] and cells(d.changes_table, 1)[4].startswith("29.4")
    finally:
        us.set_current(us.UnitSystem())
    d.filter.setText("foam")
    assert not d.changes_table.isRowHidden(0) and d.changes_table.isRowHidden(1)
    d.swap()
    qtbot.waitUntil(lambda: len(d.sides) == 2, timeout=5000)
    assert d.changes[0].kind == md.REMOVED
    d.close()


def test_a_change_opens_its_model_there(window, pair, qtbot):  # noqa: F811
    d = compared(window, qtbot, *pair)
    d.open_change(1)
    tab = window.current_tab()
    assert tab.path == pair[1] and "/press" in tab.docs.selection
    d.close()


def test_an_open_model_is_compared_as_it_is(window, pair, qtbot):  # noqa: F811
    tab = window.open_path(pair[0])
    assert tab.docs.set_values([("/separador/pressao/0", 30)])
    d = compared(window, qtbot, *pair)
    assert [(c.section, c.a, c.b) for c in d.changes] == [("material", None, d.changes[0].b)]
    assert "a.mr3" in d.results_note.text()  # changed after its run
    d.close()


def test_what_cannot_be_compared_says_why(window, pair, qtbot, tmp_path):  # noqa: F811
    (tmp_path / "bad.mr3").write_text("{")
    d = compared(window, qtbot, pair[0], tmp_path / "bad.mr3")
    assert "bad.mr3" in d.said.text() and not d.changes and not d.csv_btn.isEnabled()
    d.close()
    same = templates.write_new(tmp_path / "same.mr3", json.loads(pair[0].read_text(encoding="utf-8")))
    d = compared(window, qtbot, pair[0], same)
    assert d.count.text() == tr("compare.same") and "same.mr3" in d.results_note.text()
    d.close()
    d = window.compare_models()  # nothing open: it asks for two
    assert d.said.text() == tr("compare.choose")
    d.close()


def test_both_tables_go_to_a_file(window, pair, qtbot, tmp_path, monkeypatch):  # noqa: F811
    d = compared(window, qtbot, *pair)
    out = tmp_path / "c.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    d.save_csv()
    text = out.read_text(encoding="utf-8-sig")
    assert "Foam" in text and "PDG" in text
    d.close()
