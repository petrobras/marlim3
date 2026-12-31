"""The 3D scene of a line: where its places are, how it is scaled, what is drawn inside, the camera, the labels, and
the two drawings of it.

The drawing with OpenGL is tested where a display offers OpenGL 3.3 (on Linux, ``xvfb-run -a`` makes one); the
simple one, everywhere.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_flow_scene.py``
"""

from __future__ import annotations

import math
import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF, QSettings  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.preferences import Preferences  # noqa: E402
from marlim3_ui.core import dat  # noqa: E402
from marlim3_ui.core import flow_patterns as fp  # noqa: E402
from marlim3_ui.core import flow_scene as fs  # noqa: E402
from marlim3_ui.core import lithology  # noqa: E402
from marlim3_ui.tests.test_ui_core import duct, model  # noqa: E402
from marlim3_ui.ui.design.flow import flow_colors, scene_colors  # noqa: E402
from marlim3_ui.ui.scene3d import canvas, drawer, labels  # noqa: E402
from marlim3_ui.ui.scene3d.camera import Camera, focus, overview  # noqa: E402
from marlim3_ui.ui.scene3d.scenery import Shown, build, rgb  # noqa: E402
from marlim3_ui.ui.scene3d.sketch import Sketch  # noqa: E402

UP, FLAT = math.pi / 2, 0.0
HEADER = ("Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (kgf/cm2) C;Temperatura (C) C;"
          "Holdup de liquido (-) C;Velocidade superficial de gas (m/s) F;Velocidade superficial do liquido (m/s) F;"
          "Indicador de arranjo de fases (-) F;\n")


def offshore(**over):
    """A well 1000 m deep, 2000 m of line on the sea bed, and a riser that ends 30 m above the sea (500 m)."""
    ducts = [duct(0, n=10, dx=100.0, angle=UP, idFormacao=0), duct(1, n=20, dx=100.0, angle=FLAT, ambienteExterno=1),
             duct(2, n=5, dx=100.0, angle=UP, ambienteExterno=1), duct(3, n=1, dx=30.0, angle=UP, ambienteExterno=2)]
    return model(**{"dutosProducao": ducts, **over})


OFFSHORE_CELLS = [100.0] * 35 + [30.0]


def profile_text(cells, patterns, holdup=0.5, instants=(0,), gas=3.0, liquid=1.0) -> str:
    """A profile whose cells have the lengths ``cells``, as the engine writes it: a row per cell and instant."""
    starts = [sum(cells[:i]) for i in range(len(cells))]
    numbers = patterns if isinstance(patterns, (list, tuple)) else [patterns] * len(cells)
    return HEADER + "".join(
        f"{s};{s + dx / 2};{t};{200 - s / 50 - t / 100};{60 - s / 200};{holdup};{gas * (1 + t / 100)};{liquid};{n};\n"
        for t in instants for s, dx, n in zip(starts, cells, numbers))


def flow_at(cells, patterns, **kw) -> fs.Flow:
    found = fs.flow_of(dat.parse(profile_text(cells, patterns, **kw), "PERFISP-0.dat"), fp.line_criteria(offshore()))
    assert found is not None
    return found


def layout_of(doc) -> fs.Layout:
    found = fs.from_model(doc)
    assert found is not None
    return found


# ---------------------------------------------------------------- the line


def test_the_model_tells_the_well_the_line_the_riser_and_the_sea():
    line = layout_of(offshore())
    assert (line.well, line.lying, line.riser) == ((0, 1000), (1000, 3000), (3000, 3530))
    assert (line.place, line.sea_level, line.top_first) == (fs.SEA, 1500, False)
    assert [(m.s, m.kind) for m in line.marks] == [(0, fs.BOTTOM), (1000, fs.HEAD), (3530, fs.TOP)]


def test_a_flat_line_has_ends_and_no_riser_and_an_injector_ends_in_its_well():
    flat = layout_of(model(dutosProducao=[duct(0, n=10, dx=100.0, angle=FLAT, ambienteExterno=2)]))
    assert flat.well is None and flat.riser is None and flat.lying == (0, 1000) and flat.place == fs.LAND
    assert [m.kind for m in flat.marks] == [fs.START, fs.END]
    down = [duct(0, n=5, dx=100.0, angle=-UP, ambienteExterno=1), duct(1, n=20, dx=100.0, angle=FLAT, ambienteExterno=1),
            duct(2, n=10, dx=100.0, angle=-UP, idFormacao=0)]
    injector = layout_of(offshore(dutosProducao=down, sistema="INJETOR"))
    assert injector.top_first and injector.riser == (0, 500) and injector.lying == (500, 2500)
    assert [m.kind for m in injector.marks] == [fs.TOP, fs.HEAD, fs.BOTTOM]


def test_trend_positions_with_a_name_are_marked_unless_the_place_has_one_already():
    trends = [{"comprimentoMedido": m, "rotulo": name, "dt": 1, "pressao": True} for m, name in (
        (0, "fundo"), (400, "'POSITION:' 'PDG'"), (1003, "ANM"), (2000, ""), (3530, "topo"))]
    line = layout_of(offshore(tendP=trends, chokeSup={"ativo": True, "abertura": [1], "tempo": [0]}))
    assert [(m.s, m.kind, m.name) for m in line.marks] == [
        (0, fs.BOTTOM, ""), (400, fs.TREND, "POSITION: PDG"), (1000, fs.HEAD, ""), (3530, fs.CHOKE, "")]


def test_a_profile_draws_its_own_line_when_the_model_is_missing_or_has_another_length():
    text = "Comprimento (m) F;Elevacao (m) F;Tempo (s);Pressao (bar) C;\n" + "".join(
        f"{s};{min(s, 1000) * 0.6};0;1;\n" for s in range(0, 2100, 100))
    ds = dat.parse(text, "PERFISP-0.dat")
    line = fs.layout_for(None, ds)
    assert line is not None and not line.from_model and line.length == 2000 and line.well is None
    assert line.x[10] == pytest.approx(800) and line.y[10] == 600 and line.x[-1] == pytest.approx(1800)
    assert fs.layout_for(offshore(), ds) == line  # 3530 m in the model: it changed after the run
    same = dat.parse(profile_text(OFFSHORE_CELLS, 2), "PERFISP-0.dat")
    assert fs.layout_for(offshore(), same) == layout_of(offshore())
    assert fs.layout_for(None, dat.parse("Tempo (s);Pressao (bar);\n0;1;\n", "PERFISP-0.dat")) is None


# ---------------------------------------------------------------- the scales


def test_the_two_ratios_scale_the_line_and_its_diameter():
    line = layout_of(offshore())
    assert fs.natural_ratio(line) == 1  # 1530 m tall, 2000 m long: its true shape
    flat = layout_of(model(dutosProducao=[duct(0, n=100, dx=100.0, angle=0.02, ambienteExterno=1)]))
    assert fs.natural_ratio(flat) > 1  # 200 m of climb in 10 km could not be seen
    for ratio in (0.25, 1.0, 4.0):
        drawn = fs.draw(line, ratio)
        across, up = drawn.x.max() - drawn.x.min(), drawn.y.max() - drawn.y.min()
        assert up / across == pytest.approx(ratio * 1530 / 2000, rel=0.02)
        assert max(up, across) == pytest.approx(1, rel=0.02)
        low, high = fs.thickness_range(line, ratio)
        assert low <= fs.natural_thickness(line, ratio) <= high
        for thickness in (low, high):
            pipe = fs.draw(line, ratio, thickness)
            assert 2 * pipe.radius.max() == pytest.approx(0.1 * thickness * fs.length_scale(line, ratio), rel=1e-6)
    low, high = fs.ratio_range(line)
    assert (low, high) == (0.1, 10) and fs.ratio_range(flat)[1] >= 10 * fs.natural_ratio(flat)


def test_a_place_of_the_line_is_found_in_the_drawing_whatever_its_scales():
    line = layout_of(offshore())
    for ratio, thickness in ((1.0, None), (3.0, 2000.0)):
        drawn = fs.draw(line, ratio, thickness)
        assert drawn.at(2000)[:2] == pytest.approx(drawn.place(1000, 1000), abs=0.02)
        assert np.all(np.diff(drawn.s) > 0) and np.all(np.diff(drawn.along) > 0)


def test_the_line_goes_through_the_ducts_of_the_model_with_short_bends_in_its_plane():
    angles = (UP, 0.6, 0.0, -0.3, 0.2, UP)
    line = layout_of(offshore(dutosProducao=[duct(i, n=5, dx=100.0, angle=a, ambienteExterno=1)
                                             for i, a in enumerate(angles)]))
    for ratio in (1.0, 5.0):
        drawn = fs.draw(line, ratio)
        assert not drawn.z.any()
        ends = np.array([drawn.place(x, y) for x, y in zip(line.x, line.y)])
        a, way = ends[:-1], np.diff(ends, axis=0)
        points = np.column_stack((drawn.x, drawn.y))
        f = np.clip(((points[:, None] - a) * way).sum(-1) / (way**2).sum(-1), 0, 1)
        away = np.linalg.norm(points[:, None] - (a + f[..., None] * way), axis=-1).min(axis=1)
        corner = np.linalg.norm(points[:, None] - ends[1:-1], axis=-1).min(axis=1)
        radius = float(drawn.radius.max())
        assert away[corner > 2.01 * fs.BEND * radius].max() < 1e-9  # on the ducts, but for the bends
        assert 0 < away.max() < 1.2 * radius
        turn = np.unwrap(np.arctan2(np.diff(drawn.y), np.diff(drawn.x)))
        assert np.abs(np.diff(turn)).max() < 0.45  # no corner is left


def test_a_change_of_diameter_is_a_short_cone_at_its_joint():
    doc = offshore()
    wide = {**doc["secaoTransversal"][0], "id": 77, "diametroInterno": 0.2}
    doc["secaoTransversal"].append(wide)
    doc["dutosProducao"][1]["idCorte"] = 77
    line = layout_of(doc)
    assert line.changes == (1000, 3000) and [line.diameter_at(s) for s in (0, 999, 1001, 3530)] == [0.1, 0.1, 0.2, 0.1]
    drawn = fs.draw(line)
    sizes = drawn.radius / drawn.radius.min()
    cone = (sizes > 1.001) & (sizes < 1.999)
    assert sizes.max() == pytest.approx(2)
    for s in line.changes:
        near = np.abs(drawn.along - np.interp(s, drawn.s, drawn.along))
        assert np.interp(s, drawn.s, sizes) == pytest.approx(1.5, abs=0.3)
        cone &= near > drawn.radius.max()
    assert not cone.any()
    scenery = build(drawn, fs.stage(drawn), scene_colors("dark"))
    assert len(scenery.collars) and not len(scene_of(offshore()).scenery.collars)


# ---------------------------------------------------------------- the annulus and the formations


def gas_lifted(**over):
    """``offshore`` with a gas line: 2500 m to the wellhead, and 800 m of annulus."""
    ring = {**model()["secaoTransversal"][0], "id": 50, "anular": True, "diametroInterno": 0.14, "diametroExterno": 0.22}
    doc = offshore(dutosServico=[duct(0, n=5, dx=100.0, angle=-UP, ambienteExterno=1),
                                 duct(1, n=20, dx=100.0, angle=FLAT, ambienteExterno=1),
                                 duct(2, n=8, dx=100.0, angle=-UP, idCorte=50, idFormacao=1)], **over)
    doc["secaoTransversal"].append(ring)
    doc["configuracaoInicial"]["linhaGas"] = True
    return doc


def test_the_annulus_is_drawn_in_the_well_only_and_only_with_the_gas_line():
    line = layout_of(gas_lifted())
    assert line.annulus == (fs.Annulus(200, 1000, 0.14, 0.22, (3300, 2500)),) and line.well == (0, 1000)
    assert line.x == layout_of(offshore()).x  # nothing of the gas line on the sea bed
    drawn = fs.draw(line)
    inside, inner, outer = drawn.around()
    assert drawn.s[inside].min() >= 200 and drawn.s[inside].max() <= 1000
    assert float((outer / drawn.radius)[inside].max()) == pytest.approx(2.2)
    assert np.all(inner[inside] > drawn.radius[inside]) and np.all(inner[inside] < outer[inside])
    assert len(scene_of(gas_lifted()).scenery.annulus)
    off = gas_lifted()
    off["configuracaoInicial"]["linhaGas"] = False
    assert layout_of(off).annulus == () and not len(scene_of(off).scenery.annulus)


ROCKS = [(2.5, 2000, "sandstone"), (2.5, 2198, "sandstone"), (1.6, 2057, "shale"), (1.38, 1970, "shale"),
         (3.97, 2160, "salt"), (5.5, 2160, "salt"), (2.19, 2540, "carbonate"), (3.23, 2620, "carbonate"),
         (3.56, 2840, "carbonate"), (None, 2650, "carbonate"), (5.0, None, "salt"), (None, None, "sandstone"),
         (0.0, -1.0, "sandstone")]


@pytest.mark.parametrize("conductivity, density, rock", ROCKS)
def test_the_rock_is_the_one_most_like_the_formation(conductivity, density, rock):
    assert lithology.classify(conductivity, density) == rock


def test_each_formation_of_the_well_is_a_layer_at_its_depth_unless_a_rock_is_chosen():
    doc = offshore(dutosProducao=[
        duct(0, n=2, dx=100.0, angle=FLAT, idFormacao=2), duct(1, n=4, dx=100.0, angle=UP, idFormacao=2),
        duct(2, n=3, dx=100.0, angle=UP, idFormacao=1), duct(3, n=3, dx=100.0, angle=UP, idFormacao=0),
        duct(4, n=10, dx=100.0, angle=FLAT, ambienteExterno=1)])
    doc["configuracaoInicial"]["Formacao"] = {"Propriedades": [
        {"id": 0, "condutividade": 1.6, "massaEspecifica": 2300}, {"id": 1, "condutividade": 5, "massaEspecifica": 2160},
        {"id": 2, "condutividade": 3, "massaEspecifica": 2650}, {"id": 3, "condutividade": 1, "massaEspecifica": 1}]}
    line = layout_of(doc)
    assert [(b.rock, round(b.top)) for b in line.beds] == [("shale", 1000), ("salt", 700), ("carbonate", 400)]
    drawn = fs.draw(line)
    stage = fs.stage(drawn)
    assert [rock for rock, _top in stage.beds] == ["shale", "salt", "carbonate"]
    assert stage.beds[0][1] == math.inf and stage.beds[1][1] == pytest.approx(drawn.place(0, 700)[1])
    assert fs.stage(drawn, "salt").beds == (("salt", math.inf),)
    assert fs.stage(fs.draw(layout_of(offshore()))).beds == ((lithology.DEFAULT, math.inf),)  # no properties
    lifted = gas_lifted()  # the formation is around the annulus
    lifted["configuracaoInicial"]["Formacao"] = doc["configuracaoInicial"]["Formacao"]
    assert "salt" in [b.rock for b in layout_of(lifted).beds]


def test_the_block_holds_the_well_and_the_sea_reaches_its_level():
    drawn = fs.draw(layout_of(offshore()))
    stage = fs.stage(drawn)
    assert stage.left < drawn.x.min() and stage.right > drawn.x.max() and stage.bottom < drawn.y.min()
    assert stage.surface == pytest.approx(drawn.place(0, 1500)[1])
    assert float(np.interp(0, stage.ground_x, stage.ground_y)) == pytest.approx(
        drawn.place(0, 1000)[1] - drawn.radius.max(), abs=0.005)  # the pipe lies on the sea bed
    ashore = [duct(0, n=10, dx=100.0, angle=UP, idFormacao=0), duct(1, n=20, dx=100.0, angle=FLAT, ambienteExterno=2)]
    assert fs.stage(fs.draw(layout_of(offshore(dutosProducao=ashore)))).surface is None


# ---------------------------------------------------------------- what flows


def test_a_profile_gives_each_value_where_the_engine_writes_it():
    flow = flow_at(OFFSHORE_CELLS, [1] * 5 + [2] * 5 + [-1] * 20 + [2] * 6)
    assert [flow.pattern_at(s) for s in (0, 700, 2000, 3530)] == [fp.BUBBLE, fp.SLUG, fp.STRATIFIED, fp.SLUG]
    assert flow.value("pressure", 50) == 200 and flow.value("pressure", 100) == pytest.approx(199)
    assert flow.value("pressure", -5) == 200 and flow.value("gas", 9999) == 3
    assert flow.units == {"pressure": "kgf/cm2", "temperature": "C", "gas": "m/s", "liquid": "m/s"}
    without = dat.parse("Comprimento (m) F;Tempo (s);Pressao (bar) C;\n0;0;3;\n10;0;2;\n", "PERFISP-0.dat")
    bare = fs.flow_of(without, fp.line_criteria(offshore()))
    assert bare is not None and bare.patterns is None and bare.pattern_at(5) is None and bare.value("holdup", 5) is None


def test_the_drawing_moves_as_fast_as_the_instant_beside_the_fastest_one():
    slow, fast = flow_at(OFFSHORE_CELLS, 2, gas=1.0), flow_at(OFFSHORE_CELLS, 2, gas=3.0)
    back = flow_at(OFFSHORE_CELLS, 2, gas=-1.5, liquid=-0.5)
    stopped = flow_at(OFFSHORE_CELLS, 2, gas=0.0, liquid=0.0)
    run = fs.run_of([slow, fast, back, stopped])
    assert run.fastest == 4 and run.holdup == (0.5,) * 36
    assert [fs.movement(f, run) for f in (slow, fast, back, stopped)] == [0.5, 1, -0.5, 0]
    assert fs.movement(replace(slow, gas=None), run) == 1  # no velocities in the file: it moves, at one speed
    assert fs.movement(stopped, fs.run_of([stopped])) == 0


def test_a_long_bubble_leaves_the_liquid_the_cell_holds():
    line = fs.draw(layout_of(offshore()))
    last = 1.0
    for holdup in (0.35, 0.5, 0.65, 0.75):
        found = fs.stations(line, flow_at(OFFSHORE_CELLS, 2, holdup=holdup))
        assert set(found.kind) == {fs.KINDS.index(fp.SLUG)} and not found.mix.any()
        bubble = float(found.bubble[0])
        assert 1 - (bubble * fs.FILM + (1 - bubble) * fs.BODY) == pytest.approx(holdup, abs=0.01)
        assert bubble < last
        last = bubble
    assert list(fs.bubble_fraction(np.array([0.0, 1.0]))) == [fs.LONGEST, fs.SHORTEST]  # still seen as slugs


def test_the_slugs_keep_their_places_while_the_holdup_of_an_instant_changes():
    line = fs.draw(layout_of(offshore()))
    instants = [flow_at(OFFSHORE_CELLS, 2, holdup=h) for h in (0.3, 0.7)]
    alone = [fs.stations(line, f).phase[-1] for f in instants]
    usual = fs.run_of(instants).holdup
    together = [fs.stations(line, f, usual) for f in instants]
    assert alone[0] != pytest.approx(alone[1], rel=0.05)
    assert together[0].phase[-1] == together[1].phase[-1] and together[0].bubble[0] > together[1].bubble[0]


def test_a_stratified_section_is_as_full_as_its_holdup():
    level = fs.stratified_level(np.array([0.0, 0.5, 1.0]))
    assert level[0] == -1 and level[1] == pytest.approx(0, abs=0.01) and level[2] == 1
    y = float(fs.stratified_level(np.array([0.3]))[0])
    across = np.linspace(-1, 1, 400001)
    assert np.mean(2 * np.sqrt(1 - across**2) * (across < y)) * 2 / math.pi == pytest.approx(0.3, abs=0.005)


def test_a_change_of_pattern_blends_and_a_very_short_one_is_left_out():
    line = fs.draw(layout_of(offshore()), 1.0, 2000.0)  # a pipe wider than a cell is long
    slug, bubble = fs.KINDS.index(fp.SLUG), fs.KINDS.index(fp.BUBBLE)
    half = fs.stations(line, flow_at(OFFSHORE_CELLS, [1] * 18 + [2] * 18))
    changes = np.flatnonzero(np.diff(half.kind))
    assert len(changes) == 1 and half.kind[0] == bubble and half.kind[-1] == slug
    i = int(changes[0])
    assert half.other[i] == slug and half.other[i + 1] == bubble and half.mix[i] == pytest.approx(0.5, abs=0.02)
    assert half.mix[0] == half.mix[-1] == 0
    assert set(fs.stations(line, flow_at(OFFSHORE_CELLS, [1] * 18 + [2] + [1] * 17)).kind) == {bubble}


@pytest.mark.parametrize("pattern, holdup, drawn", [
    (fp.SINGLE, 1.0, fp.LIQUID), (fp.SINGLE, 0.0, fp.GAS), (fp.ANNULAR_CHURN, 0.2, fp.ANNULAR),
    (fp.INTERMITTENT, 0.5, fp.SLUG), (fp.SEGREGATED, 0.5, fp.STRATIFIED), (fp.UNKNOWN, 0.5, fp.UNKNOWN)])
def test_each_pattern_has_a_shape(pattern, holdup, drawn):
    assert fs.KINDS[fs.kind_of(pattern, holdup)] == drawn


# ---------------------------------------------------------------- the camera


def scene_of(doc, ratio=None, thickness=None) -> canvas.Scene:
    drawn = fs.draw(layout_of(doc), ratio, thickness)
    stage = fs.stage(drawn)
    return canvas.Scene(drawn, stage, build(drawn, stage, scene_colors("dark")))


@pytest.mark.parametrize("ratio, thickness", [(1.0, None), (0.2, None), (6.0, None), (1.0, 5000.0)])
@pytest.mark.parametrize("aspect", [0.6, 1.3, 3.0])
def test_the_overview_shows_the_whole_scene_and_fills_the_picture(ratio, thickness, aspect):
    scene = scene_of(offshore(), ratio, thickness)
    d, stage = scene.drawing, scene.stage
    seen = overview(stage, d, aspect)
    corners = [(x, y, z) for x in (stage.left, stage.right) for y in (stage.bottom, stage.surface)
               for z in (0.0, stage.back)]
    at = seen.project(np.array([*corners, *zip(d.x, d.y + d.radius, d.z), *zip(d.x, d.y - d.radius, d.z)]),
                      aspect * 1000, 1000)
    x, y = at[:, 0] / (aspect * 1000), at[:, 1] / 1000
    assert 0 <= x.min() and x.max() <= 1 and 0 <= y.min() and y.max() <= 1 and (at[:, 2] > 0).all()
    standing = np.concatenate((scene.scenery.head, scene.scenery.unit))
    solids = seen.project(standing[:, :3], aspect * 1000, 1000)  # the wellhead's frame, the platform
    assert 0 <= solids[:, 0].min() and solids[:, 0].max() <= aspect * 1000 and 0 <= solids[:, 1].min()
    assert max(x.max() - x.min(), y.max() - y.min()) > 0.7


def test_the_scene_follows_the_pointer_and_comes_closer_to_what_is_under_it():
    camera = Camera((0.1, 0.2, 0.0), azimuth=20, elevation=15, distance=2.0)
    w, h = 800, 600

    def at(c: Camera, point) -> tuple[float, ...]:
        return tuple(c.project(np.array([point]), w, h)[0][:2])

    assert at(camera, camera.target) == pytest.approx((400, 300))
    moved = camera.moved(50, -30, h)
    assert at(moved, camera.target) == pytest.approx((450, 270), abs=1)
    right, up, _back = camera.axes()
    point = np.array(camera.target) + 0.3 * right + 0.1 * up  # as far as the target
    x, y = at(camera, point)
    closer = camera.zoomed(2.0, x - 400, y - 300, h)
    assert closer.distance == 1 and at(closer, point) == pytest.approx((x, y), abs=1)
    around = camera.turned(400, -400)
    assert around.azimuth == 75 and around.elevation == -12  # never behind the block, nor under it
    assert camera.zoomed(1e9).distance == pytest.approx(0.03) and camera.zoomed(1e-9).distance == 9


def test_the_pipe_is_found_under_the_pointer():
    scene = scene_of(offshore())
    d = scene.drawing
    seen = overview(scene.stage, d, 800 / 600)
    x, y, _depth = seen.project(np.array([d.at(2000)]), 800, 600)[0]
    found = canvas.pick(seen, d, x + 1, y + 2, 800, 600)
    assert found is not None and d.s[found] == pytest.approx(2000, abs=30)
    assert canvas.pick(seen, d, x, y - 80, 800, 600) is None


def test_a_place_stays_in_view_when_the_scales_change():
    before, after = scene_of(offshore()), scene_of(offshore(), 4.0)
    near = focus(before.drawing.at(2000), 0.2, 10)
    same = before.followed(near, after)
    assert same.target == pytest.approx(after.drawing.at(2000), abs=0.01) and same.distance == near.distance


# ---------------------------------------------------------------- the labels


def test_labels_never_cover_one_another_nor_leave_the_picture(qapp):
    drawn = scene_of(offshore())
    seen = overview(drawn.stage, drawn.drawing, 800 / 600)
    fonts = labels.Fonts.of_window()
    many = [labels.Label(drawn.drawing.at(s), f"P{s:.0f}", "123.4 kgf/cm2", "56.7 °C",
                         labels.RIGHT if s < 1000 else labels.ABOVE, 0.03, 0.02) for s in range(0, 3530, 90)]
    corner = QRectF(0, 560, 200, 40)
    placed = labels.place(many, seen, 800, 600, fonts, [corner])
    plates = [p.plate for p in placed if p.plate is not None]
    assert len(placed) == len(many) and 5 < len(plates) < len(many)  # one without room leaves its dot
    assert all(QRectF(0, 0, 800, 600).contains(p) and not p.intersects(corner) for p in plates)
    assert not any(a.intersects(b) for i, a in enumerate(plates) for b in plates[i + 1:])
    assert placed[0].plate is not None and placed[0].plate.left() > placed[0].anchor.x()  # on the side it asks for
    outside = labels.place(many[:1], focus(drawn.drawing.at(3000), 0.1, 5), 800, 600, fonts)
    assert outside == []  # what is out of the picture has no label


def test_a_label_near_the_top_goes_beside_its_place(qapp):
    camera, fonts = Camera((0.0, 0.0, 0.0), elevation=0), labels.Fonts.of_window()
    top = 0.5 * 600 * camera.pixel(600) * camera.distance  # the height of the picture's upper edge
    label = labels.Label((0.0, top - 0.005, 0.0), "Choke", "10 bar", "20 °C", labels.ABOVE, 0.2, 0.02)
    placed = labels.place([label], camera, 800, 600, fonts)[0]
    assert placed.plate is not None and placed.plate.left() > placed.anchor.x() and placed.plate.top() >= 0


# ---------------------------------------------------------------- the drawings


@pytest.fixture(params=["simple", "opengl"])
def drawing_of(request, qapp):
    """Each of the two drawings; the one with OpenGL only where there is OpenGL 3.3."""
    if request.param == "simple":
        found: drawer.Drawer = Sketch()
    else:
        from marlim3_ui.ui.scene3d.renderer import Renderer

        try:
            found = Renderer()
        except drawer.Unavailable as e:
            pytest.skip(f"no OpenGL 3.3 here: {e}")
    found.set_colors(flow_colors("dark"), scene_colors("dark"))
    yield found
    found.release()


def picture(found: drawer.Drawer, scene: canvas.Scene, stations: fs.Stations, camera: Camera, shift=0.0):
    """What ``found`` draws, 1200 x 300, as numbers from 0 (the colour of the liquid) to 1 (the gas), row by row."""
    found.set_scene(scene.scenery, scene.drawing, scene.stage)
    found.set_stations(stations)
    image = found.image(camera, 1200, 300, shift)
    assert (image.width(), image.height()) == (1200, 300)
    pixels = np.array([[image.pixelColor(x, y).getRgbF()[:3] for x in range(0, 1200, 6)] for y in range(300)])
    colors = flow_colors("dark")
    gas, liquid = (np.array(QColor(c).getRgbF()[:3]) for c in (colors.gas, colors.liquid))
    return np.clip((pixels - liquid) @ (gas - liquid) / ((gas - liquid) @ (gas - liquid)), 0, 1)


def flat_line() -> tuple[canvas.Scene, Camera]:
    """A horizontal line and a camera on its middle, in front of it: the pipe is 120 pixels wide, at row 150."""
    scene = scene_of(model(dutosProducao=[duct(0, n=10, dx=100.0, angle=FLAT, ambienteExterno=1)]))
    d = scene.drawing
    return scene, focus(d.at(500), 5 * float(d.radius[0]), 0.0)


def test_each_pattern_is_drawn_as_its_shape(drawing_of):
    scene, camera = flat_line()
    seen = {}
    for name, number, holdup in (("liquid", 0, 1.0), ("gas", 0, 0.0), ("stratified", -1, 0.5), ("annular", -2, 0.2),
                                 ("slug", 2, 0.5), ("bubble", 1, 0.85)):
        flow = flow_at([100.0] * 10, number, holdup=holdup)
        seen[name] = picture(drawing_of, scene, fs.stations(scene.drawing, flow), camera)

    def light(name: str, row: int) -> float:
        return float(seen[name][row - 4:row + 4].mean())

    top, middle, bottom, wall = 120, 150, 180, 203  # rows of the picture inside the pipe
    assert max(light("liquid", r) for r in (top, middle, bottom)) < 0.2
    assert min(light("gas", r) for r in (top, middle, bottom)) > 0.75
    assert light("stratified", top) > 0.8 and light("stratified", bottom) < 0.2  # the gas over the liquid
    assert light("annular", middle) > light("annular", wall) + 0.4  # the gas inside a film of liquid
    along = seen["slug"][115:185].mean(axis=0) > 0.5  # long bubbles, and between them the liquid
    assert 0.2 < along.mean() < 0.8 and 2 <= np.count_nonzero(np.diff(along)) <= 9  # a joint of the pipe may cross one
    dots = float(seen["bubble"][100:200].mean() - seen["liquid"][100:200].mean())
    assert 0.03 < dots < 0.4 and light("bubble", top) >= light("bubble", bottom)  # small ones, more at the top


def test_the_flow_moves_with_the_shift_and_repeats(drawing_of):
    scene, camera = flat_line()
    stations = fs.stations(scene.drawing, flow_at([100.0] * 10, 2, holdup=0.5))
    still, half, whole = (picture(drawing_of, scene, stations, camera, shift)[150] for shift in (0.0, 0.5, 1.0))
    assert np.abs(half - still).mean() > 0.2  # half a unit on, the bubbles are where the liquid was
    assert np.abs(whole - still).mean() < 0.1  # a whole unit on, each took the place of the next


def test_each_part_of_the_scenery_can_be_left_out(drawing_of):
    scene = scene_of(offshore())
    drawing_of.set_scene(scene.scenery, scene.drawing, scene.stage)
    drawing_of.set_stations(fs.stations(scene.drawing, flow_at(OFFSHORE_CELLS, 2)))
    camera = overview(scene.stage, scene.drawing, 1.0)

    def seen(shown: Shown) -> np.ndarray:
        drawing_of.set_shown(shown)
        image = drawing_of.image(camera, 200, 200, 0.0)
        return np.array([[image.pixel(x, y) for x in range(200)] for y in range(200)])

    everything, alone = seen(Shown()), seen(Shown(False, False, False))
    assert len(np.unique(alone)) < 0.7 * len(np.unique(everything))
    level = round(float(camera.project(np.array([(0.0, float(scene.stage.ground_y.mean()), 0.0)]), 200, 200)[0][1]))
    for one, (above, below) in ((Shown(water=False), (True, False)), (Shown(formation=False), (True, True)),
                                (Shown(unit=False), (True, False))):
        gone = seen(one) != everything
        assert gone[:level - 3].any() == above and gone[level + 12:].any() == below
    assert (seen(Shown()) == everything).all()


@pytest.mark.parametrize("rock", lithology.ROCKS)
def test_each_rock_is_drawn_in_its_own_colour(drawing_of, rock):
    line = fs.draw(layout_of(gas_lifted()))
    stage = fs.stage(line, rock)
    drawing_of.set_scene(build(line, stage, scene_colors("dark")), line, stage)
    drawing_of.set_stations(fs.stations(line, flow_at(OFFSHORE_CELLS, 2)))
    x, y, _z = line.at(500)
    image = drawing_of.image(focus((x + 0.25, y, 0.0), 0.2, 0.0), 120, 120, 0.0)
    mean = np.mean([image.pixelColor(i, j).getRgbF()[:3] for i in range(0, 120, 4) for j in range(0, 120, 4)], axis=0)
    away = [np.linalg.norm(mean / mean.sum() - np.mean([rgb(c) for c in pair], axis=0) / np.sum(
        np.mean([rgb(c) for c in pair], axis=0))) + abs(mean.sum() - np.sum([rgb(c) for c in pair]) / 2) / 3
        for pair in scene_colors("dark").rocks]
    assert int(np.argmin(away)) == lithology.ROCKS.index(rock)


def test_a_picture_the_graphics_card_has_no_room_for_is_said(drawing_of):
    if isinstance(drawing_of, Sketch):
        pytest.skip("drawn in the memory of the program")
    scene, camera = flat_line()
    stations = fs.stations(scene.drawing, flow_at([100.0] * 10, 2))
    picture(drawing_of, scene, stations, camera)
    with pytest.raises(drawer.Unavailable, match="no room"):
        drawing_of.image(camera, 1_000_000, 16, 0.0)
    assert picture(drawing_of, scene, stations, camera).std() > 0  # a smaller one is still drawn


# ---------------------------------------------------------------- which drawing is used


@pytest.fixture()
def settings(tmp_path) -> Preferences:
    return Preferences(QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat))


def test_a_program_that_closed_while_it_tried_opengl_takes_the_simple_drawing(settings, qapp):
    settings.set(pref.RESULTS_3D_DRAWING, drawer.TRYING)
    found, why = drawer.open_drawer(settings)
    assert isinstance(found, Sketch) and why == drawer.CLOSED
    assert settings.get(pref.RESULTS_3D_DRAWING) == drawer.SIMPLE  # until the user asks for OpenGL again
    assert drawer.open_drawer(settings)[1] == drawer.CHOSEN


def test_opengl_is_on_trial_until_its_first_picture(settings, qapp, monkeypatch):
    from marlim3_ui.ui.scene3d import renderer

    class Working(Sketch):
        def __init__(self):
            assert settings.get(pref.RESULTS_3D_DRAWING) == drawer.TRYING  # said before the driver is touched
            super().__init__()

    monkeypatch.setattr(renderer, "Renderer", Working)
    found, why = drawer.open_drawer(settings)
    assert isinstance(found, Working) and why == "" and settings.get(pref.RESULTS_3D_DRAWING) == drawer.TRYING
    drawer.worked(settings)
    assert settings.get(pref.RESULTS_3D_DRAWING) == drawer.OPENGL

    def missing():
        raise drawer.Unavailable("none")

    monkeypatch.setattr(renderer, "Renderer", missing)
    found, why = drawer.open_drawer(settings)
    assert isinstance(found, Sketch) and why == drawer.MISSING
    assert settings.get(pref.RESULTS_3D_DRAWING) == drawer.OPENGL  # tried again the next time


def test_a_moving_picture_is_drawn_coarser_only_while_it_is_slow():
    detail = canvas.Detail()
    for seconds in (0.2, 0.01, 0.2, 0.01):  # a slow frame now and then says nothing
        detail.took(seconds)
    assert detail.scale == 1
    for _ in range(3):
        detail.took(0.06)
    assert detail.scale == 0.75
    for _ in range(100):
        detail.took(0.025)  # quick enough, but in full it would take 0.044 s: it stays
    assert detail.scale == 0.75
    for _ in range(detail.wait):
        detail.took(0.010)
    assert detail.scale == 1
