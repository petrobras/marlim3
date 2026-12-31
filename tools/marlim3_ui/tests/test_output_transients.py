"""Saída and Transientes rules: profile instants from a sampling plan, trend points, changing inputs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marlim3_ui.core import geometry
from marlim3_ui.core import output as out
from marlim3_ui.core import transients as trn

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete" / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3"


@pytest.fixture
def model():
    return json.loads(DEMO.read_text(encoding="utf-8"))


def test_profile_instants_follow_a_changing_rate():
    assert out.profile_times([(0, 600)], 3000) == [0, 600, 1200, 1800, 2400, 3000]
    assert out.profile_times([(0, 1000), (2000, 100), (2500, 500)], 3100) == [
        0, 1000, 2000, 2100, 2200, 2300, 2400, 2500, 3000, 3100]  # the final time always closes
    assert out.profile_times([], 100) == [0.0]
    with pytest.raises(out.TooManyInstants) as e:  # it stopped at 99.999 s, without a word
        out.profile_times([(0, 0.001)], 1e6)
    assert e.value.count == 1_000_000_001
    assert len(out.profile_times([(0, 0.01)], 1000)) == 100_001
    times = out.profile_times([(0, 1000), (2000, 100), (2500, 500)], 4000)
    assert out.plan_of(times) == [(0, 1000), (2000, 100), (2500, 500)]  # read back from the vector


def test_default_plan(model):
    assert out.default_plan({"configuracaoInicial": {"transiente": True}}) == [(0.0, 600.0)]
    assert out.default_plan({"configuracaoInicial": {"transiente": False}}) == []
    plan = out.default_plan(model)  # the model's own instants
    assert out.profile_times(plan, out.final_time(model))[:3] == [0, 1000, 3000]


def test_flags_and_trend_points(model):
    on = [k for k, v in model["perfilServico"].items() if v is True]
    assert on and out.flags_changes(model, "/perfilServico", on[:1], True) == []  # already on
    assert out.flags_changes({}, "/perfilServico", ["pressao", "ugs"], True) == [
        ("/perfilServico", {"pressao": True, "ugs": True})]
    points = out.trend_points(model, "production")
    assert len(points) == 3 and all(p.length is not None for p in points)
    added = out.new_points(model, "production", out.distribute(1000, 3), model["tendP"][0])
    items = added[0][1]
    assert [i["comprimentoMedido"] for i in items[3:]] == [0, 500, 1000]
    assert items[3]["pressao"] == model["tendP"][0].get("pressao") and items[3]["id"] == items[2].get("id", 2) + 1
    assert len(out.remove_points(model, "production", [0])[0][1]) == 2


def test_trend_marks_sit_on_their_lines(model):
    prod = geometry.build_line(model, geometry.PRODUCTION)
    serv = geometry.build_line(model, geometry.SERVICE)
    marks = out.trend_marks(model, prod, serv)
    assert {m.key for m in marks} == {"tendP", "tendS"}
    assert all(m.line in (geometry.PRODUCTION, geometry.SERVICE) for m in marks)


def test_changing_inputs_by_unit(model):
    found = trn.series(model)
    names = {s.name for s in found}
    assert "master1 · abertura" in names and "separador · pressao" in names
    assert all(len(s.times) == len(s.values) for s in found)
    units = {"/master1/abertura/0": "-", "/separador/pressao/0": "kgf/cm2", "/chokeSup/abertura/0": "-"}
    groups = dict(trn.by_unit(trn.with_units(found, lambda p: units.get(p, ""))))
    assert {s.key for s in groups["-"]} >= {"abertura"} and len(groups) >= 2
    xs, ys = trn.extended(found[0], 1e9)
    assert xs[-1] == 1e9 and ys[-1] == ys[-2]


def test_paired_time_keys():
    doc = {"ipr": [{"tempoPressaoEstatica": [0, 100], "pressaoEstatica": [150, 140], "tempoip": [0, 50],
                    "ip": [10, 10], "ativo": True}]}
    found = trn.series(doc)
    assert [(s.label, s.key) for s in found] == [("ipr[0]", "pressaoEstatica")]  # ip never changes


def test_spread_trend_points_are_whole_metres():
    """H13: a fractional length gets no data (the engine names its header and data files differently)."""
    assert out.distribute(864.35, 3) == [0, 432, 864]
    assert all(isinstance(v, int) for v in out.distribute(1728.7, 7))


def test_trend_points_are_added_and_removed_without_rewriting_the_others():
    """L9: ``1E3`` stays ``1E3``; one undo step each."""
    from marlim3_ui.core.editing import Editor
    from marlim3_ui.core.jsondoc import Document

    doc = Document('{\n  "tendP": [\n    {"id": 0, "comprimentoMedido": 1E3},\n'
                   '    {"id": 1, "comprimentoMedido": -0}\n  ]\n}\n')
    ed = Editor(doc, None)
    ed.append_items("/tendP", [{"id": 2, "comprimentoMedido": 5}, {"id": 3, "comprimentoMedido": 6}],
                    doc.revision)
    assert "1E3" in doc.text and "-0" in doc.text and [p["id"] for p in doc.value["tendP"]] == [0, 1, 2, 3]
    ed.remove_items("/tendP", [1, 2], doc.revision)
    assert "1E3" in doc.text and [p["id"] for p in doc.value["tendP"]] == [0, 3]
    ed.remove_items("/tendP", [1], doc.revision)
    assert [p["id"] for p in doc.value["tendP"]] == [0]
