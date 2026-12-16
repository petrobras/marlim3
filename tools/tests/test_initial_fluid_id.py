"""The initial fluid (`iniFluidoP`) and the inlet pressure-condition fluid (`condicaoPressao.indFluido`) are fluid ids,
also when the steady state is computed, and an injector that does not read production fluids gets the default one."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "2zones-2GLVs-2-Check-PA"
SMOOTH = ROOT / "demos" / "smoothPipeFriction"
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


def run_profile(engine, directory, model, aux=()):
    directory.mkdir(parents=True)
    for path in aux:
        shutil.copy2(path, directory)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "sucesso", result["logs"][-1]
    # first line holds the run date
    return (directory / "PERFISP-0.dat").read_text(encoding="utf-8", errors="replace").splitlines()[1:]


def run_steady_state(engine, directory, id_offset, initial_position=0):
    model = json.loads((DEMO / MODEL).read_text(encoding="utf-8"))
    model["configuracaoInicial"].update({"AP": False, "transiente": False})
    model["configuracaoInicial"]["iniFluidoP"] = initial_position + id_offset
    for fluid in model["fluidosProducao"]:
        fluid["id"] += id_offset
    for ipr in model["ipr"]:
        ipr["indiFluidoPro"] += id_offset
    return run_profile(engine, directory, model, [DEMO / "PVTSIM-MARLIM.tab"])


def test_initial_fluid_id_does_not_need_to_match_its_position(engine, tmp_path):
    reference = run_steady_state(engine, tmp_path / "ids_from_zero", 0)
    shifted = run_steady_state(engine, tmp_path / "ids_from_five", 5)
    assert shifted == reference


def test_initial_fluid_id_selects_the_second_fluid(engine, tmp_path):
    """With ids 1 and 2, `iniFluidoP: 2` is the second fluid; converting the id twice would pick the first."""
    first = run_steady_state(engine, tmp_path / "ids_from_zero_first", 0, initial_position=0)
    second = run_steady_state(engine, tmp_path / "ids_from_zero_second", 0, initial_position=1)
    assert second != first, "the two fluids must give different profiles for this check to be meaningful"
    shifted = run_steady_state(engine, tmp_path / "ids_from_one_second", 1, initial_position=1)
    assert shifted == second


def pressure_condition_model(fluid_id, reverse):
    """smoothPipeFriction with fluids of ids 1 and 2 and an inlet pressure condition on fluid `fluid_id`."""
    model = json.loads((SMOOTH / "smoothPipeFriction.mr3").read_text(encoding="utf-8"))
    light = dict(model["productionFluid"][0], id=1)
    heavy = dict(light, id=2, api=15, gor=100, bsw=0.5)
    model["productionFluid"] = [heavy, light] if reverse else [light, heavy]
    model["initialConfig"]["initialFluidId"] = 1
    model["initialConfig"]["pressureCondition"] = {
        "active": True, "time": [0], "pressure": [30], "temperature": [80], "fluidQuality": [0.0],
        "betaRatio": [0.0], "fluidId": fluid_id,
    }
    for item in model["ipr"] + model["liquidSource"]:
        item["prodFluidId"] = 1
    return model


def test_pressure_condition_fluid_id_is_an_id(engine, tmp_path):
    """`pressureCondition.fluidId` picks the fluid by id, whatever its position in the list."""
    light = run_profile(engine, tmp_path / "light", pressure_condition_model(1, reverse=False))
    heavy = run_profile(engine, tmp_path / "heavy", pressure_condition_model(2, reverse=False))
    assert heavy != light, "the two fluids must give different profiles for this check to be meaningful"
    heavy_first = run_profile(engine, tmp_path / "heavy_first", pressure_condition_model(2, reverse=True))
    assert heavy_first == heavy


@pytest.mark.parametrize("key", ["initialFluidId", "fluidId"])
def test_fluid_position_that_is_not_an_id_is_refused(engine, tmp_path, key):
    """With ids 1 and 2, the value 0 is a valid position but not an id: the run stops in the reader."""
    model = pressure_condition_model(1, reverse=False)
    if key == "initialFluidId":
        model["initialConfig"]["initialFluidId"] = 0
    else:
        model["initialConfig"]["pressureCondition"]["fluidId"] = 0
    (tmp_path / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(tmp_path)], cwd=tmp_path,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    result = json.loads((tmp_path / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "falha"
    assert any("identificarFluidoProducao" in log.get("descricao", "") for log in result["logs"]), result["logs"]


def injector_model():
    """smoothPipeFriction as a well that injects the user liquid, which leaves production fluids unread."""
    model = json.loads((SMOOTH / "smoothPipeFriction.mr3").read_text(encoding="utf-8"))
    model["system"] = "INJ"
    model["injectionWellBC"] = {"active": True, "fluidType": 0, "boundaryCondition": 0, "salinity": 20.0,
                                "injectionTemp": 20.0, "stdLiquidFlowRate": 1000.0, "injectionPressure": 100.0,
                                "bottomholePressure": 150.0}
    model["ipr"] = [dict(model["ipr"][0], active=True, measuredLength=4950.0, staticPressure=[100.0])]
    model["liquidSource"][0]["active"] = False
    return model


def test_injector_with_the_default_production_fluid_runs(engine, tmp_path):
    directory = tmp_path / "injector"
    directory.mkdir()
    (directory / "model.mr3").write_text(json.dumps(injector_model()), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "-s", "INJETOR", "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "sucesso", result["logs"][-1]
