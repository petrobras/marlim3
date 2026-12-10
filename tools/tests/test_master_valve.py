"""In the transient, Master1 is modelled as a valve only below `razaoAreaAtiva` (0.4 of the pipe area by default);
above it, the valve is treated as fully open."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "2zones-2GLVs-2-Check-PA"
MODEL = "2zonas-2VGLs-2-Check-AP.mr3"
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


def bottom_pressure(engine, directory, opening, active_area_ratio=None):
    """Tubing-bottom pressure (kgf/cm2) after 150 s, with Master1 going from fully open to `opening` between 10 and 40 s."""
    model = json.loads((DEMO / MODEL).read_text(encoding="utf-8"))
    model["configuracaoInicial"].update({"AP": False, "transiente": True})
    model["tempo"]["tempoFinal"] = 150
    model["master1"].update({"abertura": [1.0, 1.0, opening], "tempo": [0.0, 10.0, 40.0]})
    if active_area_ratio is not None:
        model["master1"]["razaoAreaAtiva"] = active_area_ratio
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
    # trend of the tendP at 7 m: "#" comment lines, the column titles, then "time ; pressure ; ..." rows
    trend = (directory / "TENDP-7.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    rows = [line for line in trend if line.strip() and not line.startswith("#")]
    return float(rows[-1].split(";")[1])


def test_master1_is_a_valve_only_below_the_active_area_ratio(engine, tmp_path):
    open_valve = bottom_pressure(engine, tmp_path / "open", 1.0)
    default_ratio = bottom_pressure(engine, tmp_path / "default_ratio", 0.1)
    low_ratio = bottom_pressure(engine, tmp_path / "ratio_0_05", 0.1, active_area_ratio=0.05)
    assert default_ratio > open_valve + 1.0, "at 10 % of the area, below the default ratio, Master1 must throttle the well"
    assert low_ratio == pytest.approx(open_valve, abs=0.1), "at 10 % of the area, above a ratio of 0.05, Master1 is open"
