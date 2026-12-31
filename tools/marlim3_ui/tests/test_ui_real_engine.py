"""Demo models run by the real engine, started as the interface does, and read back by its reader: the results are
those of ``reference/``.

Skipped unless ``MARLIM3_TEST_ENGINE`` is the path of an engine built from this repository::

    MARLIM3_TEST_ENGINE=../../build/Marlim3 uv run pytest tests/test_ui_real_engine.py
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np
import pytest

from marlim3_ui.core import dat, jobs, restart, results, templates
from marlim3_ui.core.settings import Engine
from marlim3_ui.resources import repo_demos_dir, ui_demos_dir

ENGINE = os.environ.get("MARLIM3_TEST_ENGINE", "")
pytestmark = pytest.mark.skipif(not ENGINE, reason="MARLIM3_TEST_ENGINE is not set")

# quick ones, steady state: production; one with the friction of a smooth pipe; injection with a service line
DEMOS = ("simplifiedProduction/producaoSimplificado", "smoothPipeFriction/atritoTuboLiso",
         "injec-Liq-ResidenceTime/injec-Liq-TempoResidencia")
LIMIT = 300  # seconds
QUANTITIES = ("Pressao", "Temperatura")


def _engine() -> Engine:
    return Engine("built", "built", str(Path(ENGINE).resolve()), default=True)


def _reference(path: Path, quantity: str) -> list[float]:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    name = next(k for k in rows[0] if k.startswith(quantity))
    return [float(r[name]) for r in rows]


def _run(path: Path, storage: Path) -> jobs.Job:
    service = jobs.JobService(storage)
    plan = service.plan(path, _engine(), "")
    assert plan.ok, plan.errors
    job = service.start(plan, replace_confirmed=False)
    end = time.monotonic() + LIMIT
    while service.jobs[job.id].state not in results.TERMINAL:
        assert time.monotonic() < end, "the run did not end"
        time.sleep(0.1)
    return service.jobs[job.id]


def test_the_engine_answers():
    check = jobs.check_engine(_engine())
    assert check.ok and check.version, check.message


@pytest.mark.parametrize("demo", DEMOS)
def test_a_demo_gives_the_reference_results(demo, tmp_path):
    folder, name = demo.split("/")
    case = tmp_path / "case"
    case.mkdir()
    for f in (repo_demos_dir() / folder).iterdir():
        if f.is_file():
            shutil.copy2(f, case)
    job = _run(case / f"{name}.mr3", tmp_path / "storage")
    assert job.state == "completed", job.error

    compared = 0
    for file, table in (("PERFISP-0.dat", "productionProfile.csv"), ("PERFISG-0.dat", "serviceProfile.csv")):
        reference = repo_demos_dir() / folder / "reference" / table
        if not reference.is_file():
            continue
        found = dat.read(Path(job.output) / file)
        for quantity in QUANTITIES:
            column = found.column_index(lambda c, q=quantity: c.startswith(q))
            values = [row[column] for row in found.rows]
            assert values == pytest.approx(_reference(reference, quantity), rel=1e-5), (file, quantity)
            compared += len(values)
    assert compared


def test_the_demo_network_runs(tmp_path):
    """The interface's own demo of a network: every branch solved, joined at one pressure, with the wells' liquid in
    the line; its positions on the diagram do not bother the engine."""
    from marlim3_ui.core import network

    case = tmp_path / "case"
    shutil.copytree(ui_demos_dir() / "gatheringNetwork", case)
    path = case / "rede-coleta.mr3"
    model = json.loads(path.read_text(encoding="utf-8"))
    ((pointer, places),) = network.move(model, network.read(model), {0: (0.0, 3.0)})
    model[pointer.strip("/")] = places
    path.write_text(json.dumps(model), encoding="utf-8")
    job = _run(path, tmp_path / "storage")
    assert job.state == "completed", job.error
    run = network.read_run(Path(job.output), path)
    assert run is not None and not run.dropped and not run.unsolved and not run.stale
    one, two, line = (run.branches[f] for f in ("poco-1.mr3", "poco-2.mr3", "tieback.mr3"))
    assert one.oil + two.oil == pytest.approx(line.oil, rel=0.01)
    assert one.outlet_pressure == pytest.approx(line.inlet_pressure, rel=0.01)
    assert two.outlet_pressure == pytest.approx(line.inlet_pressure, rel=0.01)


@pytest.mark.parametrize("kind", ["well", "line", "network"])
def test_a_new_model_runs(kind, tmp_path):
    from marlim3_ui.core import templates

    job = _run(templates.create(kind, {}, tmp_path, "new"), tmp_path / "storage")
    assert job.state == "completed", job.error


@pytest.mark.parametrize("key", ["ipr", "fonteLiquido", "fonteGas", "fonteMassa", "bcs", "bombaVolumetrica",
                                 "deltaPressao", "valvula", "master1", "chokeSup", "separador", "pig"])
def test_the_engine_takes_equipment_added_with_a_form(key, tmp_path):
    from marlim3_ui.core import equipment_forms as ef
    from marlim3_ui.core import geometry, templates

    model = templates.line({}) if key.startswith("fonte") else templates.well({})
    kind, line = ef.BY_KEY[key], geometry.build_line(model, geometry.PRODUCTION)
    if not kind.several or key == "ipr":
        model.pop(key, None)
    values = ef.defaults(kind, model, line, 500.0)
    rows = [[0, *(c.default for c in kind.columns(values))]] if kind.schedule else []
    parent, name, value, _pointer = ef.insertion(kind, model, ef.build(kind, model, values, rows, kind.curve_rows))
    if name is None:
        model[parent.strip("/")].append(value)
    else:
        model[name] = value
    job = _run(templates.write_new(tmp_path / "case.mr3", model), tmp_path / "storage")
    assert job.state == "completed", job.error


def test_a_run_that_goes_on_from_a_state_is_the_one_that_never_stopped(tmp_path):
    """The pressure of the separator changes before and after the state: its schedule moves too."""
    model = templates.well({})
    model["configuracaoInicial"]["transiente"] = True
    model["tempo"] = {"tempoFinal": 1200, "tempos": [0, 1200], "dtmax": [2, 2], "gravaMomento": [600]}
    model["separador"] = {"ativo": True, "tempo": [0, 300, 310, 800, 900], "pressao": [20, 20, 25, 25, 15]}
    model["tendP"] = [{"ativo": True, "comprimentoMedido": at, "dt": 10, "pressao": True, "temperatura": True,
                       "holdup": True} for at in (100, 1500, 3000)]
    whole = templates.write_new(tmp_path / "well.mr3", model)
    job = _run(whole, tmp_path / "storage")
    assert job.state == "completed", job.error
    state = next(s for p in restart.states_in(Path(job.output)) if (s := restart.read_state(p)).time >= 600 and s.time < 700)
    assert not state.pig and state.cells == restart.cells_of(model)
    copy = tmp_path / "after.snp"
    restart.save_state(state, copy, state.time)
    after = templates.write_new(tmp_path / "after.mr3", restart.continuation(model, state.time, 600, copy.name).model)
    going_on = _run(after, tmp_path / "storage")
    assert going_on.state == "completed", going_on.error

    def ends(folder: str) -> list[list[float]]:
        files = sorted(Path(folder).glob("TENDP-*.dat"))
        assert files
        return [[float(v) for v in dat.read(f).rows[-1][1:] if v is not None] for f in files]

    for a, b in zip(ends(job.output), ends(going_on.output), strict=True):
        assert b == pytest.approx(a, rel=2e-3, abs=1e-6)


def test_a_shutdown_cools_down(tmp_path):
    """The choke closes in the model the interface makes, with the profiles it asks for."""
    from marlim3_ui.core import cooldown, templates
    from marlim3_ui.core import results_service as rs

    model = templates.line({"liquidRate": 1800, "bsw": 0.3, "gor": 120, "flowlineLength": 3000, "outletPressure": 20})
    start, end = 1260.0, 5400.0
    model["configuracaoInicial"]["transiente"] = True
    model["tempo"] = {"tempoFinal": end, "tempos": [0, 1140, 2400], "dtmax": [10, 1, 15]}
    source = model["fonteLiquido"][0]
    rate, hot = source["vazaoLiquido"][0], source["temperatura"][0]
    source.update(tempo=[0, 1200, start, end], temperatura=[hot] * 4, beta=[0] * 4, vazaoLiquido=[rate, rate, 0, 0])
    model["chokeSup"] = {"coeficienteDescarga": 0.84, "modelo": 0, "curvaCV": 0, "tempo": [0, 1200, start, end],
                         "abertura": [1, 1, 0, 0]}
    (closing,) = cooldown.closings(model)
    assert (closing.key, closing.start, closing.end) == ("chokeSup", start, None)
    for pointer, value in cooldown.profile_changes(model, closing.start):
        *_, parent, key = pointer.split("/")
        (model[parent] if parent else model)[key] = value
    job = _run(templates.write_new(tmp_path / "case.mr3", model), tmp_path / "storage")
    assert job.state == "completed", job.error
    found = rs.ResultSet()
    (case,), store = found.add_folder(Path(job.output)), rs.ProfileStore()
    profiles = store.profiles(case, "production")
    h = cooldown.history(profiles.times, lambda t: store.get(case, profiles.where[t], t))
    assert not h.dry_oil and not h.left_out and np.sum(h.times > start) >= cooldown.AT_LEAST - 1
    at = np.searchsorted(h.times, start)
    section = len(h.length) // 2  # in the middle of the flowline: full of liquid, and it cools
    assert h.temperature[-1, section] < h.temperature[at, section] - 1
    warm = float(h.temperature[-1, section]) + 0.5
    envelope = [(0.0, 0.0), (warm, 0.1), (warm + 1e-4, 500.0)]  # the same temperature at every pressure of the line
    c = cooldown.work_out(h, envelope, closing.start)
    assert c.first is not None and 0 <= c.first.after < c.until
