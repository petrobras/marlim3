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
