"""View-models of ``app/viewmodels/`` against a fake ``Services``: no widgets, no engine.

Run: ``uv run pytest tests/test_ui_viewmodels.py``
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Signal  # noqa: E402

from marlim3_ui.app.viewmodels.simulation import (  # noqa: E402
    COLUMNS, JobIdRole, RunningRole, SimulationViewModel, StateRole, elapsed,
)
from marlim3_ui.core import study as st  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.jobs import Job, path_key  # noqa: E402


class FakeJobs:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.stopped: list[str] = []

    def active_inputs(self):
        return {path_key(Path(j.input)) for j in self.jobs.values() if j.state in ("pending", "running")}

    def active_for(self, path):
        return [j for j in self.jobs.values() if path_key(Path(j.input)) == path_key(path)
                and j.state in ("pending", "running")]

    def visible(self):
        return sorted((j for j in self.jobs.values() if not j.hidden), key=lambda j: j.id)

    def stop(self, job_id):
        self.stopped.append(job_id)

    def tail(self, _job_id, _channel):
        return ""


class FakeServices(QObject):
    batchChanged = Signal()
    jobsChanged = Signal(object)

    def __init__(self):
        super().__init__()
        self.jobs = FakeJobs()
        self.files: list[str] = []

    def batch(self):
        return list(self.files)

    def add_to_batch(self, files):
        new = [str(f) for f in files if Path(f).is_file() and str(f) not in self.files]
        self.files += new
        self.batchChanged.emit()
        return len(new)

    def remove_from_batch(self, f):
        self.files.remove(str(f))
        self.batchChanged.emit()


def _job(job_id, path, state, started="2026-12-05T10:00:00", finished=None):
    return Job(job_id, str(path), "/tmp/out", {"id": "a", "name": "A"}, state=state, startedAt=started,
               finishedAt=finished)


@pytest.fixture
def svc():
    return FakeServices()


@pytest.fixture
def cases(tmp_path):
    files = []
    for name in ("a.mr3", "b.mr3", "c.json"):
        (tmp_path / name).write_text('{"configuracaoInicial": {}}')
        files.append(tmp_path / name)
    (tmp_path / "notes.txt").write_text("")
    for other in ('{"nthread": 4, "tipoAP": 1}', '{"kind": "temperature"}', "[]", "{", '{"configuracaoInicial": 3}'):
        (tmp_path / f"other{len(other)}.json").write_text(other)  # JSON files that aren't models
    return files


def test_elapsed_formats_minutes_and_hours():
    done = _job("1", "/x.mr3", "completed", finished="2026-12-05T10:02:03")
    assert elapsed(done) == "2:03"
    running = _job("2", "/x.mr3", "running")
    assert elapsed(running, now=datetime(2026, 12, 5, 11, 2, 3)) == "1:02:03"
    assert elapsed(_job("3", "/x.mr3", "pending", started=None)) == ""
    assert elapsed(_job("4", "/x.mr3", "failed")) == ""  # ended without a finish time
    assert elapsed(_job("5", "/x.mr3", "completed", started="nonsense")) == ""


def test_case_buttons_follow_the_case_and_its_runs(svc, cases):
    vm = SimulationViewModel(svc)
    seen = []
    vm.changed.connect(lambda: seen.append(1))
    assert not vm.can_run_case() and not vm.can_stop_case()
    vm.set_case(f"  {cases[0]}  ")
    assert vm.can_run_case() and not vm.can_stop_case() and seen
    assert vm.case_path() == (cases[0], "")
    vm.set_case(str(cases[0].with_name("missing.mr3")))
    assert vm.case_path()[0] is None and vm.case_path()[1]
    vm.set_case(str(cases[0]))
    svc.jobs.jobs["j"] = _job("j", cases[0], "running")
    assert vm.can_stop_case()
    vm.stop_inputs([vm.case])
    assert svc.jobs.stopped == ["j"]


def test_batch_add_folders_typed_paths_and_remove(svc, cases, tmp_path):
    vm = SimulationViewModel(svc)
    assert not vm.can_run_batch()
    assert vm.add([tmp_path]) == (3, 3)  # the folder's models, not the text file
    assert vm.batch.rowCount() == 3 and vm.can_run_batch()
    assert vm.add([cases[0]]) == (0, 1)  # already there
    assert vm.add_typed_path(str(tmp_path / "notes.txt"))  # an error message
    vm.remove([cases[1]])
    assert [vm.batch.index(i).data() for i in range(vm.batch.rowCount())] == ["a.mr3", "c.json"]
    assert not vm.can_stop_batch()
    svc.jobs.jobs["j"] = _job("j", cases[2], "running")
    svc.jobsChanged.emit(None)
    assert vm.can_stop_batch()
    assert vm.batch.index(1).data(RunningRole) and not vm.batch.index(0).data(RunningRole)
    existing, missing = vm.batch_files()
    assert existing == [cases[0], cases[2]] and missing == []


def test_a_command_line_is_quoted_for_the_systems_shell(monkeypatch):
    from marlim3_ui.app.viewmodels import simulation

    job = _job("j", "x", "completed")
    job.engine = {"executable": "C:/m 3/Marlim3.exe"}
    job.args = ["-i", "caso 1.mr3"]
    monkeypatch.setattr(simulation, "IS_WINDOWS", True)
    assert simulation.job_command(job) == '"C:/m 3/Marlim3.exe" -i "caso 1.mr3"'
    monkeypatch.setattr(simulation, "IS_WINDOWS", False)
    assert simulation.job_command(job) == "'C:/m 3/Marlim3.exe' -i 'caso 1.mr3'"


def test_runs_are_filtered_and_carry_their_state(svc, cases):
    vm = SimulationViewModel(svc)
    for i, state in enumerate(("running", "failed", "completed")):
        svc.jobs.jobs[f"j{i}"] = _job(f"j{i}", cases[i], state, finished=None if state == "running"
                                      else "2026-12-05T10:00:05")
    svc.jobsChanged.emit(None)
    vm.runs.set_filter("all")
    assert vm.runs.rowCount() == 3 and vm.runs.columnCount() == len(COLUMNS)
    vm.runs.set_filter("runningOrFailed")
    ids = {vm.runs.index(r, 0).data(JobIdRole) for r in range(vm.runs.rowCount())}
    assert ids == {"j0", "j1"}
    vm.runs.set_filter("completed")
    assert vm.runs.rowCount() == 1
    row = vm.runs.index(0, COLUMNS.index("state"))
    icon, role, key = row.data(StateRole)
    assert icon and role and key
    assert vm.runs.index(0, COLUMNS.index("elapsed")).data() == "0:05"
    assert vm.runs.row_of("j2") == 0 and vm.runs.row_of("j0") == -1


def test_log_files_put_the_engine_log_first(tmp_path):
    for name in ("z.txt", "stderr.log", "simulacao.log", "data.csv"):
        (tmp_path / name).write_text("linha OK\noutra\n")
    job = Job("j", "/x.mr3", str(tmp_path), {"id": "a", "name": "A"})
    names = [p.name for p in SimulationViewModel.log_files(job)]
    assert names == ["simulacao.log", "stderr.log", "z.txt"]
    assert SimulationViewModel.log_text(tmp_path / "z.txt", "ok") == "linha OK"


# ---------------------------------------------------------------- generator


def test_generator_columns_resize_duplicate_and_remove():
    from marlim3_ui.app.viewmodels.generator import GeneratorViewModel

    vm = GeneratorViewModel()
    assert vm.resize(3) and len(vm.columns) == 3
    assert not vm.resize(2) and len(vm.columns) == 2
    vm.columns[0]["path"] = "/a"
    values = [["1", "2"], ["x", "y"]]
    assert vm.duplicate(0, values)
    assert [c["path"] for c in vm.columns] == ["/a", "/a", ""] and values[1] == ["1", "2"]
    vm.columns[1]["path"] = "/b"
    assert vm.columns[0]["path"] == "/a"  # a copy, not the same dict
    assert vm.remove(0, values) and len(vm.columns) == 2 and values == [["1", "2"], ["x", "y"]]
    vm.resize(1)
    assert not vm.remove(0, [[]])  # the last column stays


def test_generator_headers_paths_and_matching():
    from marlim3_ui.app.viewmodels.generator import GeneratorViewModel, pointers

    base = {"dutos": [{"nome": "A", "comprimento": 10}, {"nome": "B", "comprimento": 20}]}
    assert pointers(base)[:2] == ["/dutos", "/dutos/0"] and len(pointers(base, limit=3)) == 3
    vm = GeneratorViewModel()
    vm.resize(2)
    error, first = vm.set_path(0, "/dutos/0/comprimento", base)
    assert error == "" and first == "10"
    assert vm.set_path(0, "/dutos/0/comprimento", base) == ("", None)  # unchanged
    vm.set_relation(1, grouped=True)
    labels = vm.headers("mixed")
    assert labels[0][0].startswith("1. ") and labels[1][1] is True
    assert vm.headers("combination")[1][1] is False
    error, first = vm.search(1, "nome", '"B"', base)
    assert error == "" and vm.columns[1]["found"] == ["/dutos/1/nome"] and vm.columns[1]["path"] == "/dutos/1/nome"
    vm.keep(1, "/dutos/1/nome", False)
    assert vm.columns[1]["selected"] == set()
    vm.keep_all(1)
    assert vm.columns[1]["selected"] == {"/dutos/1/nome"}
    assert vm.search(1, "nome", '"B"', None)[0]  # no base: an error


@pytest.fixture
def field_units():
    us.set_current(us.UnitSystem(us.FIELD))
    yield
    us.set_current(us.UnitSystem())


UNITS = {"pressao": "kgf/cm2", "p2": "kgf/cm2", "temperatura": "degC", "vazLiq": "sm3/d", "vazGas": "sm3/d"}


def _generator_with_units():
    from marlim3_ui.app.viewmodels.generator import GeneratorViewModel

    base = {"a": {"pressao": 10, "nome": "08:30:00"}, "b": [{"p2": 10, "temperatura": 10, "lista": [1, 2]}],
            "vazLiq": 5, "vazGas": 5, "sep": {"pressao": [10, 20]}}
    return base, GeneratorViewModel(unit_of=lambda p: UNITS.get(us.key_of(p)))


def test_generator_cells_are_in_the_units_shown_and_the_study_in_the_engines(field_units):
    base, vm = _generator_with_units()
    assert vm.set_path(0, "/a/pressao", base) == ("", "142.233433075")
    assert vm.headers("combination") == [("1. pressao (psi)", False)]
    cells = ["142.233433075", "500", "10 bar", ""]  # the base's value, one typed, one with its own unit
    cfg = vm.config(base, None, "", "combination", "%b_%v1", [cells])
    column = cfg.columns[0]
    assert column.values == [10, pytest.approx(500 * 0.0703069579), pytest.approx(10.1971621298)]  # 10 to the digit
    assert column.shown == [142.233433075, 500, "10 bar"] and column.unit == "psi"
    plan, cases = vm.preview(cfg, base, "caso.mr3")
    assert [c.name for c in cases] == ["caso_142.233433075.mr3", "caso_500.mr3", "caso_10 bar.mr3"]  # as they read
    assert vm.case_text(plan, cases[1])[1] == "pressao=500 psi" and vm.case_text(plan, cases[2])[1] == "pressao=10 bar"
    with pytest.raises(st.StudyError, match=r"(?s)Coluna 1: linha 2: furlong .*psi"):
        vm.config(base, None, "", "combination", "", [["1", "3 furlong"]])
    assert "shown" not in json.dumps(st.config_to_json(cfg)) and "psi" not in json.dumps(st.config_to_json(cfg))


def test_generator_texts_follow_a_change_of_units_without_losing_digits():
    base, vm = _generator_with_units()
    vm.set_path(0, "/a/pressao", base)
    vm.resize(3)
    vm.set_path(1, "/a/nome", base)
    vm.set_path(2, "/sep/pressao", base)
    assert not vm.restate(lambda _col: pytest.fail("nothing changed: no need to read the cells"))
    cells = [["10", "35.7", "3 bar", "", "abc"], ["08:30:00", "2 m", "", "", ""], ["10, 20", "1, 2.5", "", "", ""]]
    try:
        for preset in (us.FIELD, us.SI, us.FIELD, us.ENGINE):
            us.set_current(us.UnitSystem(preset))
            for col, texts in vm.restate(cells.__getitem__).items():
                assert col != 1  # a name has no unit
                cells[col] = texts
            if preset == us.SI:
                assert vm.headers("combination")[0][0] == "1. pressao (bar)"
                assert cells[0][0] == "9.80665" and cells[2][0] == "9.80665, 19.6133" and cells[0][2] == "3 bar"
    finally:
        us.set_current(us.UnitSystem())
    assert cells == [["10", "35.7", "3 bar", "", "abc"], ["08:30:00", "2 m", "", "", ""], ["10, 20", "1, 2.5", "", "", ""]]


def test_generator_finds_values_as_they_read_and_keeps_the_engines(field_units):
    base, vm = _generator_with_units()
    vm.set_match(0, True)
    error, first = vm.search(0, "p", "142.233433075", base)  # 10 kgf/cm2, as the tables show it
    c = vm.columns[0]
    assert error == "" and first == "142.233433075" and c["found"] == ["/a/pressao", "/b/0/p2"]
    assert vm.headers("combination")[0][0] == "1. ≈pressao (psi)"
    cfg = vm.config(base, None, "", "combination", "", [["500"]])
    assert cfg.columns[0].match.value == 10 and st.plan(cfg, base, "x.mr3").targets == [["/a/pressao", "/b/0/p2"]]
    assert vm.search(0, "p", "10", base) == ("", None)  # nothing reads 10 psi
    # Targets of different quantities have no unit in common: the engine's values, and no unit in the header
    us.set_current(us.UnitSystem())
    vm.search(0, "vaz", "5", base)
    cells = ["7"]
    us.set_current(us.UnitSystem(us.FIELD))
    assert vm.restate(lambda _col: cells) == {} and vm.headers("combination")[0][0].endswith("pressao")
    vm.keep(0, "/vazGas", False)
    assert vm.restate(lambda _col: cells) == {0: [us.display_text(7, "sm3/d", "vazLiq")]}  # liquid alone: STB/d
    assert vm.columns[0]["value"] == us.display_text(5, "sm3/d", "vazLiq") != "5"


def test_generator_loads_a_study_in_the_units_shown_and_gives_it_back(field_units):
    base, vm = _generator_with_units()
    cfg = st.StudyConfig("", "grouped", "", [
        st.StudyColumn("/a/pressao", [10, 33.3]), st.StudyColumn("/sep/pressao", [[1, 2], [3]], "grouped"),
        st.StudyColumn("/b/0/p2", [1.5, 2], "grouped", st.Match("p2", 10), ["/b/0/p2"]),
        st.StudyColumn("/a/nome", ["x", "y"], "grouped")])
    values = vm.load(cfg)
    assert values[0] == ["142.233433075", "473.637332139"] and values[3] == ["x", "y"]
    assert vm.columns[2]["value"] == "142.233433075"
    again = vm.config(base, None, "", "grouped", "", values)
    assert st.config_to_json(again) == st.config_to_json(cfg)


def test_generator_series_typed_in_a_cell(field_units):
    from marlim3_ui.core import ap_input as ap

    base, vm = _generator_with_units()
    vm.set_path(0, "/a/pressao", base)
    assert vm.series(0, "100:300:100", base) == ["100", "200", "300"]
    assert vm.series(0, "1::100::10 bar", base) == ["1 bar", "10 bar", "100 bar"]
    assert vm.series(0, "10, 20", base) is None and vm.series(0, "12", base) is None
    vm.set_path(0, "/a/nome", base)
    assert vm.series(0, "08:30:10", base) is None  # a text
    vm.set_path(0, "/sep/pressao", base)
    assert vm.series(0, "5, 10:30:10", base) == ["5, 10, 20, 30"]  # a list: one cell
    assert vm.config(base, None, "", "combination", "", [["5, 10, 20, 30"]]).columns[0].values == [
        [pytest.approx(p * 0.0703069579) for p in (5, 10, 20, 30)]]
    with pytest.raises(us.UnitError):
        vm.series(0, "10:30:10 m", base)
    vm.set_path(0, "/a/pressao", base)
    with pytest.raises(ap.SeriesError):
        vm.series(0, "10:30:-1", base)


# ---------------------------------------------------------------- preferences


def test_preferences_rules(tmp_path):
    from marlim3_ui.app.viewmodels import preferences as vm
    from marlim3_ui.core.settings import Engine, Settings

    s = vm.normalized(Settings(engines=[Engine("a", "A", "/x", enabled=False), Engine("b", "B", "/y")]))
    assert [e.default for e in s.engines] == [False, True]  # the first enabled one
    first = vm.new_engine("", "", [])
    assert first.default and not vm.new_engine("", "", [first]).default
    named = vm.with_ids(Settings(engines=[Engine("motor", "Motor Açaí", "/x"), Engine("keep", "K", "/y")]),
                        saved={"keep"})
    assert [e.id for e in named.engines] == ["motor-acai", "keep"]
    assert vm.engine_hint("", False) == "" and vm.engine_hint("/nada", True) == ""  # WSL: Testar motor checks
    assert vm.engine_hint(str(tmp_path / "nada"), False)
    assert vm.engine_hint(str(tmp_path), False)
