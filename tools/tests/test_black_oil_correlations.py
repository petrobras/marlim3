"""Black-oil correlations evaluated on a public demo with the engine."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
SMOOTH = ROOT / "demos" / "smoothPipeFriction" / "smoothPipeFriction.mr3"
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


def oil_profile(engine, directory, rs_pb_model):
    """smoothPipeFriction carrying 200 m3/d of a GOR-300 oil; returns the profile columns by header."""
    model = json.loads(SMOOTH.read_text(encoding="utf-8"))
    model["productionFluid"][0].update({"gor": 300, "RsPbModel": rs_pb_model})
    model["liquidSource"][0].update({"beta": [0.0], "liquidFlowRate": [200.0], "temperature": [80.0]})
    model["productionProfile"].update({"liquidViscosity": True, "gasViscosity": True, "gasOilRatio": True})
    directory.mkdir()
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    lines = (directory / "PERFISP-0.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    header = [name.strip() for name in lines[1].split(";")]
    rows = [line.split(";") for line in lines[2:] if line.strip() and not line.startswith("#")]

    def column(prefix):
        index = next(i for i, name in enumerate(header) if name.startswith(prefix))
        return [float(row[index]) for row in rows]

    return column("Liquid viscosity"), column("Gas viscosity"), column("RGO")


@pytest.mark.parametrize("rs_pb_model", [2, 4], ids=["standing", "direct-livia"])
def test_oil_keeps_its_liquid_viscosity_and_gor(engine, tmp_path, rs_pb_model):
    """Direct Livia (RsPbModel 4) at stock-tank pressure gave NaN, then gas viscosity and GOR 9.4e6 (#167)."""
    liquid, gas, gor = oil_profile(engine, tmp_path / "run", rs_pb_model)
    assert all(math.isfinite(value) for value in liquid + gas + gor)
    assert min(liquid) > 10 * max(gas)
    assert gor == pytest.approx([300.0] * len(gor), rel=1e-6)
