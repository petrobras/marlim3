"""Master1 and the surface choke in a short transient of a gas-lift well."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "2zones-2GLVs-2-Check-PA"
MODEL = "2zonas-2VGLs-2-Check-AP.mr3"
# positions in the "Celula de producao=" lines of the snapshot (WriteSnapShot, Num4Main.cpp)
SNAPSHOT_CELL = {"fontemassLR": 62, "fontemassGR": 63, "fontemassCR": 64,
                 "DmasschokeG": 108, "DmasschokeL": 109, "DmasschokeC": 110}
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


def run_transient(engine, directory, master1=None, surface_choke=None):
    """150 s transient of the demo, from its steady state, with the given `master1` and `chokeSup` keys."""
    model = json.loads((DEMO / MODEL).read_text(encoding="utf-8"))
    model["configuracaoInicial"].update({"AP": False, "transiente": True})
    model["tempo"]["tempoFinal"] = 150
    model["master1"].update(master1 or {})
    model["chokeSup"].update(surface_choke or {})
    directory.mkdir(parents=True)
    shutil.copy2(DEMO / "PVTSIM-MARLIM.tab", directory)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "sucesso", result["logs"][-1]
    return directory


def bottom_pressure(directory):
    """Last tubing-bottom pressure (kgf/cm2) of the trend at 7 m."""
    trend = (directory / "TENDP-7.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    rows = [line for line in trend if line.strip() and not line.startswith("#")]
    return float(rows[-1].split(";")[1])


def closing_master1(opening, **keys):
    """Master1 going from fully open to `opening` between 10 and 40 s."""
    return {"abertura": [1.0, 1.0, opening], "tempo": [0.0, 10.0, 40.0], **keys}


def last_cell_at_the_end(directory):
    """Whether the surface choke limits the flow, and the last production cell, in the snapshot of the final time."""
    snapshots = sorted(directory.glob("Saida*-model.snp"), key=lambda path: int(re.match(r"Saida(\d+)-", path.name)[1]))
    lines = snapshots[-1].read_text(encoding="utf-8", errors="replace").splitlines()
    system = next(line for line in lines if line.startswith("variavel de Sistema de Escoamento"))
    cell = [line for line in lines if line.startswith("Celula de producao=")][-1].split("->")[1].split(";")
    choke_limits_flow = float(system.split("->")[1].split(";")[2]) == 1  # masChkSup
    return choke_limits_flow, {name: float(cell[position]) for name, position in SNAPSHOT_CELL.items()}


def test_master1_is_a_valve_only_below_the_active_area_ratio(engine, tmp_path):
    """Master1 is modelled as a valve only below `razaoAreaAtiva` (0.4 of the pipe area by default)."""
    open_valve = bottom_pressure(run_transient(engine, tmp_path / "open", master1=closing_master1(1.0)))
    default_ratio = bottom_pressure(run_transient(engine, tmp_path / "default_ratio", master1=closing_master1(0.1)))
    low_ratio = bottom_pressure(
        run_transient(engine, tmp_path / "ratio_0_05", master1=closing_master1(0.1, razaoAreaAtiva=0.05)))
    assert default_ratio > open_valve + 1.0, "at 10 % of the area, below the default ratio, Master1 must throttle the well"
    assert low_ratio == pytest.approx(open_valve, abs=0.1), "at 10 % of the area, above a ratio of 0.05, Master1 is open"


def test_surface_choke_mode_2_derivatives_split_like_the_flow(engine, tmp_path):
    """With `modoTitulo: 2` the quality is the ratio of the phase mass flow rates, which does not depend on pressure,
    so the pressure derivatives of the choke flow (`DmasschokeG/L/C`) split between the phases like the flow itself."""
    choke_limits_flow, cell = last_cell_at_the_end(run_transient(engine, tmp_path / "mode_2", surface_choke={"modoTitulo": 2}))
    assert choke_limits_flow, "the surface choke must limit the flow at the end of the run"
    flow = cell["fontemassGR"] / (cell["fontemassGR"] + cell["fontemassLR"] + cell["fontemassCR"])
    derivative = cell["DmasschokeG"] / (cell["DmasschokeG"] + cell["DmasschokeL"] + cell["DmasschokeC"])
    assert derivative == pytest.approx(flow, abs=0.01), "gas share of the derivatives and of the choke flow"
