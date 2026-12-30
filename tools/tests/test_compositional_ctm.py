"""A three-component fluid imported from a PVTsim CTM file, in the steady state of the smooth-pipe friction demo with
the compositional model: the reader takes the component count, the properties and the composition from the file, and
every cell is flashed into a liquid and a gas."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demos" / "smoothPipeFriction" / "atritoTuboLiso.mr3"
FLUID = "C1-nC4-nC10.ctm"
FEED = (0.2, 0.2, 0.6)  # mole fractions of methane, n-butane and n-decane in the file
LIQUID = "Fracoes molares no Liquido {}"
GAS = "Fracoes molares no Gas {}"
OVERALL = "Fracoes molares no Liquido + Gas  {}"
PRESSURE = "Pressao (kgf/cm2) C"
# Molar mass, Tc, Pc (46.0, 38.0 and 21.2 bar, written in atm), acentric factor and ideal-gas Cp coefficients (written
# as Cp/R) from Reid, Prausnitz & Poling, The Properties of Gases and Liquids, 4th ed., appendix A; parachors from
# Quayle's increments. EOS code 5 is PR78 without volume shift, and every kij is 0.
CTM = """\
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


def compositional_model():
    """The demo with its fluid read from the CTM file. The dead-oil viscosity points (about liquid n-decane) are
    required by the compositional model, and beta 0 makes the liquid source carry the produced fluid."""
    model = json.loads(DEMO.read_text(encoding="utf-8"))
    model["configuracaoInicial"].update(
        {"modeloFluidoTabelaFlash": False, "modeloFluidoComposicional": True, "pvtsimArq": FLUID})
    model["fluidosProducao"][0].update({"fracCO2": 0.0, "correlacaoCritica": 1, "modeloOleoMorto": 0,
                                        "temp1": 20.0, "visc1": 0.92, "temp2": 40.0, "visc2": 0.68})
    model["fonteLiquido"][0]["beta"] = [0.0]
    model["perfilProducao"].update({"pseudoLiquido": True, "pseudoGas": True, "pseudoMist": True})
    return model


@pytest.fixture(scope="module")
def profile(engine, tmp_path_factory):
    """Column titles and the rows of the production profile, one per cell."""
    directory = tmp_path_factory.mktemp("ctm")
    (directory / FLUID).write_text(CTM, encoding="utf-8")
    (directory / "model.mr3").write_text(json.dumps(compositional_model()), encoding="utf-8")
    process = subprocess.run(
        [str(engine), "--input", "model.mr3", "--dir", str(directory)], cwd=directory,
        capture_output=True, text=True, errors="replace", timeout=300,
    )
    assert process.returncode == 0, process.stdout[-3000:] + process.stderr[-3000:]
    result = json.loads((directory / "simulacao.log").read_text(encoding="utf-8"))["resultadoSimulacao"]
    assert result["status"] == "sucesso", result["logs"][-1]
    lines = (directory / "PERFISP-0.dat").read_text(encoding="utf-8", errors="replace").splitlines()
    names = [name.strip() for name in lines[1].split(";")]
    rows = [[float(value) for value in line.split(";") if value.strip()] for line in lines[2:] if line.strip()]
    return names, rows


def fractions(names, row, title):
    return [row[names.index(title.format(i))] for i in range(3)]


def test_ctm_file_gives_the_component_count_and_the_composition(profile):
    names, rows = profile
    assert len(rows) == 50
    for title in (LIQUID, GAS, OVERALL):
        assert title.format(2) in names and title.format(3) not in names
    for row in rows:
        assert fractions(names, row, OVERALL) == pytest.approx(FEED, abs=1e-12)


def test_every_cell_is_flashed_into_two_phases(profile):
    names, rows = profile
    pressures = [row[names.index(PRESSURE)] for row in rows]
    assert pressures == sorted(pressures, reverse=True)
    vapour = []
    for row in rows:
        liquid, gas = fractions(names, row, LIQUID), fractions(names, row, GAS)
        assert sum(liquid) == pytest.approx(1.0, abs=1e-9)
        assert sum(gas) == pytest.approx(1.0, abs=1e-9)
        assert gas[0] > FEED[0] > liquid[0], "methane goes to the gas"
        assert gas[2] < FEED[2] < liquid[2], "n-decane stays in the liquid"
        vapour.append((FEED[0] - liquid[0]) / (gas[0] - liquid[0]))
    assert all(0.0 < fraction < 1.0 for fraction in vapour)
    assert vapour[-1] > vapour[0], "more of the fluid is gas at the lower outlet pressure"
    inlet, outlet = (fractions(names, row, LIQUID)[0] for row in (rows[0], rows[-1]))
    assert outlet < inlet, "less methane stays dissolved at the outlet"
