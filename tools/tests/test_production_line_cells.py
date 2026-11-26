"""Production lines with one, two and three cells, from the smooth-pipe friction demo."""

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "smoothPipeFriction"
MODEL = "atritoTuboLiso.mr3"
KGF_CM2 = 98066.5  # Pa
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


def run_with_cells(engine, directory, cells):
    """Steady state of the demo with its 5000 m production pipe split into `cells` equal cells."""
    model = json.loads((DEMO / MODEL).read_text(encoding="utf-8"))
    pipe = model["dutosProducao"][0]
    pipe["discretizacao"] = [{"nCelulas": cells, "comprimento": 5000.0 / cells}]
    pipe["nCelulas_XY"] = cells
    directory.mkdir(parents=True)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    return process, result


def profile(directory):
    """Cell-centre position (m), pressure (kgf/cm2) and friction term at the left face (Pa/m) of each cell."""
    lines = (directory / "PERFISP-0.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    rows = [line.split(";") for line in lines[2:] if line.count(";") > 5]
    return [(float(row[1]), float(row[3]), float(row[9])) for row in rows]


def test_one_cell_production_line_is_refused(engine, tmp_path):
    """The engine needs an inlet and an outlet cell: one cell stops the reading with event 1003."""
    process, result = run_with_cells(engine, tmp_path / "one", 1)
    assert process.returncode == 1
    assert (result["status"], result["etapa"], result["codigoSaida"]) == ("falha", "PRE", 1)
    failure = result["logs"][-1]
    assert (failure["log"], failure["codigo"], failure["propriedade"]) == ("FALHA", "1003", "#/dutosProducao")
    assert failure["descricao"].endswith("A linha de producao precisa de pelo menos duas celulas")
    assert not (tmp_path / "one" / "PERFISP-0.dat").exists()


@pytest.mark.parametrize("cells", [2, 3])
def test_short_production_lines_keep_their_end_cells(engine, tmp_path, cells):
    """Two and three cells run, and the last cell drops to the separator pressure by its own friction term."""
    process, result = run_with_cells(engine, tmp_path / str(cells), cells)
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    assert result["status"] == "sucesso", result["logs"][-1]
    cells_profile = profile(tmp_path / str(cells))
    assert len(cells_profile) == cells
    assert all(math.isfinite(value) for row in cells_profile for value in row)
    pressures = [pressure for _, pressure, _ in cells_profile]
    assert pressures == sorted(pressures, reverse=True)
    centre, pressure, friction = cells_profile[-1]
    separator = json.loads((DEMO / MODEL).read_text(encoding="utf-8"))["separador"]["pressao"][0]
    outlet_gradient = (pressure - separator) * KGF_CM2 / (5000.0 - centre)
    assert outlet_gradient == pytest.approx(friction, rel=1e-3)
