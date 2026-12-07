"""The multi-stage ESP reports its shaft power in the steady state, as the transient does: the first ESP power column
of resumoPermanente.dat and the pump power of the trend at t = 0 are the motor power times the motor efficiency. The
motor power stays in the second ESP power column. Both checks need a successful run with a positive motor power."""

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "MultiESP"
SHAFT = "ESP power (considering only hydraulic efficiency) 0, (HP)"
MOTOR = "ESP power (considering only motor efficiency) 0, (HP)"
KW_PER_HP = 0.7457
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


def table(path):
    """Column names and rows of a ';' separated output, skipping the '#' comment lines."""
    lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
             if line.strip() and not line.startswith("#")]
    split = [[field.strip() for field in line.split(";")] for line in lines]
    return split[0], split[1:]


@pytest.fixture(scope="module")
def run(engine, tmp_path_factory):
    """demos/MultiESP with the pump power in the trend at the pump depth, cut one second after the steady state."""
    directory = tmp_path_factory.mktemp("multi_esp")
    model = json.loads((DEMO / "MultiESP.mr3").read_text(encoding="utf-8"))
    model["time"]["finalTime"] = 1.0
    pump = model["multiESP"][0]
    trend = next(t for t in model["productionTrend"] if t["measuredLength"] == pump["measuredLength"])
    trend["pumpPower"] = True
    shutil.copy2(DEMO / "PVTSIM-MARLIM.tab", directory)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    log = directory / "simulacao.log"
    status = (json.loads(log.read_text(encoding="utf-8", errors="replace"))["resultadoSimulacao"]["status"]
              if log.is_file() else "no simulacao.log")
    summary = {}
    if (directory / "resumoPermanente.dat").is_file():
        names, rows = table(directory / "resumoPermanente.dat")
        summary = dict(zip(names, rows[0])) if rows else {}
    motor = float(summary.get(MOTOR, "nan"))
    return directory, status, summary, motor, motor * pump["motorEfficiency"] / 100


def check_run(status, motor):
    """The engine exits with 0 also when the simulation fails: the outcome is the status in simulacao.log."""
    assert status == "sucesso", f"simulacao.log status {status!r}"
    assert math.isfinite(motor) and motor > 0, f"motor power {motor} HP in resumoPermanente.dat"


def test_summary_reports_the_shaft_power(run):
    _, status, summary, motor, shaft = run
    check_run(status, motor)
    reported = float(summary[SHAFT])
    assert reported == pytest.approx(shaft, rel=1e-4), (
        f"first ESP power column {reported} HP, motor power {motor} HP, shaft power {shaft} HP")


def test_trend_starts_with_the_shaft_power(run):
    directory, status, _, motor, shaft = run
    check_run(status, motor)
    trends = [path for path in directory.glob("TENDP-*.dat") if "Pump power (kW)" in path.read_text(errors="replace")]
    assert len(trends) == 1
    names, rows = table(trends[0])
    first = dict(zip(names, rows[0]))
    assert float(first["Time (s)"]) == 0
    reported = float(first["Pump power (kW)"])
    assert reported == pytest.approx(shaft * KW_PER_HP, rel=1e-4), (
        f"pump power at t = 0 {reported} kW, motor power {motor * KW_PER_HP} kW, shaft power {shaft * KW_PER_HP} kW")
