"""Integration checks for paired BHP and outlet-temperature VFP tables."""

import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
TABLE_FILES = (
    ("bhpsIMEX.imx", "whtsIMEX.imx"),
    ("bhpsEclipse.ecp", "thtsEclipse.ecp"),
    ("bhpsIMEXnew.imx", "whtsIMEXnew.imx"),
    ("bhpsEclipsenew.ecp", "thtsEclipsenew.ecp"),
)
# Synthetic three-component fluid (methane, n-butane and n-decane, 20/20/60 mol %) in the PVTsim CTM tag layout. Molar
# mass, Tc, Pc (46.0, 38.0 and 21.2 bar, written in atm), acentric factor and ideal-gas Cp coefficients (written as
# Cp/R) from Reid, Prausnitz & Poling, The Properties of Gases and Liquids, 4th ed., appendix A; parachors from Quayle's
# increments. EOS code 5 is PR78 without volume shift, and every kij is 0.
CTM_FLUID = """\
Synthetic three-component fluid (C1, nC4, nC10) in the PVTsim CTM tag layout
<Fluid IPROPS>
{Fluid Type} 1= Plus, 2= No-Plus, 4 = char {EoS}  {NComp}  {NPFrax} {Amount Unit} {ICHAX} {ISATX} {C7+ Char} {Wax frac in} {Author}
2,5,3,0,0,0,0,0,0,0
<Short Comp Name>
3
C1,nC4,nC10
<Tc> (K)
3
190.40,425.20,617.70
<Pc> (atm)
3
45.398470,37.503084,20.922773
<Acentric Factor> (no unit)
3
0.011,0.199,0.489
<Mwn> Number average (g/mol)
3
16.043,58.123,142.285
<Cp1> 1st coefficient in expression for Cp/R
3
2.315371662E+00,1.141087323E+00,-9.517681020E-01
<Cp2> 2nd coefficient in expression for Cp/R
3
6.270146740E-03,3.984844840E-02,1.155761366E-01
<Cp3> 3rd coefficient in expression for Cp/R
3
1.439740197E-06,-1.332691845E-05,-6.360356026E-05
<Cp4> 4th coefficient in expression for Cp/R
3
-1.361558816E-09,-3.394274717E-10,1.360356026E-08
<Parachor> (no unit)
3
71.0,191.0,431.0
<kij PR>
3
0.0,0.0,0.0
<Comp Amount CT> mol percent
3
20.0,20.0,60.0
"""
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


def run_ap(engine, directory, mode, parallel=False, rates=(1000, 2000, 3000),
           pressures=(10, 20), table=True, choke=None, threads=2,
           inlet_condition=0, series_length=1, analysis_override=None,
           expected_error=None, model_override=None, expected_returncode=0,
           inlet_quality=0.0, gas_oil_ratio=0, edit_model=None):
    directory.mkdir(parents=True, exist_ok=True)
    model = json.loads((ROOT / "demos/smoothPipeFriction/atritoTuboLiso.mr3").read_text(encoding="utf-8"))
    model["configuracaoInicial"].update({
        "AP": True,
        "paralelizaAP": parallel,
        "arquivoAP": "leituraAP.json",
    })
    model["fonteLiquido"][0]["temperatura"] = [80.0]
    model["fluidosProducao"][0]["rgo"] = gas_oil_ratio
    if inlet_condition:
        boundary = {
            "ativo": True,
            "tempo": [10 * index for index in range(series_length)],
            "pressao": [30 + index for index in range(series_length)],
            "temperatura": [80 - index for index in range(series_length)],
            "razaoBeta": [0.0] * series_length,
        }
        if inlet_condition == 1:
            boundary["titulo"] = [inlet_quality] * series_length
            boundary["indFluido"] = 0
            model["configuracaoInicial"]["condicaoPressao"] = boundary
        else:
            boundary["VazMass"] = [20 + index for index in range(series_length)]
            model["configuracaoInicial"]["condicaoVazPres"] = boundary
    if choke is not None:
        model["chokeSup"] = {"tempo": [0], "abertura": [choke], "coeficienteDescarga": 0.84}
        model["tendP"] = [{
            "ativo": True, "comprimentoMedido": 5000, "dt": 1,
            "temperatura": True, "tempChokeJus": True,
        }]
    analysis = {
        "tipoAP": int(table),
        "vfp": mode,
        "nthread": threads,
        "imprimePerfil": choke is not None and not table,
        "psep": {"pressao": list(pressures)},
        "RGO-fluido0": {"RGO": [gas_oil_ratio]},
        "BSW-fluido0": {"BSW": [0]},
        "FonteLiquido": [{"indiceFL": 0, "vazLiq": list(rates)}],
    }
    if analysis_override is not None:
        analysis = analysis_override
    if model_override is not None:
        model.update(model_override)
    if edit_model is not None:
        edit_model(model)
    (directory / "model.mr3").write_text(json.dumps(model), encoding="utf-8")
    (directory / "leituraAP.json").write_text(json.dumps(analysis), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=120,
    )
    (directory / "stdout.txt").write_text(process.stdout, encoding="utf-8")
    (directory / "stderr.txt").write_text(process.stderr, encoding="utf-8")
    log = directory / "simulacao.log"
    details = process.stdout[-4000:] + process.stderr[-4000:]
    if log.is_file():
        details += "\n" + log.read_text(encoding="utf-8", errors="replace")[-4000:]
    if expected_error is not None:
        assert process.returncode != 0, details
        assert expected_error in details, details
    else:
        assert process.returncode == expected_returncode, details
    return directory


def table_rows(path, count):
    lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    return [[float(value) for value in line.replace("/", "").split()] for line in lines[-count:]]


def generic_rows(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        values = []
        for field in line.split(";"):
            try:
                values.append(float(field))
            except ValueError:
                continue
        if values:
            rows.append(values)
    return rows


@pytest.mark.parametrize("mode", range(4))
@pytest.mark.parametrize("parallel", [False, True], ids=["serial", "parallel"])
def test_paired_vfp_tables(engine, tmp_path, mode, parallel):
    run_ap(engine, tmp_path, mode, parallel)
    pressure_name, temperature_name = TABLE_FILES[mode]
    temperature_text = (tmp_path / temperature_name).read_text(encoding="utf-8")
    assert "BHP" not in temperature_text
    if mode in (1, 3):
        assert "METRIC" in temperature_text
        assert "FIELD" not in temperature_text
        assert "THT" in temperature_text
        assert "METRIC" in (tmp_path / pressure_name).read_text(encoding="utf-8")
        rows, values_per_row = 2, 3
    else:
        assert "*WHT\n" in temperature_text
        assert "[C]" in temperature_text
        rows, values_per_row = 3, 2

    pressure_rows = table_rows(tmp_path / pressure_name, rows)
    temperature_rows = table_rows(tmp_path / temperature_name, rows)
    for pressure, temperature in zip(pressure_rows, temperature_rows, strict=True):
        assert pressure[:-values_per_row] == temperature[:-values_per_row]
        assert len(pressure) == len(temperature)
        assert all(math.isfinite(value) and 20 < value < 100 for value in temperature[-values_per_row:])

    cases = generic_rows(tmp_path / "tabelaGenericaAP.dat")
    assert len(cases) == 6
    assert all(len(row) == 5 for row in cases)
    pressure_values = [value for row in pressure_rows for value in row[-values_per_row:]]
    assert pressure_values == [row[-1] for row in cases]


@pytest.mark.parametrize("mode", range(4))
def test_serial_parallel_vfp_agree(engine, tmp_path, mode):
    serial = run_ap(engine, tmp_path / "serial", mode)
    parallel = run_ap(engine, tmp_path / "parallel", mode, parallel=True)
    rows = 2 if mode in (1, 3) else 3
    for filename in TABLE_FILES[mode]:
        for serial_row, parallel_row in zip(
            table_rows(serial / filename, rows), table_rows(parallel / filename, rows), strict=True,
        ):
            assert serial_row == pytest.approx(parallel_row, rel=1e-4)


def test_temperature_matches_unrestricted_outlet(engine, tmp_path):
    tables = run_ap(engine, tmp_path / "tables", 3, parallel=True)
    summary = run_ap(engine, tmp_path / "summary", 3, parallel=True, table=False)
    summary_rows = [
        [float(value) for value in line.split(";") if value.strip()]
        for line in (summary / "variaveisInteresseAP.dat").read_text(encoding="utf-8").splitlines()[1:]
        if line.strip()
    ]
    temperatures = [value for row in table_rows(tables / "thtsEclipsenew.ecp", 2) for value in row[-3:]]
    assert temperatures == pytest.approx([row[3] for row in summary_rows], rel=1e-4)


@pytest.mark.parametrize("mode", range(4))
@pytest.mark.parametrize("parallel", [False, True], ids=["serial", "parallel"])
def test_temperature_matches_downstream_choke(engine, tmp_path, mode, parallel):
    tables = run_ap(engine, tmp_path / "tables", mode, parallel=parallel, rates=(1000, 2000), choke=0.02)
    summary = run_ap(engine, tmp_path / "summary", mode, rates=(1000, 2000), table=False, choke=0.02)
    trend = generic_rows(summary / "TENDP-AP-5000.dat")
    temperatures = [value for row in table_rows(tables / TABLE_FILES[mode][1], 2) for value in row[-2:]]
    assert len(trend) == len(temperatures) == 4
    assert temperatures == pytest.approx([row[3] for row in trend], abs=1e-3)
    assert any(abs(row[2] - row[3]) > 1e-3 for row in trend)


@pytest.mark.parametrize("mode", range(4))
def test_failed_vfp_case_preserves_position(engine, tmp_path, mode):
    # exit 5: partial execution, the failed case is discarded and the others are kept
    run_ap(engine, tmp_path, mode, rates=(2000, 1e12), pressures=(10,), expected_returncode=5)
    rows, values_per_row = (1, 2) if mode in (1, 3) else (2, 1)
    pressure_name, temperature_name = TABLE_FILES[mode]
    pressures = [value for row in table_rows(tmp_path / pressure_name, rows) for value in row[-values_per_row:]]
    temperatures = [value for row in table_rows(tmp_path / temperature_name, rows) for value in row[-values_per_row:]]
    assert pressures[0] != -1e10
    assert temperatures[0] != -1e10
    assert pressures[1] == temperatures[1] == -1e10


@pytest.mark.parametrize("mode", range(4))
@pytest.mark.parametrize("threads", [1, 4])
def test_parallel_vfp_preserves_serial_results_for_thread_counts(
    engine, tmp_path, mode, threads,
):
    serial = run_ap(engine, tmp_path / "serial", mode)
    parallel = run_ap(
        engine, tmp_path / "parallel", mode, parallel=True, threads=threads,
    )
    rows = 2 if mode in (1, 3) else 3
    for filename in TABLE_FILES[mode]:
        for serial_row, parallel_row in zip(
            table_rows(serial / filename, rows),
            table_rows(parallel / filename, rows),
            strict=True,
        ):
            assert serial_row == pytest.approx(parallel_row, rel=1e-4)


@pytest.mark.parametrize("condition", [1, 2], ids=["pressure", "flow-pressure"])
@pytest.mark.parametrize("series_length", [1, 3])
@pytest.mark.parametrize("threads", [1, 2, 4])
def test_parallel_inlet_boundary_series_preserves_serial_results(
    engine, tmp_path, condition, series_length, threads,
):
    options = {
        "mode": 3,
        "inlet_condition": condition,
        "series_length": series_length,
    }
    serial = run_ap(engine, tmp_path / "serial", **options)
    parallel = run_ap(
        engine, tmp_path / "parallel", parallel=True, threads=threads, **options,
    )
    for filename in TABLE_FILES[3]:
        serial_rows = table_rows(serial / filename, 2)
        parallel_rows = table_rows(parallel / filename, 2)
        for serial_row, parallel_row in zip(serial_rows, parallel_rows, strict=True):
            assert all(math.isfinite(value) for value in parallel_row)
            assert all(20 < value < 100 for value in parallel_row[-3:])
            assert parallel_row == pytest.approx(serial_row, rel=1e-4)
    assert all(
        value == 30
        for row in table_rows(parallel / TABLE_FILES[3][0], 2)
        for value in row[-3:]
    )


@pytest.mark.parametrize("threads", [1, 2, 4])
def test_parallel_gas_inlet_with_active_choke_preserves_serial_results(engine, tmp_path, threads):
    # gas pressure inlet behind an active surface choke: the parallel sweep, whose flow guesses come from the inlet gas
    # source, solves every sequence as the serial sweep does
    options = {
        "mode": 3,
        "rates": (1000,),
        "pressures": (10, 15, 20),
        "choke": 0.1,
        "inlet_condition": 1,
        "inlet_quality": 1.0,
        "gas_oil_ratio": 100,
    }
    serial = run_ap(engine, tmp_path / "serial", **options)
    parallel = run_ap(engine, tmp_path / "parallel", parallel=True, threads=threads, **options)
    for filename in TABLE_FILES[3]:
        serial_rows = table_rows(serial / filename, 3)
        parallel_rows = table_rows(parallel / filename, 3)
        for serial_row, parallel_row in zip(serial_rows, parallel_rows, strict=True):
            assert all(math.isfinite(value) for value in parallel_row)
            assert parallel_row == pytest.approx(serial_row, rel=1e-4)
    assert all(row[-1] == 30 for row in table_rows(parallel / TABLE_FILES[3][0], 3))


def compositional_rich_gas(model):
    model["configuracaoInicial"].update({
        "modeloFluidoTabelaFlash": False,
        "modeloFluidoComposicional": True,
        "pvtsimArq": "C1-nC4-nC10.ctm",
        "tipoFluido": 1,
    })
    model["fluidosProducao"][0].update({
        "fracCO2": 0.0, "correlacaoCritica": 1, "modeloOleoMorto": 0,
        "temp1": 20.0, "visc1": 0.92, "temp2": 40.0, "visc2": 0.68,
    })
    model["fonteLiquido"][0]["beta"] = [0.0]


@pytest.mark.parametrize("threads", [1, 4])
def test_parallel_compositional_rich_gas_inlet_with_active_choke_preserves_serial_results(engine, tmp_path, threads):
    # two-phase pressure inlet of a gas-dominated compositional fluid behind an active surface choke: the steady state
    # takes the guess of the parallel sweep in its black-oil stage, which carries the inlet flow in a liquid source,
    # while the compositional stage carries it in a gas source; the parallel sweep solves every sequence as the serial
    # sweep does
    options = {
        "mode": 3,
        "rates": (1000,),
        "pressures": (10, 15, 20),
        "choke": 0.3,
        "inlet_condition": 1,
        "inlet_quality": 0.9,
        "edit_model": compositional_rich_gas,
    }
    runs = []
    for name, parallel in (("serial", False), ("parallel", True)):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "C1-nC4-nC10.ctm").write_text(CTM_FLUID, encoding="utf-8")
        runs.append(run_ap(engine, directory, parallel=parallel, threads=threads, **options))
    serial, parallel = runs
    for filename in TABLE_FILES[3]:
        serial_rows = table_rows(serial / filename, 3)
        parallel_rows = table_rows(parallel / filename, 3)
        for serial_row, parallel_row in zip(serial_rows, parallel_rows, strict=True):
            assert all(math.isfinite(value) for value in parallel_row)
            assert parallel_row == pytest.approx(serial_row, rel=1e-4)


@pytest.mark.parametrize("threads", [1, 4])
def test_parallel_compositional_rich_gas_inlet_without_choke_discards_the_serial_failures(engine, tmp_path, threads):
    # without a choke, the compositional stage of this rich gas fails at a separator pressure of 11 kgf/cm2 after its
    # black-oil stage converged; another guess cannot change the compositional start, so the parallel sweep discards
    # that sequence without trying again and, as the serial sweep, solves the other two
    options = {
        "mode": 3,
        "rates": (1000,),
        "pressures": (10, 11, 13),
        "inlet_condition": 1,
        "inlet_quality": 0.9,
        "edit_model": compositional_rich_gas,
        "expected_returncode": 5,
    }
    runs = []
    for name, parallel in (("serial", False), ("parallel", True)):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "C1-nC4-nC10.ctm").write_text(CTM_FLUID, encoding="utf-8")
        runs.append(run_ap(engine, directory, parallel=parallel, threads=threads, **options))
    serial, parallel = runs
    for filename in TABLE_FILES[3]:
        serial_rows = table_rows(serial / filename, 3)
        parallel_rows = table_rows(parallel / filename, 3)
        for serial_row, parallel_row in zip(serial_rows, parallel_rows, strict=True):
            assert parallel_row == pytest.approx(serial_row, rel=1e-4)
    assert [row[-1] for row in table_rows(parallel / TABLE_FILES[3][0], 3)] == [30, -1e10, 30]
