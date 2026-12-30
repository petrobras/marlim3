"""Biblioteca's rules (``core/library.py``): profile files, Y per duct, merged positions, files on disk."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from marlim3_ui.core import library as lib
from marlim3_ui.core import translation

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "simplifiedProduction.mr3"
SEA = lib.Profile("temperature", "Mar", [0, -500, -1000, -2000], [25, 10, 4, 4])


@pytest.fixture
def model():
    return translation.to_pt(json.loads(DEMO.read_text(encoding="utf-8")))


def test_profile_interpolates_and_holds_the_ends():
    assert SEA.at(-250) == 17.5 and SEA.at(100) == 25 and SEA.at(-5000) == 4
    assert lib.Profile("velocity", "", [0, 0, 1], [1, 2, 3]).points() == [(0.0, 2.0), (1.0, 3.0)]


def test_profiles_saved_and_listed_in_the_library(tmp_path):
    path = lib.save_profile(tmp_path, lib.Profile("temperature", "Bacia: verão", [0, -100], [25, 20]))
    assert path.parent == tmp_path / "temperatura" and path.name == "Bacia_ verão.json"
    assert lib.profile_files(tmp_path, "temperature") == [path] and lib.profile_files(tmp_path, "velocity") == []
    back = lib.load_profile(path)
    assert back.name == "Bacia: verão" and back.y == [0, -100]  # the rows' order is kept
    assert back.points() == [(-100.0, 20.0), (0.0, 25.0)]


def test_a_hole_in_a_profile_takes_its_pair_along(tmp_path):
    path = lib.save_profile(tmp_path, lib.Profile("temperature", "Mar", [0, -100, -200], [25, 20, 10]))
    path.write_text(path.read_text().replace("-100.0", "null"))
    back = lib.load_profile(path)
    assert back.points() == [(-200.0, 10.0), (0.0, 25.0)]  # -200 had 20, the value of the row before
    assert [p.name for p in path.parent.iterdir()] == ["Mar.json"]


def test_y_follows_xy_mode_or_the_surface(model):
    assert lib.default_reference(model) == lib.MODEL  # the demo uses XY
    riser = {p.label: p for p in lib.plan(model, SEA, lib.SURFACE)}["Riser"]
    assert (riser.y_start, riser.y_end) == (-1000, 0) and riser.positions == [0, 0.5, 1] and riser.values == [4, 10, 25]
    model["configuracaoInicial"]["modoXY"] = False
    assert lib.default_reference(model) == lib.SURFACE


def test_positions_merge_and_other_series_are_kept(model):
    plans = lib.plan(model, SEA, lib.SURFACE)
    found = dict(lib.changes(model, plans, "tempExterna"))
    ci = "/dutosServico/0/condicoesIniciais"
    assert found[ci + "/compInter"] == [0, 0.5, 1]
    assert found[ci + "/velExterna"] == [1, 0.55, 0.1]  # re-interpolated, unchanged in meaning
    assert found[ci + "/tempExterna"] == [25, 10, 4]
    assert found["/dutosProducao/1/condicoesIniciais"] == {"compInter": [0, 1], "tempExterna": [4, 4]}
    initial = dict(lib.changes(model, plans, "temp"))
    assert initial[ci + "/temp"] == [25, 10, 4]
    assert initial[ci + "/tempExterna"] == [20, 12, 4]  # the model's own, on the merged positions


def test_apply_to_a_file_keeps_its_language(tmp_path):
    target = tmp_path / DEMO.name
    shutil.copy(DEMO, target)
    r = lib.apply_to_file(target, lib.Profile("velocity", "c", [0, -1000], [0.8, 0.2]), "velExterna", lib.SURFACE)
    assert r.error is None and r.ducts == 7 and r.writes > 0
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["servicePipe"][0]["initialConditions"]["ambientVel"] == [0.8, 0.2]
    assert lib.apply_to_file(target, lib.Profile("velocity", "c", [0, -1000], [0.8, 0.2]), "velExterna",
                             lib.SURFACE).writes == 0
    bad = tmp_path / "bad.mr3"
    bad.write_text("{", encoding="utf-8")
    assert lib.apply_to_file(bad, SEA, "tempExterna").error


def test_only_the_well_or_only_the_subsea_part_takes_the_values(model):
    every = {p.pointer for p in lib.plan(model, SEA)}
    well = {p.pointer for p in lib.plan(model, SEA, portion=lib.WELL)}
    subsea = {p.pointer for p in lib.plan(model, SEA, portion=lib.SUBSEA)}
    assert well and subsea and not well & subsea and well | subsea == every
    assert "/dutosProducao/0" in well and "/dutosServico/0" in subsea  # the bottom of the well; the start of the gas line
    # the reference of Y does not change where the well is
    assert {p.pointer for p in lib.plan(model, SEA, lib.SURFACE, lib.WELL)} == well
    one = lib.plan(model, SEA, only={"/dutosProducao/1"})
    assert [p.pointer for p in one] == ["/dutosProducao/1"]


def test_a_line_whose_well_is_not_told_is_left_out_of_both_parts(model, monkeypatch):
    monkeypatch.setattr(lib.summary, "wells", lambda *_a: [None, None])
    for portion in (lib.WELL, lib.SUBSEA):
        assert lib.portion_ducts(model, portion) == (set(), ["production", "service"])
        assert lib.plan(model, SEA, portion=portion) == []
    assert len(lib.plan(model, SEA)) == 7 and lib.portion_ducts(model, lib.WHOLE)[1] == []


def test_a_file_without_ducts_in_the_part_is_told_and_not_written(tmp_path, monkeypatch):
    monkeypatch.setattr(lib.summary, "wells", lambda *_a: [None, None])
    target = tmp_path / DEMO.name
    shutil.copy(DEMO, target)
    r = lib.apply_to_file(target, SEA, "tempExterna", portion=lib.WELL)
    assert r.error and target.read_bytes() == DEMO.read_bytes()
