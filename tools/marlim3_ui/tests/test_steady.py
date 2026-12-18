"""Permanente's rules (``core/steady.py``): settings, flow model and boundary conditions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marlim3_ui.core import steady as st
from marlim3_ui.core import translation

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "simplifiedProduction.mr3"


@pytest.fixture
def model():
    return translation.to_pt(json.loads(DEMO.read_text(encoding="utf-8")))


def test_settings_write_missing_objects_whole(model):
    assert st.set_changes(model, "/configuracaoInicial/Avancado/acopColAnulPermForte", 3) == [
        ("/configuracaoInicial/Avancado", {"acopColAnulPermForte": 3})]
    assert st.set_changes(model, "/configuracaoInicial/Formacao/TempoProducao", 365) == []
    assert st.set_changes(model, "/configuracaoInicial/Formacao/TempoProducao", 30) == [
        ("/configuracaoInicial/Formacao/TempoProducao", 30)]
    assert st.set_changes(model, "/separador/pressao/0", 12) == [("/separador/pressao/0", 12)]
    assert st.set_changes({"a": 1}, "/configuracaoInicial/modoXY", True) == [("/configuracaoInicial", {"modoXY": True})]


def test_drift_correlation_goes_to_every_pattern(model):
    assert st.drift_enabled(model) and st.drift_correlation(model) == 1  # schema defaults
    changes = st.drift_changes(model, 4)
    assert ("/configuracaoInicial/correlacoesPorArranjo",
            {"estratificado": 4, "bolhaGolfada": 4, "anularChurn": 4}) in changes
    model["configuracaoInicial"]["correlacoesPorArranjo"] = {"estratificado": 2, "bolhaGolfada": 1}
    assert st.drift_correlation(model) is None  # differs by pattern
    assert st.drift_changes(model, 1)[-2:] == [("/configuracaoInicial/correlacoesPorArranjo/estratificado", 1),
                                               ("/configuracaoInicial/correlacoesPorArranjo/anularChurn", 1)]


def test_black_box_models_follow_the_inclination(model):
    incl = {d.label: round(d.inclination) for d in st.production_ducts(model)}
    assert incl == {"Well - uncoupled segment": 90, "Well": 90, "Flowline": 0, "Riser": 90}
    changes = st.flow_model_changes(model, 3, 6, 45)
    assert changes == [("/dutosProducao/0/correlacaoMR2", 3), ("/dutosProducao/1/correlacaoMR2", 3),
                       ("/dutosProducao/2/correlacaoMR2", 6), ("/dutosProducao/3/correlacaoMR2", 3)]
    model["dutosProducao"][2]["correlacaoMR2"] = 6
    assert len(st.flow_model_changes(model, 3, 6, 45)) == 3  # only what changes
    assert ("/configuracaoInicial/tipoModeloDrift", False) in st.black_box_changes(model, 3, 6, 45)


def test_boundary_rows_and_bulk_operations(model):
    rows = st.boundary_rows(model)
    by = {(r.group, r.quantity): r for r in rows}
    assert by[("separator", "pressao")].pointer == "/separador/pressao/0"
    assert by[("ipr", "pressaoEstatica")].value == 150
    assert not by[("gasSource", "vazaoGas")].active
    pressures = [r for r in rows if r.kind == "pressure"]
    assert st.adjust(pressures, "add", 5) == [("/separador/pressao/0", 15), ("/ipr/0/pressaoEstatica/0", 155)]
    assert st.adjust(pressures, "multiply", 1.1) == [("/separador/pressao/0", 11), ("/ipr/0/pressaoEstatica/0", 165)]
    assert st.adjust(pressures, "set", 10) == [("/ipr/0/pressaoEstatica/0", 10)]  # the separator already is
    with pytest.raises(ValueError):
        st.adjust(pressures, "divide", 2)
