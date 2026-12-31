"""Networks: their structure, their checks, the edits, the results by branch and the view of the document."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import dat, demos, jobs, results, schema, templates, tplppl
from marlim3_ui.core import network as nw
from marlim3_ui.core import results_service as rs
from marlim3_ui.core.settings import Engine
from marlim3_ui.resources import ui_demos_dir

DEMO = ui_demos_dir() / "gatheringNetwork"
HEAD = ("Comprimento (m) Fronteira F; Comprimento (m) Centro Volume C; Tempo (s) ; Pressao (kgf/cm2) C; "
        "Temperatura (C) C; Vazao volumetrica standard de oleo morto (Sm3/d) F; "
        "Vazao volumetrica standard de oleo morto + agua (Sm3/d) F; "
        "Vazao volumetrica standard de gas livre + dissolvido (Sm3/d) F;")


@pytest.fixture
def demo(tmp_path) -> Path:
    folder = tmp_path / "net"
    shutil.copytree(DEMO, folder)
    return folder / "rede-coleta.mr3"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def applied(model: dict, changes: nw.Changes) -> dict:
    """``model`` with the values of ``changes``, as ``DocumentController.set_values`` leaves it."""
    out = json.loads(json.dumps(model))
    for pointer, value in changes:
        *way, last = pointer.strip("/").split("/")
        at = out
        for key in way:
            at = at[int(key)] if isinstance(at, list) else at[key]
        if isinstance(at, list):
            at[int(last)] = value
        else:
            at[last] = value
    return out


def star(*names: str, into: int = -1) -> dict:
    """Branches that all flow into one of them, the last by default."""
    last = into % len(names)
    return templates.network(list(names), [[] if i == last else [last] for i in range(len(names))])


def profile(path: Path, model: Path, oil: float, water: float, pressures: tuple[float, float]) -> None:
    rows = [(0, 50, pressures[0], 90, 0), (100, 150, sum(pressures) / 2, 80, 1), (200, 250, pressures[1], 70, 1),
            (300, 350, pressures[1], 60, 3)]  # the last flow rates are the collector's: never to be shown
    lines = [f"{f};{c};0;{p};{t};{oil * k};{(oil + water) * k};{100 * oil * k};" for f, c, p, t, k in rows]
    path.write_text("\n".join([f"# arquivo = {model}", HEAD, *lines]) + "\n", encoding="utf-8")


@pytest.fixture
def ran(demo) -> Path:
    """The results of a run of the demo: the engine numbers the branches its own way, and drops well 2."""
    folder = demo.with_suffix("")
    folder.mkdir()
    write(folder / "RedeInterna-0.json", {"Arquivos": ["poco-1.mr3", "tieback.mr3"], "Conexao": [
        {"coletores": [1], "afluentes": []}, {"coletores": [], "afluentes": [0]}]})
    profile(folder / "Tramo0-R-0-PERFISP-0.dat", demo.parent / "poco-1.mr3", 1000, 100, (208, 65))
    profile(folder / "Tramo1-R-0-PERFISP-0.dat", demo.parent / "tieback.mr3", 1000, 100, (65, 16))
    profile(folder / "PERFISP-0.dat", demo.parent / "tieback.mr3", 1, 1, (1, 1))  # the engine's stray copy
    write(folder / "simulacao.log", {"resultadoSimulacao": {"arquivo": "rede-coleta.mr3", "status": "parcial", "logs": [
        {"log": "AVISO", "codigo": "1008", "descricao": "FALHA do tramo, desligado da rede:dificuldade",
         "propriedade": "tramo", "causa": "poco-2.mr3", "linha": 0}]}})
    return folder


# ---------------------------------------------------------------- the demo and the templates


def test_the_demo_is_a_sound_network(demo):
    model = read(demo)
    assert nw.is_network(model) and not nw.is_network(read(demo.parent / "poco-1.mr3"))
    net, infos = nw.read(model), nw.infos(model, demo.parent)
    assert [b.name for b in net.branches] == ["poco-1", "poco-2", "tieback"]
    assert net.links == [(0, 2), (1, 2)] and net.outlets == [2]
    assert [infos[i].kind for i in range(3)] == ["well", "well", "line"]
    assert nw.check(model, infos) == []
    assert round(infos[0].diameter / 0.0254, 2) == 6 and round(infos[2].diameter / 0.0254, 2) == 8
    for path in demo.parent.iterdir():
        value = read(path)
        assert schema.for_document(value).validate(value) == [], path.name


def test_the_demo_is_listed_as_one_model(monkeypatch):
    monkeypatch.delenv(demos.ENV_DIR, raising=False)
    assert demos.list_demos()[0] == ("gatheringNetwork", [DEMO / "rede-coleta.mr3"])


@pytest.mark.parametrize("kind", templates.KINDS)
def test_templates_follow_the_schema(kind):
    values = templates.defaults(kind)
    assert templates.wrong(kind, values) is None
    models = ([templates.well(values)] if kind == templates.WELL else [templates.line(values)] if kind == templates.LINE
              else [m for _name, m in templates.gathering({**values, "wells": 5})[0]])
    for model in models:
        assert schema.for_language("pt").validate(model) == []


def test_a_template_refuses_values_out_of_range():
    values = templates.defaults(templates.WELL)
    assert templates.wrong(templates.WELL, {**values, "bsw": 1.2}) == "bsw"
    assert templates.wrong(templates.WELL, {**values, "reservoirDepth": 900}) == "reservoirDepth"  # over the seabed


def test_every_well_of_a_template_ends_where_the_line_starts():
    branches, to = templates.gathering({"wells": 6})
    infos = [nw.describe(model) for _name, model in branches]
    assert {i.end for i in infos[:-1]} == {infos[-1].start}
    assert len({i.start for i in infos[:-1]}) == 6  # no well over another
    assert to == [[6]] * 6 + [[]]


# ---------------------------------------------------------------- what is wrong


def messages(model: dict) -> list[str]:
    return [i.message for i in nw.structure(model)]


def test_the_structure_is_checked():
    assert messages(star("a.mr3", "b.mr3")) == []
    assert len(messages({"Arquivos": [], "Conexao": []})) == 1
    ring = templates.network(["a.mr3", "b.mr3", "c.mr3"], [[1], [2], [0]])
    assert any("a → b → c → a" in m for m in messages(ring))
    lost = star("a.mr3", "b.mr3")
    lost["Conexao"][1]["afluentes"] = []
    assert len(messages(lost)) == 1 and nw.read(lost).links == [(0, 1)]  # shown all the same
    lost["Conexao"][0]["coletores"] = [7]
    assert "7" in messages(lost)[0]
    short = star("a.mr3", "b.mr3")
    short["Conexao"].pop()
    assert messages(short)


def test_branches_that_do_not_meet_or_that_nothing_feeds(demo):
    moved = read(demo.parent / "poco-1.mr3")
    moved["dutosProducao"][1]["xCoor"] = 40.0
    write(demo.parent / "poco-1.mr3", moved)
    model = read(demo)
    found = nw.check(model, nw.infos(model, demo.parent))
    assert [i.pointer for i in found] == ["/Arquivos/0"] and found[0].severity == "warning" and "40" in found[0].message
    alone = applied(model, nw.remove(model, [0, 1]))
    assert ["tieback" in i.message for i in nw.check(alone, nw.infos(alone, demo.parent))] == [True]


# ---------------------------------------------------------------- the edits


def test_connecting_keeps_both_sides():
    model = templates.network(["a.mr3", "b.mr3", "c.mr3"], [[], [], []])
    joined = applied(model, nw.connect(model, 0, 2))
    assert joined["Conexao"][0]["coletores"] == [2] and joined["Conexao"][2]["afluentes"] == [0]
    assert nw.refusal(joined, 2, 0) and nw.refusal(joined, 0, 2) and nw.refusal(joined, 1, 1)
    assert not nw.refusal(joined, 1, 0)
    assert applied(joined, nw.disconnect(joined, 0, 2)) == model


def test_removing_a_branch_renumbers_the_others():
    model = templates.network(["a.mr3", "b.mr3", "c.mr3", "d.mr3"], [[2], [2], [3], []])
    left = applied(model, nw.remove(model, [0]))
    assert left["Arquivos"] == ["b.mr3", "c.mr3", "d.mr3"]
    assert nw.read(left).links == [(0, 1), (1, 2)] and nw.structure(left) == []
    apart = applied(model, nw.remove(model, [2]))
    assert nw.read(apart).links == [] and nw.structure(apart) == []


def test_adding_and_duplicating(tmp_path):
    model = star("a.mr3", "b.mr3")
    more = applied(model, nw.add(model, ["c.mr3", "d.mr3"], into=1))
    assert nw.read(more).links == [(0, 1), (2, 1), (3, 1)] and nw.structure(more) == []
    twin = applied(model, nw.duplicate(model, 0, "a2.mr3"))
    assert nw.read(twin).links == [(0, 1), (2, 1)] and nw.structure(twin) == []
    (tmp_path / "poco-1.mr3").write_text("{}")
    (tmp_path / "poco-2.mr3").write_text("{}")
    assert nw.copy_beside(tmp_path / "poco-1.mr3").name == "poco-3.mr3"


def test_a_blocked_collector_goes_with_its_connection():
    model = templates.network(["a.mr3", "b.mr3", "c.mr3"], [[1, 2], [], []])
    model = applied(model, nw.set_option(model, 0, "bloqueio", 1))
    assert nw.read(model).branches[0].blocked == 1 and nw.structure(model) == []
    assert "bloqueio" not in applied(model, nw.disconnect(model, 0, 1))["Conexao"][0]


def test_the_diagram_has_no_two_branches_in_a_place():
    for to in ([[4], [4], [5], [5], [6], [6], []], [[1], [2], [0]], [[1, 2], [3], [3], []], [[], [], []]):
        places = nw.arrange(nw.read(templates.network([f"{i}.mr3" for i in range(len(to))], to)))
        assert len(set(places)) == len(to)
    tree = nw.arrange(nw.read(star("a.mr3", "b.mr3", "c.mr3")))
    assert tree == [(0, 0), (0, 1), (1, 0.5)]


def test_a_branch_moved_by_hand_stays_there():
    model = star("a.mr3", "b.mr3", "c.mr3")
    moved = applied(model, nw.move(model, nw.read(model), {0: (3.0, 2.0)}))
    assert nw.positions(moved, nw.read(moved))[0] == (3.0, 2.0)
    named = applied(moved, nw.replace_file(moved, 0, "z.mr3"))
    assert nw.positions(named, nw.read(named))[0] == (3.0, 2.0)
    back = applied(named, nw.rearrange(named))
    assert nw.positions(back, nw.read(back)) == nw.arrange(nw.read(back))


# ---------------------------------------------------------------- running and reading back


def test_a_network_runs_as_one_and_takes_its_branches(demo, tmp_path):
    engine = tmp_path / "Marlim3"
    engine.write_text("#!/bin/sh\n")
    engine.chmod(0o755)
    service = jobs.JobService(tmp_path / "storage")
    plan = service.plan(demo, Engine("e", "e", str(engine), default=True), "", schema.for_document(read(demo)))
    assert plan.case is not None and plan.case.system == "REDE"
    assert [d.source.name for d in plan.case.dependencies] == ["poco-1.mr3", "poco-2.mr3", "tieback.mr3"]
    write(demo, templates.network(["poco-1.mr3", "tieback.mr3"], [[1], [0]]))
    refused = service.plan(demo, Engine("e", "e", str(engine), default=True), "")
    assert not refused.ok and "poco-1 → tieback" in " ".join(refused.errors)


def test_each_branch_is_a_case(ran):
    found = rs.ResultSet()
    cases = found.add_folder(ran)
    assert [c.branch for c in cases] == ["poco-1", "tieback"] and [c.joined for c in cases] == [True, False]
    assert [c.model.name for c in cases] == ["poco-1.mr3", "tieback.mr3"]
    assert list(rs.case_names(cases).values()) == ["poco-1", "tieback"]
    assert all(len(c.files) == 1 for c in cases)  # the copy without a branch is nobody's
    found.refresh()
    assert len(found.cases) == 2
    again = rs.ResultSet()
    again.add_files([ran / "Tramo1-R-0-PERFISP-0.dat"])
    assert [c.branch for c in again.cases] == ["tieback"]


def test_the_results_of_a_run_by_branch(ran, demo):
    run = nw.read_run(ran, demo)
    assert run is not None and run.dropped == {"poco-2.mr3": "dificuldade"} and not run.unsolved
    well = run.branches["poco-1.mr3"]
    assert (well.oil, round(well.water, 6), well.gas) == (1000, 100, 100000)
    assert (well.inlet_pressure, well.outlet_pressure) == (208, 65)
    (ran / nw.REPORT).write_text("0 ; Falha na Convergência ;", encoding="utf-8")
    assert nw.read_run(ran, demo).unsolved
    assert nw.read_run(ran.parent, demo) is None


def test_a_changed_branch_makes_the_results_old(ran, demo):
    from marlim3_ui.core.jobs import sha256_file

    branch = demo.parent / "poco-1.mr3"
    write(ran / results.MANIFEST_FILE, {"input": str(demo), "inputHash": sha256_file(demo), "dependencies": [
        {"source": str(branch.resolve()), "digest": sha256_file(branch)}]})
    assert not nw.read_run(ran, demo).stale
    write(branch, {**read(branch), "sistema": "MULTIFASICO "})
    assert nw.read_run(ran, demo).stale


def test_the_names_of_a_branch_s_files():
    ident = dat.classify("Tramo12-R-3-TENDP-4.dat")
    assert ident is not None and ident.branch == (3, 12) and (ident.kind, ident.line) == ("trend", "production")
    assert dat.classify("TENDP-4.dat").branch is None


def test_tpl_ppl_of_every_branch(ran):
    folders = tplppl._of_each_branch(ran, ran.parent / "x") if (ran.parent / "x").mkdir() is None else []
    assert [sorted(f.name for f in d.iterdir()) for d in folders] == [["PERFISP-0.dat"]] * 2


# ---------------------------------------------------------------- the interface


@pytest.fixture
def window(qtbot, tmp_path):
    from PySide6.QtCore import QSettings

    from marlim3_ui.ui.main_window import MainWindow

    w = MainWindow(QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))
    w.resize(1400, 900)
    w.show()
    yield w
    for t in w.documents.all_tabs():
        t.docs.doc = None
    w.close()
    w.deleteLater()


def test_a_network_opens_in_its_own_views(window, demo):
    tab = window.open_path(demo)
    assert tab.current_view() == "network" and tab.kind.views == ("network", "table", "text")
    assert tab.docs.schema.source.name == "network.pt.json"
    assert not tab.timeline.isVisible()
    view = tab.network
    assert len(view.diagram.items_) == 3 and view.table.rowCount() == 3
    view.select([2])
    assert view.branch.name.text() == "tieback" and view.table.selected() == [2]
    view.open_index(0)
    branch = window.current_tab()
    assert branch.path.name == "poco-1.mr3" and branch.current_view() == "overview" and branch.timeline.isVisible()
    assert "network" not in branch.kind.views


def test_editing_in_the_diagram(window, demo, monkeypatch):
    from marlim3_ui.ui.edit import network_view

    tab = window.open_path(demo)
    view = tab.network
    told = []
    tab.docs.error.connect(told.append)
    view.diagram.connected.emit(2, 0)  # the flow would come back
    assert told and nw.read(tab.docs.model).links == [(0, 2), (1, 2)]
    view.diagram.select((1, 2))
    view.actions_.remove()
    assert nw.read(tab.docs.model).links == [(0, 2)]
    view.diagram.connected.emit(1, 2)
    view.select([2])
    monkeypatch.setattr(network_view, "pick_files", lambda *_a, **_k: ["other.mr3"])
    view.actions_.add_files()
    assert nw.read(tab.docs.model).links == [(0, 2), (1, 2), (3, 2)] and view.selected() == [3]
    assert view.diagram.items_[3].card.state == "missing"
    view.actions_.remove()
    view.diagram.moved.emit({0: (0.0, 3.0)})
    assert nw.positions(tab.docs.model, view.net)[0] == (0.0, 3.0)
    for _ in range(5):
        tab.docs.undo()
    assert tab.docs.doc.text == demo.read_text(encoding="utf-8")


def test_a_run_shows_on_the_diagram(window, demo, ran, qtbot):
    tab = window.open_path(demo)
    view = tab.network
    qtbot.waitUntil(lambda: view.state.run is not None, timeout=5000)
    qtbot.waitUntil(lambda: view.diagram.items_[1].card.state == "dropped", timeout=5000)
    assert "1000" in view.diagram.items_[0].card.lines[0]
    assert "poco-2" in view.status.text()


def test_an_english_network_is_converted(window, tmp_path):
    from marlim3_ui.core import translation
    from marlim3_ui.ui.problems import problems

    shutil.copytree(DEMO, tmp_path / "en")
    path = tmp_path / "en" / "rede-coleta.mr3"
    write(path, translation.to_en(read(path)))
    tab = window.open_path(path)
    view = tab.network
    assert view.english_row.isVisible() and [i.severity for i in problems(tab.docs)] == ["error"]
    view.convert_btn.click()
    assert tab.docs.value == read(DEMO / "rede-coleta.mr3") and not view.english_row.isVisible()
    assert problems(tab.docs) == []


def test_a_document_becomes_a_network_and_back(window, demo):
    tab = window.open_path(demo.parent / "tieback.mr3")
    line, net = tab.docs.doc.text, demo.read_text(encoding="utf-8")
    tab.docs.set_document_text(net)
    assert tab.current_view() == "network"
    tab.show_view("ducts")  # not a view of a network
    assert tab.current_view() == "network"
    tab.docs.set_document_text(line)
    assert tab.current_view() == "overview" and tab.timeline.isVisible()


def test_a_new_branch_meets_the_one_it_goes_with(window, demo, monkeypatch):
    from marlim3_ui.ui.edit import network_view

    def answer(kind):
        def fake(dialog):
            dialog.choose(kind)
            assert not dialog.fields["waterDepth"].isEnabled()  # given by the branch it meets
            dialog.accept()
            return dialog.created is not None
        monkeypatch.setattr(network_view.NewModelDialog, "exec", fake)

    tab = window.open_path(demo)
    view = tab.network
    view.select([2])
    answer(templates.WELL)
    view.actions_.add_new()
    assert nw.read(tab.docs.model).links == [(0, 2), (1, 2), (3, 2)]
    view.select([3])
    answer(templates.LINE)
    view.actions_.add_new()
    assert nw.read(tab.docs.model).links == [(0, 2), (1, 2), (3, 2), (3, 4)]
    infos = nw.infos(tab.docs.model, demo.parent)
    well = [i for i in nw.check(tab.docs.model, infos) if "3" in i.pointer]
    assert infos[3].end == infos[2].start and infos[4].start == infos[3].end and not well
    assert infos[2].end[1] > 0  # at the platform: no line starts there
    view.select([2])
    monkeypatch.setattr(network_view.NewModelDialog, "exec", lambda d: d.choose(templates.LINE) or d.accept() or 1)
    view.actions_.add_new()
    assert len(nw.read(tab.docs.model).branches) == 6 and not nw.read(tab.docs.model).branches[2].to


def test_a_branch_saved_in_its_tab_makes_the_results_old_at_once(window, demo, ran, qtbot):
    from marlim3_ui.core.jobs import sha256_file

    files = [demo.parent / f"{n}.mr3" for n in ("poco-1", "poco-2", "tieback")]
    write(ran / results.MANIFEST_FILE, {"input": str(demo), "inputHash": sha256_file(demo), "dependencies": [
        {"source": str(f.resolve()), "digest": sha256_file(f)} for f in files]})
    tab = window.open_path(demo)
    qtbot.waitUntil(lambda: tab.network.state.run is not None, timeout=5000)
    assert not tab.network.state.run.stale
    tab.network.open_index(0)
    branch = window.current_tab()
    assert branch.docs.set_values([("/ipr/0/ip", [10])]) and branch.save()
    window.focus_tab(tab)
    qtbot.waitUntil(lambda: tab.network.state.run.stale, timeout=1000)  # before the next look at the disk


def test_a_run_saves_the_branches_open_too(window, demo, monkeypatch):
    from marlim3_ui.ui import launcher

    window.open_path(demo)
    branch = window.open_path(demo.parent / "poco-1.mr3")
    other = window.open_path(DEMO / "poco-1.mr3")
    assert branch.docs.set_values([("/ipr/0/ip", [10])]) and other.docs.set_values([("/ipr/0/ip", [11])])
    asked = []
    monkeypatch.setattr(launcher, "_save_first", lambda _w, name: asked.append(name) or True)
    assert launcher._save_dirty(window, [demo])
    assert asked == ["poco-1.mr3"] and not branch.is_dirty_now() and other.is_dirty_now()
