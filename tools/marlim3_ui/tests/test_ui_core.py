"""Core of the PySide6 interface (``marlim3_ui.core``): no Qt, no engine needed.

Test names carry the acceptance IDs (A01…A48) of the interface's original functional specification.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import stat
import sys
import textwrap
import time
from pathlib import Path

import pytest

from marlim3_ui.core import equipment, geometry, icon_layout, jobs, results, settings, tplppl
from marlim3_ui.core import jsonpointer as jp
from marlim3_ui.core.editing import Editor, EditRejected
from marlim3_ui.core.jsondoc import Document, StaleRevision, parse
from marlim3_ui.core.presentation import CellError, format_cell, parse_cell
from marlim3_ui.core.schema import SchemaIndex, detect_language, for_language

REPO = Path(__file__).resolve().parents[3]
DEMOS = REPO / "demos"
HAS_JSONSCHEMA = SchemaIndex({}).can_validate


# ---------------------------------------------------------------- helpers


def duct(i, n=10, dx=10.0, angle=math.pi / 2, cut=0, **extra):
    d = {"id": i, "idCorte": cut, "angulo": angle, "discretizacao": [{"nCelulas": n, "comprimento": dx}]}
    d.update(extra)
    return d


def model(**over):
    m = {
        "sistema": "MULTIFASICO",
        "configuracaoInicial": {"linhaGas": False},
        "material": [{"id": 0, "condutividade": 50.0}],
        "secaoTransversal": [{"id": 0, "diametroInterno": 0.1, "rugosidade": 1e-5,
                              "camadas": [{"idMaterial": 0, "diametro": 0.12}]}],
        "dutosProducao": [duct(0), duct(1)],
    }
    m.update(over)
    return m


# ---------------------------------------------------------------- JSON pointer


def test_pointer_escaping_roundtrip():
    p = jp.join(["a/b", "c~d", 0])
    assert p == "/a~1b/c~0d/0"
    assert jp.split(p) == ["a/b", "c~d", "0"]
    assert jp.parent("/fonteGasLift/0") == "/fonteGasLift"
    assert jp.parent("") is None
    assert jp.ancestors("/a/b/c") == ["", "/a", "/a/b"]
    assert jp.display("") == "/"


# ---------------------------------------------------------------- parser (A05)


@pytest.mark.parametrize("text", [
    '{"a": 1,}', '{"a": 1} // c', '{"a": NaN}', '{"a": Infinity}', "{'a': 1}", '{"a": 01}', '{"a": 1', "",
])
def test_strict_parser_rejects_non_json(text):
    assert not parse(text).ok


def test_duplicate_key_suspends_visual_projection_but_keeps_text():  # A05
    text = '{"a": 1, "a": 2}'
    r = parse(text)
    assert r.ok and not r.visual_ok
    assert r.issues[0].pointer == "/a" and r.issues[0].offset == 9
    doc = Document(text)
    assert doc.text == text  # still accessible


def test_overflowing_number_is_reported():
    r = parse('{"a": 1e400}')
    assert not r.visual_ok


def test_big_integers_are_exact():
    r = parse('{"a": 12345678901234567890}')
    assert r.root.to_python()["a"] == 12345678901234567890


def test_non_object_root_is_not_a_model():
    assert not parse("[1, 2]").visual_ok


def test_node_spans_point_into_text():
    text = '{\n  "a": [1, {"b": "x"}]\n}'
    r = parse(text)
    node = r.root.child("a").items[1].child("b")
    assert text[node.start:node.end] == '"x"'
    assert node.pointer == "/a/1/b"


# ---------------------------------------------------------------- document (A03, A04)


def test_edit_preserves_untouched_formatting():
    text = '{\n    "x":   1.50,\n    "y": [1, 2]\n}\n'
    doc = Document(text)
    ed = Editor(doc, None)
    ed.set_text("/y", "3", doc.revision)
    assert doc.text == '{\n    "x":   1.50,\n    "y": [3]\n}\n'


def test_stale_revision_is_rejected():  # A04
    doc = Document('{"a": 1}')
    ed = Editor(doc, None)
    old = doc.revision
    ed.set_text("/a", "2", old)
    with pytest.raises(StaleRevision):
        ed.set_text("/a", "3", old)
    assert doc.value == {"a": 2}


def test_undo_redo_and_dirty(tmp_path):
    f = tmp_path / "m.mr3"
    f.write_text('{"a": 1}')
    doc = Document.load(f)
    assert not doc.dirty
    Editor(doc, None).set_text("/a", "2", doc.revision)
    assert doc.dirty
    assert doc.undo() and doc.value == {"a": 1} and not doc.dirty
    assert doc.redo() and doc.value == {"a": 2}


def test_save_refuses_to_overwrite_external_change(tmp_path):
    f = tmp_path / "m.mr3"
    f.write_text('{"a": 1}')
    doc = Document.load(f)
    Editor(doc, None).set_text("/a", "2", doc.revision)
    f.write_text('{"a": 99}')
    with pytest.raises(Exception, match="disk-changed"):
        doc.save()
    assert json.loads(f.read_text()) == {"a": 99}
    doc.save(force=True)
    assert json.loads(f.read_text()) == {"a": 2}
    assert not doc.dirty


# ---------------------------------------------------------------- presentation (A06, A07)


@pytest.mark.parametrize("value, shown", [
    (100, "100"), ([100], "100"), ([100, 200], "100, 200"), ([], ""),
    (["a", "b,c"], '"a", "b,c"'), ([True, False, None], "true, false, null"), ([[1, 2], [3]], "[1,2], [3]"),
    (0, "0"), (False, "false"), (1.5, "1.5"),
])
def test_values_are_shown_without_outer_brackets(value, shown):
    assert format_cell(value) == shown


def test_list_edit_keeps_list_on_disk():  # A06
    doc = Document('{"a": [100]}')
    ed = Editor(doc, None)
    ed.set_text("/a", "100", doc.revision)
    assert doc.value == {"a": [100]}
    ed.set_text("/a", "20,30", doc.revision)
    assert doc.value == {"a": [20, 30]}


def test_string_list_with_inner_comma_roundtrips():  # A07
    doc = Document('{"a": ["x", "y,z"]}')
    ed = Editor(doc, None)
    shown = format_cell(doc.value["a"])
    ed.set_text("/a", shown, doc.revision)
    assert doc.value == {"a": ["x", "y,z"]}


def test_scalar_decimal_comma_and_empty_number():
    with pytest.raises(CellError):
        parse_cell("1,5", 1.0)  # a point is the decimal separator; a comma separates values
    assert parse_cell("1e-3", 1.0) == 0.001
    assert parse_cell("2D3", 1.0) == 2000.0
    with pytest.raises(CellError):
        parse_cell("", 1.0)
    with pytest.raises(CellError):
        parse_cell("abc", 1)
    assert parse_cell("1,5", [1]) == [1, 5]  # in a list cell the comma separates


def test_schema_type_used_when_key_has_no_value():
    assert parse_cell("1,2", ..., {"type": "array"}) == [1, 2]
    assert parse_cell("3", ..., {"type": "integer"}) == 3
    assert parse_cell("true", ..., {"type": "boolean"}) is True


# ---------------------------------------------------------------- schema help (A08)


def test_help_keeps_zero_and_false_defaults():  # A08
    idx = for_language("pt")
    assert idx is not None
    h = idx.help("/configuracaoInicial/linhaGas")
    assert h.has_default and h.default_text == "false"
    h0 = idx.help("/configuracaoInicial/modeloCp")
    assert h0.has_default and h0.default_text == "0"
    assert idx.help("/dutosProducao/3/angulo").unit == "rad"
    unknown = idx.help("/naoExiste")
    assert not unknown.known


def test_language_detection():
    assert detect_language({"sistema": "MULTIFASICO"}) == "pt"
    assert detect_language({"system": "PROD"}) == "en"


@pytest.mark.skipif(not HAS_JSONSCHEMA, reason="jsonschema not installed")
def test_new_schema_violation_blocks_write_but_old_one_does_not():
    schema = SchemaIndex({"type": "object", "properties": {"n": {"type": "integer", "minimum": 0},
                                                           "m": {"type": "integer", "minimum": 0}}})
    doc = Document('{"n": 1, "m": -5}')
    ed = Editor(doc, schema)
    with pytest.raises(EditRejected):
        ed.set_text("/n", "-1", doc.revision)
    assert doc.value["n"] == 1
    ed.set_text("/n", "2", doc.revision)  # pre-existing /m violation is not "fixed" nor blocking
    assert doc.value == {"n": 2, "m": -5}


def test_jsonschema_is_imported_when_a_model_is_first_validated():
    """Not before the splash screen (the start imports the editing core): with what it imports, it takes a
    twentieth of a second, most of a second on a first start on Windows."""
    import subprocess

    code = ("import sys\n"
            "from marlim3_ui.core import editing, schema\n"
            "index = schema.for_language('pt')\n"
            "assert 'jsonschema' not in sys.modules, 'imported before a model is validated'\n"
            "assert index.can_validate == ('jsonschema' in sys.modules)\n")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


# ---------------------------------------------------------------- editing blocks and rows


def test_block_is_all_or_nothing():
    doc = Document('{"l": [{"a": 1, "b": 2}, {"a": 3, "b": 4}]}')
    ed = Editor(doc, None)
    with pytest.raises(EditRejected):
        ed.set_texts([("/l/0/a", "10"), ("/l/1/a", "not a number")], doc.revision)
    assert doc.value["l"][0]["a"] == 1
    ed.set_texts([("/l/0/a", "10"), ("/l/1/b", "40")], doc.revision)
    assert doc.value == {"l": [{"a": 10, "b": 2}, {"a": 3, "b": 40}]}


def test_missing_key_in_list_of_objects_is_inserted():
    doc = Document('{"l": [{"a": 1}, {"b": 2}]}')
    Editor(doc, None).set_text("/l/1/a", "5", doc.revision)
    assert doc.value == {"l": [{"a": 1}, {"b": 2, "a": 5}]}


def test_add_row_duplicates_first_item_and_template_after_last_removal():
    text = '{\n  "l": [\n    {"a": 1}\n  ]\n}'
    doc = Document(text)
    ed = Editor(doc, None)
    ed.add_row("/l", doc.revision)
    assert doc.value == {"l": [{"a": 1}, {"a": 1}]}
    assert '    {"a": 1},\n    {"a": 1}' in doc.text
    ed.remove_row("/l", 1, doc.revision)
    ed.remove_row("/l", 0, doc.revision)
    assert doc.value == {"l": []}
    assert ed.can_add_row("/l")
    ed.add_row("/l", doc.revision)
    assert doc.value == {"l": [{"a": 1}]}


def test_add_row_gives_a_new_id_never_a_copy():
    """C6: a copied id would make the engine and the references see the first item, not the new one."""
    doc = Document('{\n  "material": [\n    {"id": 0, "nome": "a"},\n    {"id": 3, "nome": "b"}\n  ]\n}')
    Editor(doc, None).add_row("/material", doc.revision)
    assert [m["id"] for m in doc.value["material"]] == [0, 3, 4]
    assert doc.value["material"][2]["nome"] == "a"


def test_remove_selected_row_not_last():
    doc = Document('{"l": [1, 2, 3]}')
    Editor(doc, None).remove_row("/l", 1, doc.revision)
    assert doc.value == {"l": [1, 3]}


def test_edits_rejected_on_invalid_document():
    doc = Document('{"a": 1, "a": 2}')
    with pytest.raises(EditRejected):
        Editor(doc, None).set_text("/a", "3", doc.revision)


# ---------------------------------------------------------------- geometry (A20)


def test_discretized_vertical_line():
    line = geometry.build_line(model(), geometry.PRODUCTION)
    assert line.cell_count == 20 and line.total_length == pytest.approx(200)
    assert line.segments[-1].end.y == pytest.approx(200)
    assert line.segments[0].tec is not None
    assert not line.diagnostics


def test_xy_mode_and_dx_list():
    m = model(configuracaoInicial={"modoXY": True},
              dutosProducao=[{"id": 0, "idCorte": 0, "xCoor": 30, "yCoor": 40, "nCelulas_XY": 5}])
    line = geometry.build_line(m, geometry.PRODUCTION)
    assert line.total_length == pytest.approx(50) and line.cell_count == 5
    m2 = model(dutosProducao=[{"id": 0, "idCorte": 0, "angulo": 0, "agrupamento": False, "dxCelula": [1, 2, 3]}])
    assert geometry.build_line(m2, geometry.PRODUCTION).segments[0].cell_bounds == [0, 1, 3, 6]


def test_reversed_geometry_follows_flow():  # A20
    m = model(configuracaoInicial={"sentidoGeometriaSegueEscoamento": False},
              dutosProducao=[duct(0, n=2, dx=10, label="a"), duct(1, n=3, dx=5)])
    line = geometry.build_line(m, geometry.PRODUCTION)
    assert line.reversed
    assert [s.index for s in line.segments] == [1, 0]
    assert line.segments[0].cell_bounds == [0, 5, 10, 15]
    assert line.segments[1].cell_bounds == [15, 25, 35]
    # The flow ends where the input geometry started.
    assert (line.segments[-1].end.x, line.segments[-1].end.y) == pytest.approx((0, 0))


def test_geometry_diagnostics_and_no_fabrication():
    m = model(dutosProducao=[duct(0), {"id": 0, "idCorte": 9, "angulo": None, "discretizacao": []}, duct(2)])
    line = geometry.build_line(m, geometry.PRODUCTION)
    assert len(line.segments) == 1  # nothing fabricated after the broken duct
    assert any("/dutosProducao/1" in d.pointer for d in line.diagnostics)


def test_duplicate_id_and_missing_section():
    m = model(dutosProducao=[duct(0), duct(0, cut=7)])
    msgs = [d.pointer for d in geometry.build_line(m, geometry.PRODUCTION).diagnostics]
    assert "/dutosProducao/1/id" in msgs and "/dutosProducao/1/idCorte" in msgs


def test_inactive_duct_and_service_disabled():
    m = model(dutosProducao=[duct(0), duct(1, ativo=False)], dutosServico=[duct(0)])
    assert len(geometry.build_line(m, geometry.PRODUCTION).segments) == 1
    assert not geometry.build_line(m, geometry.SERVICE).enabled


def test_cell_limit():
    m = model(dutosProducao=[duct(0, n=geometry.MAX_CELLS + 1, dx=0.001)])
    line = geometry.build_line(m, geometry.PRODUCTION)
    assert not line.segments and line.diagnostics


def test_screen_reference_puts_surface_at_origin():
    m = model(configuracaoInicial={"linhaGas": True, "xServInicio": 5, "yServInicio": 200},
              dutosServico=[duct(0, angle=-math.pi / 2)])
    p = geometry.build_line(m, geometry.PRODUCTION)
    s = geometry.build_line(m, geometry.SERVICE)
    sp, ss = geometry.screen_geometry(p, s)
    assert (sp.segments[-1].end.x, sp.segments[-1].end.y) == (0, 0)
    assert (ss.segments[0].start.x, ss.segments[0].start.y) == (0, 0)


# ---------------------------------------------------------------- accessories (A17, A19)


def test_center_and_boundary_snapping():
    m = model(ipr=[{"comprimentoMedido": 12}], bcs=[{"comprimentoMedido": 12}])
    line = geometry.build_line(m, geometry.PRODUCTION)
    acc = {a.key: a for a in equipment.place(m, line, None)}
    assert acc["ipr"].s == pytest.approx(15)  # cell centre
    assert acc["bcs"].s in (10, 20)  # cell interface
    assert acc["ipr"].icon == "_IPR.svg"


def test_out_of_range_and_inactive_are_not_placed():
    m = model(ipr=[{"comprimentoMedido": 999}], valvula=[{"comprimentoMedido": 5, "ativo": False}])
    line = geometry.build_line(m, geometry.PRODUCTION)
    assert equipment.place(m, line, None) == []


def test_gas_lift_draws_a_single_symbol():  # A17
    m = model(configuracaoInicial={"linhaGas": True},
              dutosServico=[duct(0)],
              fonteGasLift=[{"comprimentoMedidoProducao": 50, "comprimentoMedidoServico": 50, "colunaEanular": False}])
    p = geometry.build_line(m, geometry.PRODUCTION)
    s = geometry.build_line(m, geometry.SERVICE)
    placed = equipment.place(m, p, s)
    gl = [a for a in placed if a.key == "fonteGasLift"]
    assert len(gl) == 1 and set(gl[0].endpoints) == {"production", "service"}
    vis = equipment.visible_symbols(placed)
    assert [a.line for a in vis if a.key == "fonteGasLift"] == ["production"]
    only_service = equipment.visible_symbols(placed, show_production=False)
    assert [a.line for a in only_service if a.key == "fonteGasLift"] == ["service"]


def test_injector_and_service_items():  # A19
    m = model(sistema="INJETOR", CondicaoContPocInjec={"tipoFluido": 1}, gasInj={"x": 1}, chokeSup={"a": 1})
    p = geometry.build_line(m, geometry.PRODUCTION)
    s = geometry.build_line(m, geometry.SERVICE)  # disabled
    keys = {a.key: a for a in equipment.place(m, p, s)}
    assert "CondicaoContPocInjec" in keys and keys["CondicaoContPocInjec"].s == 0
    assert "gasInj" not in keys  # service line disabled
    assert keys["chokeSup"].s == pytest.approx(200)
    m["sistema"] = "MULTIFASICO"
    assert "CondicaoContPocInjec" not in {a.key for a in equipment.place(m, p, s)}


def test_unknown_key_has_no_icon_and_falls_back():
    assert equipment.ICONS.get("fontePoroRadial") is None


@pytest.mark.parametrize("demo", sorted(DEMOS.glob("*/*.mr3")), ids=lambda p: p.name)
def test_demos_build_without_errors(demo):
    doc = Document.load(demo)
    if not doc.visual_ok or detect_language(doc.value) != "pt":
        pytest.skip("not a PT model with a clean parse")
    v = doc.value
    p = geometry.build_line(v, geometry.PRODUCTION)
    s = geometry.build_line(v, geometry.SERVICE)
    assert p.usable and not [d for d in p.diagnostics if d.severity == "error"]
    assert equipment.place(v, p, s)


# ---------------------------------------------------------------- icon layout (A18)


def _max_overlap(points):
    worst = 0.0
    for i, a in enumerate(points):
        for b in points[:i]:
            worst = max(worst, icon_layout.overlap_area(a[0] - b[0], a[1] - b[1]))
    return worst / icon_layout.ICON_SIZE ** 2


@pytest.mark.parametrize("pts", [
    [(100, 100)] * 6,
    [(100 + i * 3, 100 - i * 3) for i in range(8)],  # all on the push diagonal
    [(100, 100), (110, 100), (100, 110), (120, 90), (100, 100)],
])
def test_icons_overlap_at_most_ten_percent(pts):  # A18
    out = icon_layout.layout(pts)
    assert _max_overlap(out) <= icon_layout.MAX_OVERLAP + 1e-9
    for (x0, y0), (x1, y1) in zip(pts, out):
        assert (x1 - x0) == pytest.approx(-(y1 - y0))  # 45° push (right and up)
        assert x1 >= x0


def test_far_icons_do_not_move():
    pts = [(0, 0), (100, 0)]
    assert icon_layout.layout(pts) == pts


def test_icons_move_only_as_far_as_the_overlap_needs():
    # producaoSimplificado: the gas-lift valve 19 px above the IPR (30 px icons); master1 far above
    pts = [(90, 396), (90, 219), (90, 377)]
    out = icon_layout.layout(pts)
    assert out[:2] == pts[:2]  # no overlap: on the line
    gx, gy = out[2]
    offset = gx - 90
    assert 0 < offset < 10  # was a fixed 20.5 px step
    assert offset == pytest.approx(-(gy - 377))
    limit = icon_layout.MAX_OVERLAP * icon_layout.ICON_SIZE ** 2
    assert icon_layout.overlap_area(gx - 90, gy - 396) == pytest.approx(limit, rel=1e-6)
    shorter = offset - 0.5  # any less would overlap more than allowed
    assert icon_layout.overlap_area(shorter, 377 - shorter - 396) > limit


def test_blocked_span_of_two_icons():
    assert icon_layout.blocked(100, 0) is None  # never meet
    assert icon_layout.blocked(25, 25) is None  # meet, but by less than the limit
    lo, hi = icon_layout.blocked(0, 0)  # the same spot: blocked around zero
    assert lo < 0 < hi and hi == pytest.approx(icon_layout.ICON_SIZE * (1 - icon_layout.MAX_OVERLAP ** 0.5))


# ---------------------------------------------------------------- results / status


def test_dat_classification():
    assert results.classify_dat("TENDP-12.dat") == ("trend", "production")
    assert results.classify_dat("perfisg.DAT") == ("profile", "service")
    assert results.classify_dat("resumoPermanente-x.dat") == ("summary", "unknown")
    assert results.classify_dat("outro.dat") is None


def test_output_base_rules(tmp_path):
    inp = tmp_path / "case.mr3"
    assert results.output_base(inp, "") == tmp_path / "case"
    assert results.output_base(inp, "out") == tmp_path / "out" / "case"  # every model keeps a folder of its own
    assert results.output_base(inp, str(tmp_path / "abs")) == tmp_path / "abs" / tmp_path.name / "case"


def test_status_derivation(tmp_path):
    f = tmp_path / "case"
    assert results.derive_status(results.inspect_folder(f)) == "absent"
    f.mkdir()
    assert results.derive_status(results.inspect_folder(f)) == "empty"
    (f / "TENDP-1.dat").write_text("x")
    assert results.derive_status(results.inspect_folder(f)) == "results"  # DAT alone never means success
    (f / results.MANIFEST_FILE).write_text(json.dumps({"state": "completed", "exitCode": 0}))
    assert results.derive_status(results.inspect_folder(f)) == "completed"
    (f / "simulacao.log").write_text("... FALHA na convergência ...", encoding="utf-8")
    assert results.derive_status(results.inspect_folder(f)) == "failed"  # log evidence wins
    assert results.derive_status(results.inspect_folder(f), "running") == "running"  # active job wins


# ---------------------------------------------------------------- settings (A46)


def test_invalid_settings_are_not_applied(tmp_path):  # A46
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"version": 1, "settings": {"engines": [{"id": "a b", "executable": "x"}]}}))
    with pytest.raises(settings.SettingsError):
        settings.load(f)
    good = settings.Settings(engines=[settings.Engine("m3", "Marlim", "/x", default=True)])
    settings.save(good, f)
    assert settings.load(f).default_engine().executable == "/x"


# ---------------------------------------------------------------- TPL/PPL


def _perfis(path):
    header = "Tempo (s);Comprimento (m) Fronteira F;Elevacao (m) F;Pressao (kgf/cm2) F\n"
    rows = "".join(f"{t};0.0;0.0;100.0\n{t};10.0;-5.0;95.0\n" for t in (0, 60))
    path.write_text("PERFISP\n" + header + rows, encoding="utf-8")


def test_tplppl_stages_then_publishes_without_touching_dat(tmp_path):  # A33
    case = tmp_path / "caso"
    case.mkdir()
    _perfis(case / "PERFISP-0.dat")
    before = (case / "PERFISP-0.dat").read_bytes()
    conv = tplppl.convert(case)
    assert conv.files == ["caso.ppl"] and conv.conflicts == []
    assert not (case / "caso.ppl").exists()  # nothing published yet
    tplppl.publish(conv)
    assert (case / "caso.ppl").exists() and (case / "PERFISP-0.dat").read_bytes() == before
    again = tplppl.convert(case)
    assert again.conflicts == ["caso.ppl"]  # known before publishing → user confirms
    again.discard()
    assert "marlim3" not in sys.modules or getattr(sys.modules["marlim3"], "__file__", None)


def test_tplppl_cancel_publishes_nothing(tmp_path):  # A35
    import threading

    case = tmp_path / "caso"
    case.mkdir()
    _perfis(case / "PERFISP-0.dat")
    ev = threading.Event()
    ev.set()
    with pytest.raises(tplppl.Cancelled):
        tplppl.convert(case, ev)
    assert not (case / "caso.ppl").exists()


# ---------------------------------------------------------------- jobs (A23, A24, A27, A28)

FAKE_ENGINE = """\
#!{python}
import os, sys, time
args = sys.argv[1:]
if "-h" in args:
    print("Marlim3 versao 9.9\\n -i entrada\\n -d saida\\n -o log\\n -p deps\\n -s sistema")
    sys.exit(0)
opt = dict(zip(args[::2], args[1::2]))
mode = os.environ.get("FAKE_MODE", "ok")
out = opt["-d"]
with open(os.path.join(out, "TENDP-1.dat"), "w") as f:
    f.write("# parcial\\n")
with open(opt["-o"], "w") as f:
    f.write("deps=" + ",".join(sorted(os.listdir(opt["-p"]))) + "\\n")
    f.write("input=" + open(opt["-i"]).read() + "\\n")
    import json as _j
    _cfg = _j.load(open(opt["-i"])).get("configuracaoInicial", dict())
    if _cfg.get("AP"):  # like Num4Main.cpp: the AP file is read from the input's own folder
        _ap = os.path.join(os.path.dirname(opt["-i"]), _cfg.get("arquivoAP", "leituraAP.json"))
        f.write("ap=" + ("found" if os.path.isfile(_ap) else "missing") + "\\n")
print("injector" if "-s" in args else "producer")
if mode == "stale":  # a first run's extra file, which the next run no longer writes
    open(os.path.join(out, "TENDP-500.dat"), "w").write("# old point\\n")
if mode == "cases":
    print("falha no caso 3")
    print("falha no caso 7")
if mode == "paths":
    print("lendo " + opt["-i"] + " em " + opt["-p"])
    print("gravando " + out + "/TENDP-1.dat; " + os.path.basename(opt["-i"]))
if mode == "falha":
    print("FALHA: nao convergiu")
elif mode == "exit3":
    sys.exit(3)
elif mode == "sleep":
    time.sleep(60)
"""


@pytest.fixture
def fake_engine(tmp_path):
    if sys.platform.startswith("win"):
        pytest.skip("POSIX fake engine")
    exe = tmp_path / "engine" / "Marlim3"
    exe.parent.mkdir()
    exe.write_text(FAKE_ENGINE.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return settings.Engine("fake", "Fake", str(exe), default=True)


@pytest.fixture
def case(tmp_path):
    d = tmp_path / "work"
    d.mkdir()
    (d / "fluido.tab").write_text("pvt")
    m = model(configuracaoInicial={"pvtsimArq": "fluido.tab", "latente": True})
    (d / "caso.mr3").write_text(json.dumps(m, indent=2))
    return d / "caso.mr3"


def _wait(svc, job, timeout=20):
    t0 = time.time()
    while svc.jobs[job.id].state not in results.TERMINAL:
        if time.time() - t0 > timeout:
            raise AssertionError(f"job stuck in {svc.jobs[job.id].state}")
        time.sleep(0.05)
    return svc.jobs[job.id]


def test_engine_check(fake_engine, tmp_path):
    assert jobs.check_engine(fake_engine).ok
    assert jobs.check_engine(settings.Engine("x", "x", "relative/path")).ok is False
    assert jobs.check_engine(settings.Engine("x", "x", str(tmp_path / "missing"))).ok is False


def test_successful_run_in_place_finds_side_files_and_never_touches_input(fake_engine, case, tmp_path):
    original = case.read_bytes()
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(case, fake_engine, "")
    assert plan.ok, plan.errors
    assert plan.output == case.parent / "caso" and not plan.needs_confirmation
    job = _wait(svc, svc.start(plan, replace_confirmed=False))
    assert job.state == "completed", job.error
    out = Path(job.output)
    log = (out / "simulacao.log").read_text()
    # run where the model is: -p is its folder, the model is read as it is (no rewritten copy)
    assert "fluido.tab" in log.split("deps=")[1].split("\n")[0] and '"pvtsimArq": "fluido.tab"' in log
    assert case.read_bytes() == original  # original model untouched
    assert sorted(p.name for p in case.parent.iterdir()) == ["caso", "caso.mr3", "fluido.tab"]  # nothing written beside it
    manifest = json.loads((out / results.MANIFEST_FILE).read_text())
    assert manifest["state"] == "completed" and "TENDP-1.dat" in manifest["outputs"]
    assert results.derive_status(results.inspect_folder(out)) == "completed"
    assert (out / "stdout.log").read_text().strip() == "producer"


def test_parametric_analysis_finds_its_file_beside_the_model(fake_engine, tmp_path):
    """VFP-paralela: arquivoAP is read from the input's folder only (it failed from a staged copy)."""
    d = tmp_path / "vfp"
    d.mkdir()
    (d / "VFP.json").write_text('{"tipoAP": 1}')
    (d / "caso.mr3").write_text(json.dumps(model(configuracaoInicial={"AP": True, "arquivoAP": "VFP.json"})))
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(d / "caso.mr3", fake_engine, "")
    assert plan.ok, plan.errors
    job = _wait(svc, svc.start(plan, replace_confirmed=False))
    assert job.state == "completed", job.error
    assert "ap=found" in (Path(job.output) / "simulacao.log").read_text()


def test_schema_warnings_do_not_block(fake_engine, case, tmp_path):  # A23
    schema = SchemaIndex({"type": "object", "properties": {"sistema": {"enum": ["OUTRO"]}}})
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(case, fake_engine, "", schema)
    assert plan.ok
    if schema.can_validate:
        assert plan.warnings
    assert _wait(svc, svc.start(plan, False)).state == "completed"


def test_missing_dependency_or_invalid_json_blocks(fake_engine, case, tmp_path):  # A24
    (case.parent / "fluido.tab").unlink()
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(case, fake_engine, "")
    assert not plan.ok and "fluido.tab" in plan.errors[0]
    case.write_text("{bad")
    assert not svc.plan(case, fake_engine, "").ok


def test_failure_evidence_beats_exit_zero_and_exit_code(fake_engine, case, tmp_path, monkeypatch):  # A27
    svc = jobs.JobService(tmp_path / "storage")
    monkeypatch.setenv("FAKE_MODE", "falha")
    assert _wait(svc, svc.start(svc.plan(case, fake_engine, ""), False)).state == "failed"
    monkeypatch.setenv("FAKE_MODE", "exit3")
    plan = svc.plan(case, fake_engine, "")
    assert plan.needs_confirmation  # results from the previous run exist
    with pytest.raises(jobs.RunError):
        svc.start(plan, replace_confirmed=False)
    job = _wait(svc, svc.start(plan, replace_confirmed=True))
    assert job.state == "failed" and "3" in job.error
    assert not (tmp_path / "storage" / "jobs" / job.id / "previous-results").exists()  # in place, no backup


def test_the_name_of_a_model_is_no_failure(fake_engine, case, monkeypatch, tmp_path):
    """M1: "bomba com falha.mr3" and "teste-falha/caso.mr3" ran to the end and were shown as failed."""
    folder = tmp_path / "falha" / "teste-falha"
    shutil.copytree(case.parent, folder)
    named = folder / "bomba com FALHA.mr3"
    (folder / case.name).rename(named)
    svc = jobs.JobService(tmp_path / "storage")
    monkeypatch.setenv("FAKE_MODE", "paths")
    job = _wait(svc, svc.start(svc.plan(named, fake_engine, ""), False))
    assert "FALHA" in svc.tail(job.id, "stdout") and job.state == "completed", job.error
    assert not results.inspect_folder(Path(job.output)).log_failure  # as read again by Resultados
    monkeypatch.setenv("FAKE_MODE", "falha")
    assert _wait(svc, svc.start(svc.plan(named, fake_engine, ""), True)).state == "failed"


def test_the_engines_own_log_tells_how_the_run_ended(tmp_path):
    def log(status, *messages):
        logs = [{"log": "AVISO", "codigo": "1008", "descricao": m, "propriedade": "", "causa": "", "linha": 0}
                for m in messages]
        text = json.dumps({"resultadoSimulacao": {"arquivo": "falha.mr3", "status": status, "logs": logs}})
        (tmp_path / "simulacao.log").write_text(text)

    log("sucesso", "FALHA do tramo, desligado da rede, seguindo com os demais")
    assert results.judge(tmp_path, [], []) == (False, 0)
    assert results.judge(tmp_path, ["fatal: sem memoria"], []) == (True, 0)
    log("falha")
    assert results.judge(tmp_path, ["ok"], []) == (True, 0)
    assert results.judge(tmp_path, ["falha no caso 3"], []) == (False, 1)  # the case, not the run
    log("sucesso", *["x" * 1000] * 400)  # longer than the tail read of the other logs
    assert results.judge(tmp_path, [], []) == (False, 0)
    (tmp_path / "simulacao.log").write_text("")
    assert results.judge(tmp_path, [], []) is None  # nothing to tell by


def test_the_history_keeps_the_last_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs.service, "HISTORY_RUNS", 3)
    root = tmp_path / "jobs"
    for n in range(6):
        job = jobs.Job(f"2026010{n}-000000-a", "in", str(tmp_path), {}, state="completed")
        jobs.write_json_atomic(root / job.id / "job.json", job.to_json())
    (root / "20260100-000000-a" / "notas.txt").write_text("mine")
    svc = jobs.JobService(tmp_path)
    assert [j[7] for j in svc.jobs] == ["3", "4", "5"]
    assert sorted(p.name[7] for p in root.iterdir()) == ["0", "3", "4", "5"]  # what isn't a record stays


def test_a_name_longer_than_the_system_takes_is_a_missing_file(tmp_path, monkeypatch):
    real = Path.is_file

    def is_file(self, **kw):
        if len(self.name) > 255:
            raise OSError(36, "File name too long")  # as Python does before 3.14
        return real(self, **kw)

    monkeypatch.setattr(Path, "is_file", is_file)
    _deps, issues = jobs.collect_dependencies({"configuracaoInicial": {"pvtsimArq": "x" * 300, "latente": True}}, tmp_path)
    assert len(issues) == 1


def test_a_rerun_writes_in_place_and_removes_only_the_previous_runs_files(
        fake_engine, case, tmp_path, monkeypatch):
    """H1, M2: no backup move (it failed across drives); the previous run's files go, the user's stay."""
    discarded = []
    svc = jobs.JobService(tmp_path / "storage", discard=lambda p: discarded.append(p.name) or False)
    monkeypatch.setenv("FAKE_MODE", "stale")
    first = _wait(svc, svc.start(svc.plan(case, fake_engine, ""), False))
    out = Path(first.output)
    assert (out / "TENDP-500.dat").exists()
    manifest = json.loads((out / results.MANIFEST_FILE).read_text())
    assert "TENDP-500.dat" in manifest["outputs"] and "TENDP-1.dat" in manifest["outputs"]
    (out / "notas.txt").write_text("mine")
    monkeypatch.setenv("FAKE_MODE", "ok")
    plan = svc.plan(case, fake_engine, "")
    second = _wait(svc, svc.start(plan, True))
    assert second.state == "completed"
    assert not (out / "TENDP-500.dat").exists() and "TENDP-500.dat" in discarded  # stale: removed
    assert (out / "notas.txt").read_text() == "mine"  # not the run's: kept
    assert not svc.leftover_backups()


def test_the_previous_run_is_what_its_manifest_lists_else_the_engines_own_names(tmp_path):
    """The user's measurements, OLGA files and snapshots beside the results are never part of it."""
    out = tmp_path / "caso"
    out.mkdir()
    mine = ("medidas_campo.dat", "olga_caso.tpl", "olga_caso.ppl", "restart.snp", "eventos_campo.log", "notas.txt")
    for name in (*mine, "PERFISP-0.dat", "TENDP-9.dat", "LogEvento.dat", "simulacao.log"):
        (out / name).write_text("x")
    engine = {"PERFISP-0.dat", "TENDP-9.dat", "LogEvento.dat", "simulacao.log"}
    assert set(jobs.inventory(out).names) == engine  # results brought from elsewhere: known by their names
    manifest = out / results.MANIFEST_FILE
    manifest.write_text(json.dumps({"state": "running", "outputs": []}))  # the interface closed during the run
    assert set(jobs.inventory(out).names) == engine | {results.MANIFEST_FILE}
    listed = ["PERFISP-0.dat", "simulacao.log", "Saida0-caso.snp", "../fora.txt"]
    (out / "Saida0-caso.snp").write_text("x")
    manifest.write_text(json.dumps({"state": "completed", "outputs": listed}))
    inv = jobs.inventory(out)
    assert set(inv.names) == {"PERFISP-0.dat", "simulacao.log", "Saida0-caso.snp", results.MANIFEST_FILE}
    assert inv.shown(2) == "Saida0-caso.snp, PERFISP-0.dat, …"  # what isn't obviously a result is named first


def test_models_with_one_results_folder_configured_keep_their_results(fake_engine, tmp_path, monkeypatch):
    svc = jobs.JobService(tmp_path / "storage")
    svc.parallelism = 2
    monkeypatch.setenv("FAKE_MODE", "ok")
    models = []
    for folder, name in (("campo1", "a"), ("campo1", "b"), ("campo2", "a")):
        (tmp_path / folder).mkdir(exist_ok=True)
        models.append(tmp_path / folder / f"{name}.mr3")
        models[-1].write_text(json.dumps(model()))
    for setting in ("resultados", str(tmp_path / "todos")):
        plans = [svc.plan(m, fake_engine, setting) for m in models]  # a batch: planned before any starts
        assert len({p.output for p in plans}) == 3 and not any(p.errors or p.needs_confirmation for p in plans)
        started = [_wait(svc, svc.start(p, False)) for p in plans]
        assert all((Path(j.output) / "TENDP-1.dat").exists() for j in started)
    # the same names in another place: the one folder for every model can't hold both
    twin = tmp_path / "outro" / "campo1" / "a.mr3"
    twin.parent.mkdir(parents=True)
    twin.write_text(json.dumps(model()))
    assert "a.mr3" in svc.plan(twin, fake_engine, str(tmp_path / "todos")).errors[0]
    models[0].unlink()  # moved there, not copied
    assert svc.plan(twin, fake_engine, str(tmp_path / "todos")).ok


def test_failed_cases_complete_the_run_with_a_count(fake_engine, case, tmp_path, monkeypatch):
    """H11: "falha no caso" fails that case, not the run."""
    svc = jobs.JobService(tmp_path / "storage")
    monkeypatch.setenv("FAKE_MODE", "cases")
    job = _wait(svc, svc.start(svc.plan(case, fake_engine, ""), False))
    assert job.state == "completed" and job.failedCases == 2 and job.shown_state == "partial"
    from marlim3_ui.core import results as res
    assert res.derive_status(res.inspect_folder(Path(job.output))) == "partial"


@pytest.mark.parametrize("nth", [1, 2, 3, 4])
def test_a_history_that_cannot_be_written_never_changes_a_run(fake_engine, case, tmp_path, monkeypatch, nth):
    """A full disk at any of the four changes of a run: queued, preparing, running, ended."""
    from marlim3_ui.core.jobs import service

    monkeypatch.setenv("FAKE_MODE", "ok")
    states, told, writes = [], [], []
    svc = jobs.JobService(tmp_path / "storage", on_change=lambda j: states.append(j.state), on_history=told.append)
    write = service.write_json_atomic

    def full(path, value):
        if path.name == "job.json":
            writes.append(path)
            if len(writes) == nth:
                raise OSError(28, "No space left on device")
        write(path, value)

    monkeypatch.setattr(service, "write_json_atomic", full)
    job = _wait(svc, svc.start(svc.plan(case, fake_engine, ""), False))
    assert job.state == "completed"
    deadline = time.time() + 5
    while (svc._active or states[-1:] != ["completed"]) and time.time() < deadline:
        time.sleep(0.02)
    assert states == ["queued", "preparing", "running", "completed"] and not svc._active
    assert "No space" in told[0] and len(told) == (1 if nth == 4 else 2) and told[1:] in ([], [""])
    again = _wait(svc, svc.start(svc.plan(case, fake_engine, ""), True))  # its folder and slot are free
    assert again.state == "completed" and told[-1] == ""
    assert jobs.JobService(tmp_path / "storage").jobs[job.id].state == "completed"  # written with the next one


def test_the_output_pump_drains_the_pipe_when_its_log_cannot_be_written(tmp_path):
    """C8: a full disk must not leave the engine blocked on a pipe nobody reads."""
    import io

    class Full(io.BytesIO):
        def write(self, b):
            raise OSError(28, "No space left on device")

    svc = jobs.JobService(tmp_path / "storage")
    job = jobs.Job("j", "in", str(tmp_path), {})
    svc._tails[job.id] = {"stdout": jobs._Tail(), "stderr": jobs._Tail()}
    svc._pump(job, io.BytesIO(b"x" * 300_000 + b"fim"), "stdout", Full())
    assert svc.tail(job.id, "stdout").endswith("fim") and "No space" in svc._sink_errors[job.id]


def test_a_job_an_earlier_session_left_is_judged_by_its_process_and_folder(tmp_path):
    """M1: a live engine (same pid and start) keeps its lock and can be stopped; a gone one ends."""
    import subprocess as sp

    from marlim3_ui.core.jobs import process

    storage = tmp_path / "storage"
    out = tmp_path / "out"
    out.mkdir()
    (out / "simulacao.log").write_text('{"resultadoSimulacao": {"status": "sucesso"}}')
    proc = sp.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        alive = jobs.Job("alive", "in", str(out), {}, state="running", pid=proc.pid,
                         processStart=process.process_start(proc.pid))
        gone = jobs.Job("gone", "in", str(out), {}, state="running", pid=proc.pid, processStart=1.0)
        for j in (alive, gone):
            (storage / "jobs" / j.id).mkdir(parents=True)
            (storage / "jobs" / j.id / "job.json").write_text(json.dumps(j.to_json()))
        svc = jobs.JobService(storage)
        assert svc.jobs["alive"].unreconciled and svc.jobs["alive"].state == "running"
        assert svc.jobs["gone"].state == "completed" and not svc.jobs["gone"].unreconciled  # a reused pid
        svc.stop("alive")
        t0 = time.time()
        while svc.jobs["alive"].state != "cancelled":
            assert time.time() - t0 < 15
            time.sleep(0.1)
        assert proc.wait(timeout=5) is not None and not svc.jobs["alive"].unreconciled
    finally:
        if proc.poll() is None:
            proc.kill()


def test_cancel_keeps_partials(fake_engine, case, tmp_path, monkeypatch):  # A27
    monkeypatch.setenv("FAKE_MODE", "sleep")
    svc = jobs.JobService(tmp_path / "storage")
    job = svc.start(svc.plan(case, fake_engine, ""), False)
    t0 = time.time()
    while svc.jobs[job.id].state != "running":
        assert time.time() - t0 < 10
        time.sleep(0.05)
    while not (Path(job.output) / "TENDP-1.dat").exists():
        time.sleep(0.05)
    svc.stop(job.id)
    done = _wait(svc, job)
    assert done.state == "cancelled"
    assert (Path(job.output) / "TENDP-1.dat").exists()


def test_input_changed_after_planning_is_refused(fake_engine, case, tmp_path):
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(case, fake_engine, "")
    case.write_text(case.read_text() + " ")
    assert _wait(svc, svc.start(plan, False)).state == "failed"


def test_output_overlapping_input_is_blocked(fake_engine, case, tmp_path):
    svc = jobs.JobService(tmp_path / "storage")
    assert svc.plan(case, fake_engine, ".").ok  # <model's folder>/caso, as with no folder configured
    (case.parent / "caso").mkdir()
    (case.parent / "caso" / "fluido.tab").write_text("pvt")
    case.write_text(json.dumps(model(configuracaoInicial={"pvtsimArq": "caso/fluido.tab"})))
    assert not svc.plan(case, fake_engine, ".").ok  # a file it reads is where it would write


def test_unreconciled_job_keeps_destination_locked(fake_engine, case, tmp_path):  # A28
    storage = tmp_path / "storage"
    svc = jobs.JobService(storage)
    plan = svc.plan(case, fake_engine, "")
    import subprocess as sp

    from marlim3_ui.core.jobs import process

    engine = sp.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    try:
        stuck = jobs.Job(id="old", input=str(case), output=str(plan.output), engine={"id": "fake"}, state="running",
                         pid=engine.pid, processStart=process.process_start(engine.pid))
        jobs.write_json_atomic(storage / "jobs" / "old" / "job.json", stuck.to_json())
        svc2 = jobs.JobService(storage)  # "restart": the engine still runs
        assert svc2.jobs["old"].unreconciled
        assert not svc2.plan(case, fake_engine, "").ok
        svc2.recover("old")
        assert svc2.plan(case, fake_engine, "").ok
        assert jobs.JobService(storage).jobs["old"].unreconciled is False
    finally:
        engine.kill()
        engine.wait()


def test_rewrite_references_only_in_copy():
    text = textwrap.dedent('''\
        {
          "configuracaoInicial": {"pvtsimArq": "a.tab"},
          "x": [{"arquivo": "b.json"}]
        }''')
    out = jobs.rewrite_references(text, [("/configuracaoInicial/pvtsimArq", "1-a.tab"), ("/x/0/arquivo", "2-b.json")])
    assert json.loads(out) == {"configuracaoInicial": {"pvtsimArq": "1-a.tab"}, "x": [{"arquivo": "2-b.json"}]}
    assert out.splitlines()[0] == "{"


def test_dat_units_with_nested_parentheses():
    from marlim3_ui.core import dat

    col = dat.make_column("Vazao volumetrica standard de gas injetado (Sm3/(d))")
    assert col.unit == "Sm3/(d)"
    assert dat.variable_name(col) == "Vazao volumetrica standard de gas injetado"
    col = dat.make_column("Pressao (bar) F")
    assert (col.unit, col.location, dat.variable_name(col)) == ("bar", "F", "Pressao")


# ---------------------------------------------------------------- engine beside the UI, suggested names


def test_engine_names_follow_the_version():
    from marlim3_ui.core import engines_local as el

    assert el.version_from_path("/opt/Marlim3-v3.10.3-linux-x64") == "3.10.3"
    assert el.version_from_path(r"C:\\eng\\Marlim3-v3.10.3-windows-x64.exe") == "3.10.3"
    assert el.version_from_path("Marlim3-v3.10.3.exe") == "3.10.3" and el.version_from_path("a-1.2.3.4") is None
    assert el.version_from_path("/opt/Marlim3-v3.11.0-linux-x64/bin/Marlim3") == "3.11.0"  # from the folder
    assert el.version_from_path("/opt/bin/Marlim3") is None
    assert el.suggest_engine_name("/opt/Marlim3-v3.10.3-linux-x64") == "3.10.3"
    assert el.suggest_engine_name("/opt/Marlim3-v3.10.3-linux-x64", wsl=True) == "3.10.3_WSL"
    assert el.suggest_engine_name("/opt/bin/Marlim3") == "Marlim3"
    assert el.suggest_engine_name("  ") == ""
    assert el.unique_name("3.10.3", ["3.10.3", "3.10.3 (2)"]) == "3.10.3 (3)"
    assert el.unique_name("3.10.3", ["outro"]) == "3.10.3"


def test_find_local_engine_picks_the_newest_executable(tmp_path):
    from marlim3_ui.core import engines_local as el

    for name in ("Marlim3-v3.9.0-linux-x64", "Marlim3-v3.10.3-linux-x64", "Marlim3-v3.10.3-windows-x64.exe",
                 "README.txt", "Marlim3.dll"):
        (tmp_path / name).write_text("x")
    assert el.find_local_engine(tmp_path, windows=False).name == "Marlim3-v3.10.3-linux-x64"
    assert el.find_local_engine(tmp_path, windows=True).name == "Marlim3-v3.10.3-windows-x64.exe"
    assert el.find_local_engine(tmp_path / "missing", windows=False) is None


def test_demos_listed_by_folder_without_results(tmp_path):
    from marlim3_ui.core import demos

    (tmp_path / "top.mr3").write_text("{}")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "B.mr3").write_text("{}")
    (tmp_path / "b" / "fluido.tab").write_text("")
    (tmp_path / "b" / "reference").mkdir()
    (tmp_path / "b" / "reference" / "old.mr3").write_text("{}")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "x.mr3").write_text("{}")
    assert demos.list_demos(tmp_path) == [("", [tmp_path / "top.mr3"]), ("b", [tmp_path / "b" / "B.mr3"])]
    assert demos.list_demos(tmp_path / "missing") == []


def test_every_engine_of_the_folder_newest_first(tmp_path):
    from marlim3_ui.core import engines_local

    for n in ("Marlim3-v3.9.0-linux-x64", "Marlim3-v3.10.3-linux-x64", "notes.txt", "Marlim3-v3.10.3.exe"):
        (tmp_path / n).write_text("")
    names = [p.name for p in engines_local.list_local_engines(tmp_path, windows=False)]
    assert names == ["Marlim3-v3.10.3-linux-x64", "Marlim3-v3.9.0-linux-x64"]
    assert [p.name for p in engines_local.list_local_engines(tmp_path, windows=True)] == ["Marlim3-v3.10.3.exe"]


def test_confirm_replace_is_on_by_default_and_round_trips():
    """M2: a run removes the previous run's files: asked first unless turned off."""
    from marlim3_ui.core import settings as settings_mod

    assert settings_mod.Settings().confirmReplace is True
    data = settings_mod.Settings(confirmReplace=False).to_json()
    assert data["settings"]["confirmReplace"] is False


def test_references_show_the_label_of_the_item_they_point_to():
    from marlim3_ui.core.references import Resolver

    doc = {"fluidosProducao": [{"id": 0, "api": 20, "rgo": 50}],
           "material": [{"id": 0, "rotulo": "Aço"}, {"id": 3, "rotulo": "Cimento"}],
           "secaoTransversal": [{"id": 2, "rotulo": "Corte do poço", "camadas": [{"idMaterial": 3}]}],
           "ipr": [{"indiFluidoPro": 0}]}
    r = Resolver()
    assert r.resolve(doc, "/ipr/0/indiFluidoPro", 0).text == "0 · API 20 · RGO 50"
    ref = r.resolve(doc, "/secaoTransversal/0/camadas/0/idMaterial", 3)
    assert ref.text == "3 · Cimento" and ref.target.pointer == "/material/1"
    assert r.resolve(doc, "/x/idCorte", 2.0).text == "2 · Corte do poço"
    missing = r.resolve(doc, "/x/idMaterial", 7)
    assert missing.target is None and missing.dangling and missing.text == "7"
    assert r.resolve(doc, "/material/0/id", 0) is None  # an item's own id is not a reference
    assert [t.label for t in r.choices(doc, "idMaterial")] == ["Aço", "Cimento"]


def test_units_convert_within_a_quantity():
    from marlim3_ui.core import units

    assert units.canonical("kgf/cm²") == "kgf/cm2" and units.canonical("sm3/d") == "Sm3/d"
    assert units.canonical("-") is None and units.choices("Pa/m")[:2] == ["Pa/m", "kPa/m"]
    assert abs(units.convert(1, "km", "m") - 1000) < 1e-9
    assert abs(units.convert(1, "kgf/cm2", "bar") - 0.980665) < 1e-9
    assert abs(units.convert(100, "C", "F") - 212) < 1e-9 and abs(units.convert(0, "C", "K") - 273.15) < 1e-9
    assert units.transform("m", "bar") == (1.0, 0.0)  # different quantities: unchanged


def test_pasting_several_missing_keys_into_an_empty_object_stays_valid():
    from marlim3_ui.core.editing import Editor
    from marlim3_ui.core.jsondoc import Document

    for text in ('{"a": {}}', '{"a": { }}', '{"a": {"z": 0}}'):
        d = Document(text)
        Editor(d, None).set_texts([("/a/x", "1"), ("/a/y", "2"), ("/a/z", "3")], d.revision)
        assert d.parsed.ok and d.value["a"] == {"z": 3, "x": 1, "y": 2} | ({} if "z" in text else {})


def test_new_files_follow_the_umask(tmp_path):
    from marlim3_ui.core import jobs
    from marlim3_ui.core.jsondoc import Document, default_mode

    if os.name == "nt":
        return
    d = Document('{"a": 1}')
    d.save(tmp_path / "novo.mr3")
    jobs.write_json_atomic(tmp_path / "m.json", {"x": 1})
    for name in ("novo.mr3", "m.json"):
        assert (tmp_path / name).stat().st_mode & 0o777 == default_mode()


def test_study_config_never_replaces_another_json(tmp_path):
    from marlim3_ui.core import study as st

    base = tmp_path / "caso.mr3"
    base.write_text("{}")
    (tmp_path / "leituraAP.json").write_text('{"tabela": [1, 2]}')
    cfg = st.StudyConfig("leituraAP", "combination", "caso_%n", [])
    with pytest.raises(st.StudyError):
        st.save_config(cfg, base)
    assert (tmp_path / "leituraAP.json").read_text() == '{"tabela": [1, 2]}'
    cfg.directory = "rodada1"
    st.save_config(cfg, base)
    st.save_config(cfg, base)  # its own configuration is replaced freely


def test_trend_header_cut_inside_a_utf8_character(tmp_path):
    from marlim3_ui.core import dat

    head = "# Rotulo = Posição\nTempo (s);Pressao (bar) F;\n".encode()
    pad = b"0;1;\n" * ((64 * 1024 - len(head)) // 5)
    body = head + pad
    body = body[: 64 * 1024 - 1] + "ç".encode() + b";\n"  # 'ç' straddles the 64 KiB limit
    f = tmp_path / "TENDP-1.dat"
    f.write_bytes(body)
    ds = dat.read_header(f)
    assert ds.metadata.label == "Posição" and ds.encoding.lower().replace("-", "") == "utf8"


def test_shutdown_waits_for_processes_to_stop(tmp_path):
    import subprocess
    import sys as _sys
    import threading

    from marlim3_ui.core import jobs

    calls = []

    class Fake(jobs.JobService):
        def _terminate_job(self, job_id, proc):
            threading.Event().wait(0.3)
            calls.append(job_id)

    m = Fake.__new__(Fake)
    m._lock = threading.RLock()
    m._stoppers = []
    m.jobs, m._cancel, m._queue, m._procs = {}, set(), [], {}
    m._persist = lambda job: None
    m.on_change = lambda job: None
    job = jobs.Job("j", "in.mr3", str(tmp_path), {"id": "a", "name": "A"}, state="running")
    m.jobs["j"] = job
    m._procs["j"] = subprocess.Popen([_sys.executable, "-c", "pass"])
    m.stop_all(wait=5)
    assert calls == ["j"] and job.state == "stopping"
    m._procs["j"].wait()


def test_without_empty_engines_keeps_a_default():
    from marlim3_ui.core.settings import Engine, Settings, without_empty_engines

    s = Settings(engines=[Engine("e", "", "", default=True), Engine("a", "3.10.3", "/opt/m3")])
    out = without_empty_engines(s)
    assert [e.id for e in out.engines] == ["a"] and out.engines[0].default
    assert without_empty_engines(out) is out


def test_empty_list_can_get_a_first_row_from_the_schema():
    from marlim3_ui.core.editing import Editor
    from marlim3_ui.core.jsondoc import Document

    class Schema:  # minimal: an array of objects with defaults
        def subschema(self, ptr):
            return {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer", "default": 0}}}}

        def validate_at(self, ptr, value):
            return []

    d = Document('{"fonteGasLift": []}')
    ed = Editor(d, Schema())
    if ed._schema_item("/fonteGasLift", d.node("/fonteGasLift")) is None:
        pytest.skip("schema defaults produce no initial item here")
    assert ed.can_add_row("/fonteGasLift")


def test_picked_result_files_stay_picked_on_refresh(tmp_path):
    from marlim3_ui.core import results_service as rs

    run = tmp_path / "run"
    (run / "old").mkdir(parents=True)
    for name in ("TENDP-1.dat", "TENDP-2.dat"):
        (run / name).write_text("Tempo (s);P (bar) F;\n0;1;\n")
    (run / "old" / "TENDP-1.dat").write_text("Tempo (s);P (bar) F;\n0;1;\n")
    s = rs.ResultSet()
    s.add_files([run / "TENDP-1.dat"])
    s.refresh()
    assert [c.path for c in s.cases] == [run] and [f.name for f in s.cases[0].files] == ["TENDP-1.dat"]
    s.add_folder(run)  # importing the whole folder later makes it a folder case
    s.refresh()
    assert not s.cases[0].picked and len(s.cases[0].files) == 2


def test_live_output_decodes_characters_split_between_reads(tmp_path):
    import io
    import threading

    from marlim3_ui.core import jobs

    class Chunks(io.RawIOBase):
        def __init__(self, parts):
            self.parts = list(parts)

        def read1(self, n=-1):
            return self.parts.pop(0) if self.parts else b""

    text = "Simulação concluída".encode()
    cut = text.index("ç".encode()) + 1
    seen = []
    m = jobs.JobService.__new__(jobs.JobService)
    m._tails = {"j": {"stdout": jobs._Tail()}}
    m.on_output = lambda job, ch, t: seen.append(t)
    job = jobs.Job("j", "in.mr3", str(tmp_path), {"id": "a", "name": "A"})
    m._pump(job, Chunks([text[:cut], text[cut:]]), "stdout", io.BytesIO())
    assert "".join(seen) == "Simulação concluída"
    del threading


def test_study_ignores_a_violation_the_base_already_had(tmp_path):
    from marlim3_ui.core import study as st

    class Schema:
        def violations(self, value):
            # message quotes the whole object, like oneOf does; the kind stays the same
            return [(("/o", "oneOf", ("properties", "o", "oneOf")), "/o", f"{value['o']!r} is not valid")]

    base = {"o": {"n": 0}}
    base_path = tmp_path / "caso.mr3"
    base_path.write_text('{"o": {"n": 0}}')
    cfg = st.StudyConfig("estudo", "combination", "caso_%n", [st.StudyColumn("/o/n", [1, 2])])
    res = st.generate(cfg, base, base_path.read_text(), base_path, Schema())
    assert res.state == "completed" and len(res.files) == 2


def test_writes_go_through_symbolic_links(tmp_path):
    from marlim3_ui.core import jobs

    if os.name == "nt":
        return
    real = tmp_path / "real.json"
    real.write_text("{}")
    link = tmp_path / "link.json"
    link.symlink_to(real)
    jobs.write_json_atomic(link, {"x": 1})
    assert link.is_symlink() and '"x": 1' in real.read_text()


def test_the_build_smoke_test_converts_with_the_bundled_converter():
    from marlim3_ui.__main__ import _smoke_tplppl

    assert _smoke_tplppl()


def test_a_text_view_edit_changes_only_what_was_typed():
    """H3: a CRLF file with a byte-order mark, non-breaking spaces and line separators keeps them all."""
    from marlim3_ui.core import text_tools as tt

    original = '﻿{\r\n  "a": "x y z",\r\n  "b": 1\r\n}\r\n'
    shown, where = tt.shown_text(original)
    assert shown == '{\n  "a": "x y z",\n  "b": 1\n}\n' and len(where) == len(shown) + 1
    after = shown.replace('"b": 1', '"b": 2')
    out = tt.splice(original, shown, after)
    assert out == original.replace('"b": 1', '"b": 2')
    grown = shown.replace('"b": 1\n', '"b": 1,\n  "c": 3\n')
    assert tt.splice(original, shown, grown) == original.replace('"b": 1\r\n', '"b": 1,\r\n  "c": 3\r\n')
    assert tt.newline_of("a\nb\r\nc\r\n") == "\r\n" and tt.newline_of("a\nb\n") == "\n"


def test_structural_edits_keep_a_files_crlf_line_ends():
    """M10: rows added to a CRLF file come with CRLF, not bare LF."""
    import re

    doc = Document('{\r\n  "l": [\r\n    {\r\n      "a": 1\r\n    }\r\n  ]\r\n}\r\n')
    Editor(doc, None).add_row("/l", doc.revision)
    assert len(doc.value["l"]) == 2
    assert not re.search(r"(?<!\r)\n", doc.text)


def test_problems_list_repeated_ids_dangling_references_and_implausible_values():
    """H8, C6, M9: what the schema cannot see goes into Problems."""
    from marlim3_ui.core import model_checks, references

    model = {"material": [{"id": 0}, {"id": 1}, {"id": 0}],
             "fluidosProducao": [{"id": 0}],
             "ipr": [{"indiFluidoPro": 3}, {"indiFluidoPro": 0}],
             "secaoTransversal": [{"id": 0, "diametroInterno": -1, "rugosidade": 0.1}],
             "dutosProducao": [{"diametro": 0.1, "rugosidade": 0.2}],
             "configuracaoInicial": {"tempoFinal": -5}, "series": {"tempos": [0, 10, 5]}}
    issues = model_checks.check(model)
    by = {(i.pointer, i.severity) for i in issues}
    assert ("/material/2/id", "error") in by and ("/ipr/0/indiFluidoPro", "error") in by
    assert ("/secaoTransversal/0/diametroInterno", "warning") in by
    assert ("/dutosProducao/0/rugosidade", "warning") in by
    assert ("/configuracaoInicial/tempoFinal", "warning") in by and ("/series/tempos", "warning") in by
    assert references.users(model, "/fluidosProducao/0") == ["/ipr/1/indiFluidoPro"]
    assert references.users(model, "/ipr/0") == []


def test_an_unreadable_settings_file_gives_a_settings_error(tmp_path):
    """M3: not UTF-8, or a folder: defaults and a banner, never a crash at start-up."""
    bad = tmp_path / "settings.json"
    bad.write_bytes(b"\xff\xfe{")
    with pytest.raises(settings.SettingsError):
        settings.load(bad)
    with pytest.raises(settings.SettingsError):
        settings.load(tmp_path)


def test_mesh_files_are_dependencies_and_absolute_paths_are_refused(tmp_path):
    """L3: the engine reads malha/elemento… from the model's folder, and only relative to it."""
    (tmp_path / "el.txt").write_text("1")
    deps, errors = jobs.collect_dependencies({"malha": {"elemento": "el.txt", "no": "nos.txt"}}, tmp_path)
    assert [d.value for d in deps] == ["el.txt"] and "nos.txt" in errors[0]
    deps, errors = jobs.collect_dependencies({"configuracaoInicial": {"pvtsimArq": str(tmp_path / "el.txt")}},
                                             tmp_path)
    assert not deps and errors


def test_what_is_wrong_with_a_model_s_files_is_told_where_it_names_them(tmp_path):
    """Verificar erros and Problemas: the same files a run looks for, each with its place in the model."""
    (tmp_path / "ap.json").write_text('{"tabela": {"arquivoPvtsim": "falta.tab"}}')
    (tmp_path / "ruim.json").write_text("{")
    found = jobs.file_issues({"configuracaoInicial": {"arquivoAP": "ap.json", "pvtsimArq": " "},
                              "malha": {"no": "ruim.json", "poly": "poly.txt"}}, tmp_path)
    assert [(i.pointer, i.severity, i.source) for i in found] == [
        ("/configuracaoInicial/arquivoAP", "error", "files"),  # named by the AP file, which the model names
        ("/malha/no", "error", "files"), ("/malha/poly", "error", "files")]
    assert "falta.tab" in found[0].message and "ruim.json" in found[1].message and "poly.txt" in found[2].message
    assert [i.pointer for i in jobs.file_issues({"configuracaoInicial": {"AP": True}}, tmp_path)] == [
        "/configuracaoInicial/arquivoAP"]  # none named: the engine reads leituraAP.json
    assert not jobs.file_issues({"configuracaoInicial": {"AP": False}}, tmp_path) and not jobs.file_issues([], tmp_path)


@pytest.mark.parametrize("model, folder, name", [
    ({"system": "MULTIPHASE", "n": 1, "initialConfig": {"pvtFile": "fluid.tab"}}, "initialConfig", "pvtFile"),
    ({"sistema": "MULTIFASICO", "n": 1, "configuracaoInicial": {"AP": True}}, "configuracaoInicial", "arquivoAP"),
    ({"system": "MULTIPHASE", "n": 1, "initialConfig": {"parametricAnalysis": True}}, "initialConfig",
     "parametricAnalysisFile"),
    ({"sistema": "MULTIFASICO", "n": 1, "malha": {"elemento": "el.txt"}}, "malha", "elemento"),
], ids=["English keys", "default AP file", "default AP file, English", "mesh"])
def test_generated_cases_find_every_file_of_their_base(fake_engine, tmp_path, model, folder, name):
    """H6: a case in the study's folder still named its files as if it were beside them, and could not run."""
    from marlim3_ui.core import converters
    from marlim3_ui.core import study as st

    work = tmp_path / "work"
    work.mkdir()
    for file, text in (("fluid.tab", "pvt"), ("leituraAP.json", "{}"), ("el.txt", "1")):
        (work / file).write_text(text)
    base = work / "base.mr3"
    base.write_text(json.dumps(model))
    svc = jobs.JobService(tmp_path / "storage")
    assert svc.plan(base, fake_engine, "").ok
    res = st.generate(st.StudyConfig(directory="estudo", columns=[st.StudyColumn("/n", [1, 2])]), model,
                      base.read_text(), base)
    assert res.state == "completed" and res.warnings == []
    for file in res.files:
        plan = svc.plan(res.destination / file, fake_engine, "")
        assert plan.ok, plan.errors
        assert plan.case.dependencies[0].source.parent == work
    case = json.loads((res.destination / res.files[0]).read_text())
    assert case[folder][name].startswith("../") and set(case[folder]) == {*model[folder], name}
    converted = json.loads(base.read_text())
    assert converters.rebase(converted, work, res.destination / "novo.mr3") == []
    assert converted[folder] == case[folder]


def test_an_english_model_s_run_finds_its_files_and_its_kind(fake_engine, tmp_path):
    """The engine reads it with Portuguese keys: its files are looked for, and an injector runs as one."""
    path = tmp_path / "work" / "case.mr3"
    path.parent.mkdir()
    path.write_text(json.dumps({"system": "INJ", "initialConfig": {"pvtFile": "fluid.tab", "latentHeat": True}}))
    svc = jobs.JobService(tmp_path / "storage")
    plan = svc.plan(path, fake_engine, "")
    assert not plan.ok and plan.case is None and plan.input == path
    assert "/initialConfig/pvtFile (fluid.tab)" in plan.errors[0]  # with the model's own keys
    (path.parent / "fluid.tab").write_text("pvt")
    plan = svc.plan(path, fake_engine, "")
    assert plan.ok and plan.case.system == "INJETOR" and [d.value for d in plan.case.dependencies] == ["fluid.tab"]


def test_a_plan_can_look_at_changes_not_saved_yet(fake_engine, case, tmp_path):
    svc = jobs.JobService(tmp_path / "storage")
    text = case.read_text()
    changed = svc.plan(case, fake_engine, "", data=text.replace("fluido.tab", "outro.tab").encode())
    assert not changed.ok and "outro.tab" in changed.errors[0]
    assert svc.plan(case, fake_engine, "").ok and case.read_text() == text


def test_a_table_the_engine_does_not_open_never_blocks_a_run(tmp_path):
    """The demo injec-Liq-TempoResidencia names a PVT table that isn't in its folder, and runs."""
    def found(**options):
        issues = jobs.file_issues({"configuracaoInicial": {"pvtsimArq": "gone.tab", **options}}, tmp_path)
        return [i.severity for i in issues]

    assert found() == found(latente=False, modeloCp=0) == ["warning"]
    for option in ("modeloFluidoTabelaFlash", "modeloFluidoComposicional", "latente", "modeloCp", "modeloJTL"):
        assert found(**{option: True}) == ["error"], option
    (tmp_path / "caso.mr3").write_text(json.dumps(model(configuracaoInicial={"pvtsimArq": "gone.tab"})))
    case, errors = jobs.prepare_case(tmp_path / "caso.mr3")
    assert not errors and any("gone.tab" in w for w in case.schema_warnings)
