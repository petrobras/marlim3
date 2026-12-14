"""A source above the first cell leaves a closed section below it, for example a sump below the perforations
(demos/simplifiedProduction-rathole), and the XY-mode length check tolerates the rounding of the cell lengths."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
RATHOLE = ROOT / "demos" / "simplifiedProduction-rathole" / "producaoSimplificado-rathole.mr3"
SMOOTH = ROOT / "demos" / "smoothPipeFriction" / "atritoTuboLiso.mr3"
SUMP = 200.0  # m, the closed section of the demo, below the IPR
COLUMNS = {"face": "Comprimento (m) Fronteira F", "x": "Comprimento (m) Centro Volume C", "p": "Pressao (kgf/cm2) C",
           "T": "Temperatura (C) C", "H": "Holdup de liquido (-) C", "gas": "Vazao Massica do Gas (kg/s) F",
           "liquid": "Vazao Massica do Liquido (kg/s) F"}
pytestmark = pytest.mark.simulacao


@pytest.fixture(scope="module")
def engine():
    configured = os.environ.get("MARLIM3_TEST_EXECUTABLE")
    suffix = ".exe" if sys.platform == "win32" else ""
    candidates = [Path(configured)] if configured else [
        ROOT / "build" / f"Marlim3{suffix}",
        ROOT / "tools" / "marlim3" / f"Marlim3{suffix}",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    pytest.skip("Compiled engine not found; set MARLIM3_TEST_EXECUTABLE")


def steady_profile(engine, directory, model):
    """Runs the steady state of `model` and returns its production profile, one dict per cell (keys of COLUMNS)."""
    directory.mkdir(parents=True)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "sucesso", result["logs"][-1]
    # first line: run information; second: column titles; then one row per cell
    lines = (directory / "PERFISP-0.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    names = [name.strip() for name in lines[1].split(";")]
    index = {key: names.index(title) for key, title in COLUMNS.items() if title in names}
    rows = [[float(value) for value in line.split(";") if value.strip()] for line in lines[2:] if line.strip()]
    return [{key: row[i] for key, i in index.items()} for row in rows]


def with_sump(length):
    """The demo with a closed section of `length` m (100 m cells, same geothermal gradient); the well above it unchanged."""
    model = json.loads(RATHOLE.read_text(encoding="utf-8"))
    shift = length - SUMP
    model["configuracaoInicial"]["yProdInicio"] = -length
    sump = model["dutosProducao"][0]
    cells = round(length / 100.0)
    sump.update({"nCelulas_XY": cells, "discretizacao": [{"nCelulas": cells, "comprimento": 100.0}]})
    bottom, top = sump["condicoesIniciais"]["tempExterna"]
    sump["condicoesIniciais"]["tempExterna"] = [top + (bottom - top) * length / SUMP, top]
    for key in ("ipr", "fonteLiquido", "fonteGas"):
        for source in model.get(key, []):
            source["comprimentoMedido"] += shift
    model["master1"]["comprimentoMedido"] += shift
    for valve in model["fonteGasLift"]:
        valve["comprimentoMedidoProducao"] += shift
    return model


def test_closed_section_below_the_first_source_holds_static_liquid(engine, tmp_path):
    """The steady state of a closed inlet without a source in the first cell used to stop with FALHA 1003 (up to
    3.10.3) or FALHA 1005 (after #154)."""
    cells = steady_profile(engine, tmp_path / "demo", json.loads(RATHOLE.read_text(encoding="utf-8")))
    sump = [cell for cell in cells if cell["x"] < SUMP]
    assert len(sump) == 2
    assert all(cell["H"] == pytest.approx(1.0, abs=1e-9) for cell in sump), "the rising closed section is full of liquid"
    for cell in cells:
        if cell["face"] <= SUMP:  # faces at 0, 100 and 200 m: below the IPR
            assert cell["gas"] == pytest.approx(0.0, abs=1e-12) and cell["liquid"] == pytest.approx(0.0, abs=1e-12)
    density = (sump[0]["p"] - sump[1]["p"]) * 98066.5 / (9.80665 * (sump[1]["x"] - sump[0]["x"]))
    assert 700.0 < density < 1000.0, f"density of the static column: {density:.0f} kg/m3"


def test_closed_section_length_does_not_change_the_flow_above_it(engine, tmp_path):
    long_sump = [cell for cell in steady_profile(engine, tmp_path / "sump_200", with_sump(200.0)) if cell["x"] > 200.0]
    short_sump = [cell for cell in steady_profile(engine, tmp_path / "sump_100", with_sump(100.0)) if cell["x"] > 100.0]
    assert len(long_sump) == len(short_sump)
    for a, b in zip(long_sump, short_sump):
        assert a["x"] - 200.0 == pytest.approx(b["x"] - 100.0)
        assert a["p"] == pytest.approx(b["p"], abs=0.01)
        assert a["T"] == pytest.approx(b["T"], abs=0.01)
        assert a["H"] == pytest.approx(b["H"], abs=1e-3)
        assert a["liquid"] == pytest.approx(b["liquid"], rel=1e-3, abs=1e-9)
        assert a["gas"] == pytest.approx(b["gas"], rel=1e-3, abs=1e-9)


def test_xy_cell_lengths_may_differ_from_the_pipe_length_by_rounding(engine, tmp_path):
    """65 cells of 5000/65 m add up to the 5000 m pipe only within rounding; a relative tolerance of 1e-15 rejected
    the model with FALHA 1003."""
    model = json.loads(SMOOTH.read_text(encoding="utf-8"))
    coarse = steady_profile(engine, tmp_path / "cells_50", model)
    model["dutosProducao"][0]["nCelulas_XY"] = 65
    fine = steady_profile(engine, tmp_path / "cells_65", model)
    assert len(fine) == 65
    assert fine[-1]["x"] == pytest.approx(5000.0 - 5000.0 / 65 / 2)
    assert fine[0]["p"] == pytest.approx(coarse[0]["p"], rel=0.01)
