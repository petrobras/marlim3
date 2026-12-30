"""Full-specification core of the PySide6 interface: results, study, structure, settings, batch.

Test names carry the acceptance IDs (A01…A48) of the interface's original functional specification.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from marlim3_ui.core import ambient, dat, geometry, jobs, results_service, schema_defaults, settings
from marlim3_ui.core import study as st
from marlim3_ui.core import summary
from marlim3_ui.core.editing import Editor, EditRejected, TreeClipboard, copy_payload, plan_paste
from marlim3_ui.core.jsondoc import Document
from marlim3_ui.core.schema import SchemaIndex

from marlim3_ui.tests.test_ui_core import FAKE_ENGINE, _wait, case, fake_engine, model  # noqa: F401 - fixtures

HAS_JSONSCHEMA = SchemaIndex({}).can_validate


# ---------------------------------------------------------------- DAT


TREND = (
    "# Versao 3.10.3 # arquivo = C:\\casos\\poço #2\\caso base.mr3\n"
    "# Comprimento a partir do Fundo de Poco (m) = 1250,5\n"
    "# Rotulo = PDG\n"
    "# Indice da Celula = 42\n"
    "Tempo (s);Pressao (kgf/cm2) F;Temperatura (C) C;Vazao de Oleo (Sm3/d) C;\n"
    "0;2.105D+02;85,5;1.2E3;\n"
    "0,5;210,25;85.4;1.21e+03;\n"
    "1.5;2.1d2;8.53D1;.5;\n"
    "2,5;abc;85.2;1200;\n"
    "3.5;209.5;85.1;\n"
    "10;209;85;1.19E+03;\n"
)


def test_dat_trend_parsing_metadata_and_partial_rows():
    ds = dat.parse(TREND, "TENDP-1.dat")
    assert (ds.kind, ds.line) == ("trend", "production")
    md = ds.metadata
    assert md.input_path == "C:\\casos\\poço #2\\caso base.mr3"  # '#' inside the path is kept
    assert md.length == 1250.5 and md.label == "PDG" and md.cell_index == 42 and md.version == "3.10.3"
    assert ds.label == "PDG"
    assert [c.unit for c in ds.columns] == ["s", "kgf/cm2", "C", "Sm3/d"]
    assert [c.location for c in ds.columns] == ["", "F", "C", "C"]
    assert ds.rows[0] == [0, 210.5, 85.5, 1200]
    assert ds.rows[2] == [1.5, 210, 85.3, 0.5]
    assert len(ds.rows) == 4 and ds.incomplete_rows == 2 and ds.partial


def test_dat_truncated_and_cp1252(tmp_path):
    ds = dat.parse("Tempo (s);P (bar) F\n0;1\n60;2\n120;2", "TENDP.dat")
    assert ds.partial and len(ds.rows) == 2 and ds.incomplete_rows == 1  # cut final line is not data
    f = tmp_path / "TENDP-a.dat"
    f.write_bytes("# Rótulo = Válvula\r\nTempo (s);Pressão (bar) F\r\n0;1\r\n".encode("cp1252"))
    ds = dat.read(f)
    assert ds.encoding == "windows-1252" and ds.label == "Válvula" and not ds.partial
    assert ds.columns[1].name == "Pressão (bar) F"


def test_dat_unknown_name_and_format():
    assert dat.parse("x", "other.dat").error
    assert dat.parse("hello world\n", "TENDP.dat").error


def test_dat_summary_metrics_and_csv(tmp_path):
    text = ("# Versao 3.10.3 # arquivo = C:\\c.mr3\nComprimento (m);Pressao (kgf/cm2);\n0;250;\n1000;200;\n"
            "Vazao de oleo = 1234,5 Sm3/d\nRGO = 150\nFração \"água\", total = 0.25 -\n")
    ds = dat.parse(text, "resumoPermanente.dat")
    assert ds.kind == "summary" and len(ds.rows) == 2 and not ds.partial
    assert [(m.label, m.value, m.unit) for m in ds.metrics][:2] == [("Vazao de oleo", 1234.5, "Sm3/d"), ("RGO", 150, "")]
    dat.write_csv(tmp_path / "s.csv", dat.csv_rows(ds))
    data = (tmp_path / "s.csv").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")  # Excel reads the accents
    csv = data.decode("utf-8-sig")
    assert csv.startswith("Comprimento (m);Pressao (kgf/cm2)\r\n0;250\r\n")
    assert "Metric;Value\r\n" in csv and '"Fração ""água"", total (-)";0.25\r\n' in csv


def test_dat_classification_and_natural_order():
    assert dat.classify("perfisg-1.5.DAT") == dat.Identity("profile", "service", "1.5")
    assert dat.classify("resumoPermanente.dat").kind == "summary"
    assert dat.classify("TENDX.dat") is None
    names = ["PERFISP-10.dat", "PERFISP-2.dat", "PERFISP-1.5.dat"]
    assert sorted(names, key=dat.natural_key) == ["PERFISP-1.5.dat", "PERFISP-2.dat", "PERFISP-10.dat"]


PROFILE = ("# Passo de tempo = 0 # arquivo = /x/caso.mr3\n"
           "Comprimento (m) Fronteira F; Comprimento (m) Centro Volume C; Tempo (s) ; Pressao (kgf/cm2) C;\n"
           "0 ; 50 ; 1.53 ; 120 ;\n100 ; 150 ; 1.53 ; 118 ;\n0 ; 50 ; 3.25 ; 121 ;\n100 ; 150 ; 3.25 ; 119 ;\n")


def test_profile_index_and_instant_loading(tmp_path):  # A31
    f = tmp_path / "PERFISP-1.dat"
    f.write_text(PROFILE)
    idx = dat.index_profile_file(f)
    assert [i.time for i in idx.instants] == [1.53, 3.25] and not idx.partial
    ds = dat.load_instant(f, 3.25)
    assert ds.rows == [[0, 50, 3.25, 121], [100, 150, 3.25, 119]]
    assert results_service.nearest_instant([1.53, 3.25], 2.0) == 1.53
    assert results_service.nearest_instant([1.53, 3.25], 3.0) == 3.25


ENGINE_HEAD = ("# Passo de tempo = 0 # Posicao ANM= 0 # data e hora 1/1/2026 # Versao 3.1 # arquivo = C:/x/caso.mr3\n"
               " Comprimento (m) Fronteira F; Comprimento (m) Centro Volume C; Tempo (s) ; Pressao (bar) C;"
               " Temperatura (C) C; id do duto; Elevacao (m) F; Elevacao (m) C;\n")


def _engine_rows(t, cells=3, fmt="{:20.13g}"):
    """Rows as the engine writes them: each value padded, then " ; "."""
    def row(s):
        values = (s * 10, s * 10 + 5, t, 150 - s / 7 + t / 3, 60.25 - s, 1, -s * 1.5, -s * 1.5 - 0.75)
        return " ; ".join(fmt.format(v) for v in values) + " ; \n"

    return "".join(row(s) for s in range(cells))


PLAIN_PROFILES = {  # read at once (numpy)
    "engine": ENGINE_HEAD + _engine_rows(10) + "\n",
    "crlf": (ENGINE_HEAD + _engine_rows(10)).replace("\n", "\r\n"),
    "several instants": ENGINE_HEAD + _engine_rows(0) + _engine_rows(1.5) + _engine_rows(3.25),
    "a time again later": ENGINE_HEAD + _engine_rows(0) + _engine_rows(1) + _engine_rows(0),
    "no last separator": PROFILE.replace(" ;\n", "\n"),
    "exponents": ENGINE_HEAD + _engine_rows(1e5, fmt="{:.6e}") + "  \n\t\n",
    "rows before the header": "1 ; 2 ;\n" + PROFILE,
    "small": PROFILE,
}
CAREFUL_PROFILES = {  # read line by line, as before
    "comma decimals": PROFILE.replace("1.53", "1,53"),
    "fortran exponents": PROFILE.replace("120", "1.2D+02"),
    "nan cell": PROFILE.replace("118", "nan"),
    "nan time": PROFILE.replace("0 ; 50 ; 3.25", "0 ; 50 ; nan"),
    "overflow": PROFILE.replace("121", "1e400"),
    "cut last line": PROFILE[:-4],
    "comment between rows": PROFILE.replace("100 ; 150 ; 1.53", "# x\n100 ; 150 ; 1.53"),
    "short row": PROFILE.replace("100 ; 150 ; 1.53 ; 118 ;", "100 ; 1.53 ; 118 ;"),
    "empty cell": PROFILE.replace("118 ;", " ;"),
    "two numbers in a cell": PROFILE.replace("118", "11 8"),
    "no time column": "# Tempo (s) = 7\nComprimento (m) F; Pressao (bar) C;\n0 ; 1 ;\n10 ; 2 ;\n",
    "header only": ENGINE_HEAD,
    "no header": "# x\n",
    "accented header": PROFILE.replace("Pressao", "Pressão"),
}


def _same(a, b):
    """Datasets, indexes and rows equal, NaN equal to NaN."""
    return repr(a) == repr(b)


@pytest.mark.parametrize("name", [*PLAIN_PROFILES, *CAREFUL_PROFILES])
def test_profile_values_read_at_once_match_the_line_by_line_reading(tmp_path, monkeypatch, name):
    plain = name in PLAIN_PROFILES
    f = tmp_path / "PERFISP-1.dat"
    f.write_bytes((PLAIN_PROFILES if plain else CAREFUL_PROFILES)[name].encode("utf-8"))
    index = dat.index_profile_file(f)
    times = [i.time for i in index.instants]
    loaded = [dat.load_instant(f, t) for t in times]
    ds = dat.read(f)
    ranges = {}
    for j, col in enumerate(ds.columns):  # what the fixed scale read before: every row, finite values
        values = [r[j] for r in ds.rows if j < len(r) and math.isfinite(r[j])]
        if values:
            ranges[col.name] = (min(values), max(values))
    if plain:  # the line-by-line reading is not used
        monkeypatch.setattr(dat, "index_profile", lambda *a: pytest.fail("read line by line"))
    pv = dat.read_profile_values(f)
    assert _same(pv.index, index)
    assert [_same(dat.instant_dataset(f, pv, t), want) for t, want in zip(times, loaded)] == [True] * len(times)
    assert pv.ranges == ranges
    monkeypatch.undo()
    missing = dat.instant_dataset(f, pv, 99.0)
    assert _same(missing, dat.load_instant(f, 99.0)) and missing.error and missing.partial
    assert pv.nbytes == sum(len(r) for d in loaded for r in d.rows) * 8


def test_profile_values_of_a_missing_file(tmp_path):
    f = tmp_path / "PERFISP-1.dat"
    pv = dat.read_profile_values(f)
    assert pv.index.partial and pv.index.error and pv.values == [] and pv.ranges == {}
    assert _same(dat.instant_dataset(f, pv, 0.0), dat.load_instant(f, 0.0))


def _case(folder, *times, line="P"):
    folder.mkdir(parents=True, exist_ok=True)
    for t in times:
        (folder / f"PERFIS{line}-{t}.dat").write_text(ENGINE_HEAD + _engine_rows(t))
    return results_service.CaseFolder(folder, sorted(folder.iterdir(), key=lambda p: dat.natural_key(p.name)))


def test_profile_store_reads_each_file_once_until_it_changes(tmp_path):
    run = _case(tmp_path / "c", 0, 10, 20)
    store = results_service.ProfileStore()
    ps = store.profiles(run, "production")
    assert ps.times == [0, 10, 20] and ps.where[10] == run.path / "PERFISP-10.dat" and store.reads == 3
    assert ps.ranges["Pressao (bar) C"] == pytest.approx((150 - 2 / 7, 150 + 20 / 3))  # the whole run, every file
    assert ps.nearest(14) == 10 and ps.nearest(15) == 10 and ps.nearest(16) == 20 and ps.nearest(-5) == 0
    assert "Tempo (s)" in ps.columns and len(ps.columns) == 8
    assert store.profiles(run, "production") is ps and store.reads == 3  # nothing changed: nothing read
    assert store.profiles(run, "service").times == [] and store.reads == 3
    f = run.path / "PERFISP-10.dat"
    shown = store.peek(run, f, 10)  # in memory: no file read
    assert _same(shown, dat.load_instant(f, 10)) and store.reads == 3
    st = f.stat()
    f.write_text(ENGINE_HEAD + _engine_rows(10, cells=4))
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))  # a coarse clock: the same time, another size
    (run.path / "PERFISP-30.dat").write_text(ENGINE_HEAD + _engine_rows(30))  # a run writing on
    run.files.append(run.path / "PERFISP-30.dat")
    ps = store.profiles(run, "production")
    assert store.reads == 5 and ps.times == [0, 10, 20, 30]  # only the changed and the new file
    assert len(store.peek(run, f, 10).rows) == 4
    assert store.peek(run, f, 99) is not None and store.peek(run, f, 99).error  # not an instant of the file
    store.retain([])
    assert len(store) == 0 and store.memory_used == 0 and store.peek(run, f, 10) is None


def test_profile_store_gives_back_memory_past_its_budget(tmp_path):
    run = _case(tmp_path / "c", *range(6))
    one = dat.read_profile_values(run.files[0]).nbytes
    store = results_service.ProfileStore(memory=2 * one)
    ps = store.profiles(run, "production")
    assert ps.times == list(range(6)) and store.reads == 6 and store.memory_used == 2 * one
    first = run.files[0]
    assert store.peek(run, first, 0) is None  # given back: the files read last are kept
    assert store.peek(run, run.files[5], 5) is not None
    shown = store.get(run, first, 0)  # read again, and kept
    assert _same(shown, dat.load_instant(first, 0)) and store.reads == 7
    assert store.peek(run, first, 0) is not None and store.memory_used == 2 * one
    assert store.peek(run, run.files[4], 4) is None  # the least recently used one gave its place
    other = _case(tmp_path / "d", 0)
    store.profiles(other, "production")
    store.retain([other.key])  # the first run is no longer shown
    assert len(store) == 1 and store.peek(run, run.files[5], 5) is None and store.memory_used == one
    tiny = results_service.ProfileStore(memory=one // 2)  # not even one file fits: each instant is read when shown
    tiny.profiles(run, "production")
    assert tiny.memory_used == 0 and tiny.peek(run, first, 0) is None
    assert _same(tiny.get(run, first, 0), shown) and tiny.memory_used == 0


def test_two_views_asking_at_once_read_the_files_once(tmp_path, monkeypatch):
    run = _case(tmp_path / "c", *range(6))
    real = results_service._file_bytes
    monkeypatch.setattr(results_service, "_file_bytes", lambda p: time.sleep(0.02) or real(p))
    store = results_service.ProfileStore()
    sets = []
    views = [threading.Thread(target=lambda: sets.append(store.profiles(run, "production"))) for _ in range(2)]
    for v in views:
        v.start()
    for v in views:
        v.join()
    assert store.reads == 6 and sets[0] is sets[1] and sets[0].times == list(range(6))


def test_profile_store_reads_ahead_where_opening_files_is_slow(tmp_path, monkeypatch):
    run = _case(tmp_path / "c", *range(12))
    readers = []  # the thread opening each file
    real = results_service._file_bytes

    def slow(path):  # a network folder: each file takes 10 ms to open
        readers.append(threading.current_thread())
        time.sleep(0.01)
        return real(path)

    monkeypatch.setattr(results_service, "_file_bytes", slow)
    store = results_service.ProfileStore()
    ps = store.profiles(run, "production")
    assert ps.times == list(range(12)) and store.reads == 12
    here = threading.current_thread()
    assert readers[:8] == [here] * 8 and here not in readers[8:]  # then read ahead by other threads
    assert _same(store.peek(run, run.files[11], 11), dat.load_instant(run.files[11], 11))


def test_result_set_accumulates_without_duplicates(tmp_path):  # A29
    a, b = tmp_path / "a", tmp_path / "b" / "sub"
    a.mkdir()
    b.mkdir(parents=True)
    (a / "TENDP-1.dat").write_text(TREND)
    (b / "PERFISP-0.dat").write_text(PROFILE)
    (b / "notes.txt").write_text("x")
    rs = results_service.ResultSet()
    rs.add_folder(a)
    rs.add_folder(tmp_path)  # contains a again and b/sub
    rs.add_folder(a)
    assert [c.path for c in rs.cases] == [a, b]
    assert [len(c.files) for c in rs.cases] == [1, 1]
    rs.add_files([a / "TENDP-1.dat"])
    assert len(rs.cases[0].files) == 1


def test_trend_positions_match_by_name_then_label_then_length(tmp_path):
    def case_dir(name, file, label, length):
        d = tmp_path / name
        d.mkdir()
        hdr = f"# Rotulo = {label}\n" + (f"# Comprimento (m) = {length}\n" if length is not None else "")
        (d / file).write_text(hdr + "Tempo (s);P (bar) F\n0;1\n")
        return results_service.CaseFolder(d, [d / file])

    c1 = case_dir("c1", "TENDP-100.dat", "PDG", 100)
    c2 = case_dir("c2", "TENDP-100.dat", "outro", 101)  # another mesh: same file name
    c3 = case_dir("c3", "TENDP-7.dat", "PDG", None)  # the label
    c4 = case_dir("c4", "TENDP-8.dat", "x", 100.3)  # the length, within half a metre
    c5 = case_dir("c5", "TENDP-9.dat", "y", 103)  # nothing: left out, and named
    per = [results_service.trend_positions(c, "production") for c in (c1, c2, c3, c4, c5)]
    chosen = per[0][0]
    assert [p.case for p in results_service.match_positions(per, chosen)] == [c1, c2, c3, c4]
    assert results_service.unmatched(per, chosen) == [c5]


def test_split_trend_point_is_read_as_one(tmp_path):
    """H13: header in TENDP-864.dat, data in TENDP-864.175.dat (the engine's names differ)."""
    (tmp_path / "TENDP-864.dat").write_text("# Comprimento (m) = 864.175\nTempo (s);P (bar) F\n")
    (tmp_path / "TENDP-864.175.dat").write_text("0;1\n10;2\n")
    folder = results_service.CaseFolder(tmp_path, sorted(tmp_path.iterdir()))
    positions = results_service.trend_positions(folder, "production")
    assert [p.file.name for p in positions] == ["TENDP-864.dat"]  # the data file is not a position of its own
    ds = dat.read_trend(positions[0].file)
    assert ds.rows == [[0, 1], [10, 2]] and [c.name for c in ds.columns] == ["Tempo (s)", "P (bar) F"]
    assert dat.read_trend(tmp_path / "TENDP-864.175.dat").rows == []  # alone it stays unreadable


def test_parametric_files_stay_out_of_profiles_and_trends(tmp_path):
    names = ["PERFISP-seqAP-1-0.dat", "PERFISP-1.dat", "TENDP-AP-3.dat", "TENDP-3.dat"]
    for n in names:
        (tmp_path / n).write_text("x\n")
    folder = results_service.CaseFolder(tmp_path, [tmp_path / n for n in names])
    assert [f.name for f in folder.of("profile")] == ["PERFISP-1.dat"]
    assert [f.name for f in folder.of("trend")] == ["TENDP-3.dat"]


def test_nan_cells_keep_their_row():
    """H5: the engine writes nan or inf for a failed value; the row stays, the cell is NaN."""
    ds = dat.parse("Tempo (s);P (bar) F\n0;1\n1;nan\n2;-inf\n3;4\n", "TENDP-1.dat")
    assert len(ds.rows) == 4 and ds.bad_cells == 2 and math.isnan(ds.rows[1][1])
    assert ds.incomplete_rows == 0


def test_cut_last_line_of_a_profile_is_not_data(tmp_path):
    """C10: a profile line cut inside its last number is neither indexed nor drawn."""
    f = tmp_path / "PERFISP-1.dat"
    f.write_text("Tempo (s);Comprimento (m);P (bar) F\n0;0;98.7;\n0;10;97.5;\n5;0;98.7;\n5;10;9")
    idx = dat.index_profile_file(f)
    assert idx.partial and [i.time for i in idx.instants] == [0, 5] and idx.instants[1].rows == 1
    assert dat.load_instant(f, 5).rows == [[5, 0, 98.7]]


def test_mixed_encodings_decode_line_by_line():
    """M12: one ANSI path line leaves the UTF-8 column names readable."""
    data = "# arquivo = C:\\Usuários\n".encode("cp1252") + "Pressão (bar) A\n".encode()
    text, enc = dat.decode(data)
    assert "Usuários" in text and "Pressão (bar) A" in text and enc == "mixed"


def test_shown_dataset_converts_each_column_once():
    """C9: the same values as converting one by one, for a large table in well under a second."""
    from marlim3_ui.core import unit_system as us

    rows = "".join(f"{i};{1 + i * 0.1};{20 + i * 0.001}\n" for i in range(50_000))
    ds = dat.parse("Tempo (s);Pressao (bar) A;Temperatura (C) B\n" + rows, "TENDP-1.dat")
    system = us.UnitSystem("field")
    start = time.perf_counter()
    shown = us.shown_dataset(ds, system)
    assert time.perf_counter() - start < 2.0
    for r in (0, 1234, 49_999):
        assert shown.rows[r][1] == system.to_display(ds.rows[r][1], "bar", "Pressao")
        assert shown.rows[r][2] == system.to_display(ds.rows[r][2], "C", "Temperatura")


# ---------------------------------------------------------------- study


BASE = {"a": 1, "b": 2, "c": 3, "d": 4, "s": "x",
        "secao": [{"rugosidade": 10}, {"rugosidade": "10"}, {"rugosidade": 20}, {"filho": {"rugosidade": 10}}]}


def test_study_combination_2x3_order():  # A36
    cfg = st.StudyConfig(columns=[st.StudyColumn("/a", [1, 2]), st.StudyColumn("/b", [5, 6, 7])])
    p = st.plan(cfg, BASE, "base.mr3")
    assert p.total == 6
    assert [c.values for c in p.page(0)] == [[1, 5], [1, 6], [1, 7], [2, 5], [2, 6], [2, 7]]


def test_study_mixed_blocks_and_validation():  # A37
    cols = [st.StudyColumn("/a", [1, 2]), st.StudyColumn("/b", [5, 6], "grouped"),
            st.StudyColumn("/c", [7, 8, 9]), st.StudyColumn("/d", [0, 1, 2], "grouped")]
    p = st.plan(st.StudyConfig(mode="mixed", columns=cols), BASE, "b.mr3")
    assert [c.indices for c in p.page(0)] == [[0, 0, 0, 0], [0, 0, 1, 1], [0, 0, 2, 2],
                                              [1, 1, 0, 0], [1, 1, 1, 1], [1, 1, 2, 2]]
    cols[1].values = [5]
    with pytest.raises(st.StudyError):
        st.plan(st.StudyConfig(mode="mixed", columns=cols), BASE, "b.mr3")
    with pytest.raises(st.StudyError):
        st.plan(st.StudyConfig(mode="grouped", columns=[st.StudyColumn("/a", [1]), st.StudyColumn("/b", [1, 2])]),
                BASE, "b")


def test_study_total_is_exact_for_huge_products():
    cols = [st.StudyColumn(f"/x{i}", list(range(1000))) for i in range(8)]
    base = {f"x{i}": 0 for i in range(8)}
    p = st.plan(st.StudyConfig(columns=cols), base, "b.mr3")
    assert p.total == 1000**8
    assert p.case(p.total - 1).indices == [999] * 8


@pytest.mark.parametrize("count,first", [(9, "b_1.mr3"), (10, "b_01.mr3"), (100, "b_001.mr3")])
def test_study_n_width(count, first):  # A38
    p = st.plan(st.StudyConfig(columns=[st.StudyColumn("/a", list(range(count)))]), BASE, "b.mr3")
    assert p.case(0).name == first


def test_study_name_tokens_and_errors():  # A39
    cfg = st.StudyConfig(nameTemplate="%b-%k1=%v1-%%-%n",
                         columns=[st.StudyColumn("/secao/0/rugosidade", [[1, 2], [3]])])
    assert st.plan(cfg, {"secao": [{"rugosidade": [0]}]}, "base.mr3").case(0).name == "base-rugosidade=1,2-%-1.mr3"
    for bad in ("%x", "%k2", "a/b", "%"):
        with pytest.raises(st.StudyError):
            st.plan(st.StudyConfig(nameTemplate=bad, columns=[st.StudyColumn("/a", [1])]), BASE, "b")
    dup = st.plan(st.StudyConfig(nameTemplate="caso", columns=[st.StudyColumn("/a", [1, 2])]), BASE, "b")
    with pytest.raises(st.StudyError, match="%n"):
        dup.page(0)
    for name in ("CON", "nul.x", "a.", "a ", "x" * 201):
        assert st.name_issue(name)
    assert st.sanitize('a<b>:"c"/d') == "a_b___c__d"


def test_study_sequences():  # A40, A41
    assert st.solve_sequence(1, 5, 3, None)[0] == [1, 3, 5]
    assert st.solve_sequence(3, 1, None, -1)[0] == [3, 2, 1]
    assert st.solve_sequence(None, 1, 11, "0.1")[0][:3] == [0, 0.1, 0.2]
    assert st.solve_sequence(0, None, 4, 0.1)[0] == [0, 0.1, 0.2, 0.3]
    assert st.solve_sequence(2, 2, 1, None)[0] == [2]
    assert st.solve_sequence(5, 5, 3, None)[0] == [5, 5, 5]
    for bad in ({"start": 0, "end": 1, "step": 0.3}, {"start": 0, "end": 1, "count": 2.5},
                {"start": 0, "end": -1, "step": 1}, {"start": 1, "end": 2, "count": 1},
                {"start": 0, "end": 1}, {"start": 0, "end": 1, "count": 200000},
                {"start": 0, "end": 1, "step": 0}):
        with pytest.raises(st.StudyError):
            st.solve_sequence(**bad)


def test_study_match_numbers_only_and_base_untouched():  # A42
    base = json.loads(json.dumps(BASE))
    targets = st.find_matches(base, "RUGO", "10")
    assert targets == ["/secao/0/rugosidade", "/secao/3/filho/rugosidade"]
    col = st.StudyColumn(targets[0], [11, 12], match=st.Match("rugosidade", 10), targets=targets)
    p = st.plan(st.StudyConfig(columns=[col]), base, "b.mr3")
    doc = st.apply_case(base, p.targets, p.config, [1])
    assert doc["secao"][0]["rugosidade"] == 12 and doc["secao"][3]["filho"]["rugosidade"] == 12
    assert doc["secao"][1]["rugosidade"] == "10" and base == BASE
    with pytest.raises(st.StudyError):
        st.find_matches(base, "rugo", "not json")


def test_study_rejects_overlapping_targets_and_type_mismatch():  # A43
    for cols in ([st.StudyColumn("/secao/0", [{}]), st.StudyColumn("/secao/0/rugosidade", [1])],
                 [st.StudyColumn("/a", [1]), st.StudyColumn("/a", [2])],
                 [st.StudyColumn("/a", ["texto"])]):
        with pytest.raises(st.StudyError):
            st.plan(st.StudyConfig(columns=cols), BASE, "b")


def test_study_config_old_and_new_roundtrip(tmp_path):  # A44
    old = {"diretorio": "estudos\\rodada1", "modo": "agrupado",
           "colunas": [{"chave": "secao\\0\\rugosidade", "valores": [1, 2]}, {"key": "/a", "values": [3, 4]}]}
    cfg = st.normalize_config(old)
    assert cfg.mode == "grouped" and cfg.columns[0].path == "/secao/0/rugosidade" and cfg.nameTemplate == ""
    base = tmp_path / "base.mr3"
    base.write_text("{}")
    cfg.columns[1].match = st.Match("a", 1)
    cfg.columns[1].targets = ["/a"]
    saved = st.save_config(cfg, base)
    assert saved.name == "rodada1.json"
    again = st.load_config(saved)
    assert st.config_to_json(again) == st.config_to_json(cfg)
    with pytest.raises(st.StudyError):
        st.normalize_config({"version": 7, "columns": []})


def test_study_generation_and_new_violation(tmp_path):  # A45
    base_path = tmp_path / "base.mr3"
    base = {"sistema": "MULTIFASICO", "n": 1, "configuracaoInicial": {"pvtsimArq": "fluido.tab"}}
    text = json.dumps(base)
    base_path.write_text(text)
    (tmp_path / "fluido.tab").write_text("pvt")
    cfg = st.StudyConfig(directory="estudo", columns=[st.StudyColumn("/n", [1, 2, 3])])
    seen = []
    res = st.generate(cfg, base, text, base_path, progress=lambda i, n, name: seen.append(name))
    assert res.state == "completed" and res.files == ["base_1.mr3", "base_2.mr3", "base_3.mr3"] == seen
    gen = json.loads((tmp_path / "estudo" / "base_2.mr3").read_text())
    assert gen["n"] == 2 and gen["configuracaoInicial"]["pvtsimArq"] == "../fluido.tab"
    man = json.loads((tmp_path / "estudo" / st.MANIFEST).read_text())
    assert man["state"] == "completed" and man["total"] == "3" and not man["partial"]
    assert (tmp_path / "estudo.json").is_file() and json.loads(base_path.read_text()) == base
    with pytest.raises(st.StudyExists):  # its files are there already
        st.generate(cfg, base, text, base_path)
    if HAS_JSONSCHEMA:
        schema = SchemaIndex({"type": "object", "properties": {"n": {"type": "integer", "maximum": 2}}})
        cfg2 = st.StudyConfig(directory="e2", columns=[st.StudyColumn("/n", [1, 2, 3])])
        res = st.generate(cfg2, base, text, base_path, schema)
        assert res.state == "failed" and res.files == ["base_1.mr3", "base_2.mr3"]
        assert json.loads((tmp_path / "e2" / st.MANIFEST).read_text())["state"] == "failed"


def test_study_cancel_keeps_partial_files(tmp_path):
    import threading

    base_path = tmp_path / "b.mr3"
    base_path.write_text('{"n": 0}')
    ev = threading.Event()

    def progress(i, n, name):
        if i == 2:
            ev.set()

    res = st.generate(st.StudyConfig(columns=[st.StudyColumn("/n", list(range(10)))]), {"n": 0}, '{"n": 0}',
                      base_path, cancel=ev, progress=progress)
    assert res.state == "cancelled" and len(res.files) == 2
    man = json.loads((res.destination / st.MANIFEST).read_text())
    assert man["cancelled"] and man["partial"]


def test_study_column_values_from_grid():
    assert st.column_values(["1", "2.5", "", ""], 1) == [1, 2.5]
    with pytest.raises(st.StudyError):
        st.column_values(["2,5"], 1)  # a comma is no decimal separator
    assert st.column_values(["1,2", "3"], [0]) == [[1, 2], [3]]
    with pytest.raises(st.StudyError):
        st.column_values(["1", "", "3"], 1)


# ---------------------------------------------------------------- schema initial values


def test_schema_initial_values():  # A14
    sch = {"type": "object", "required": ["id"], "properties": {
        "id": {"type": "integer", "minimum": 3},
        "nome": {"type": "string"},
        "ativo": {"type": "boolean", "default": True},
        "tipo": {"enum": ["A", "B"]},
        "vazao": {"type": "number", "exclusiveMinimum": 0, "multipleOf": 0.5},
        "lista": {"type": "array", "minItems": 2, "items": {"type": "boolean"}},
    }}
    assert schema_defaults.initial_value(sch) == {"id": 3, "ativo": True}
    props = sch["properties"]
    assert schema_defaults.initial_value(props["tipo"]) == "A"
    assert schema_defaults.initial_value(props["vazao"]) == 0.5
    assert schema_defaults.initial_value(props["lista"]) == [False, False]
    with pytest.raises(schema_defaults.NoInitialValue):
        schema_defaults.initial_value({"description": "?"})
    opts = schema_defaults.missing_properties(sch, {"id": 1, "nome": "x"})
    assert [o.key for o in opts] == ["ativo", "tipo", "vazao", "lista"]


def test_root_add_lists_only_objects():
    sch = {"properties": {"a": {"type": "object"}, "b": {"type": "array", "items": {"type": "object"}},
                          "c": {"type": "string"}, "d": {"type": "array", "items": {"type": "number"}}}}
    assert [o.key for o in schema_defaults.missing_properties(sch, {}, root_objects_only=True)] == ["a", "b"]


# ---------------------------------------------------------------- structure, copy/paste


def _doc(value) -> tuple[Document, Editor]:
    d = Document(json.dumps(value, indent=2) + "\n")
    return d, Editor(d, None)


def test_toggle_active_only_with_boolean_ativo():  # A15
    d, ed = _doc({"ipr": [{"ativo": True, "x": 1}, {"x": 2}], "o": {"ativo": "sim"}})
    assert ed.can_toggle("/ipr/0") and not ed.can_toggle("/ipr/1") and not ed.can_toggle("/o")
    ed.toggle_active("/ipr/0", d.revision)
    assert d.value["ipr"][0] == {"ativo": False, "x": 1}
    with pytest.raises(EditRejected):
        ed.toggle_active("/ipr/1", d.revision)


def test_insert_remove_and_formatting():
    d, ed = _doc({"a": {"x": 1}, "l": [1]})
    ed.insert("/a", "y", {"k": [1, 2]}, d.revision)
    ed.insert("/l", None, 2, d.revision)
    assert d.value == {"a": {"x": 1, "y": {"k": [1, 2]}}, "l": [1, 2]}
    assert '\n      "k": [' in d.text  # indented like the document
    ed.remove("/a/x", d.revision)
    ed.remove("/l/0", d.revision)
    assert d.value == {"a": {"y": {"k": [1, 2]}}, "l": [2]}


def test_copy_paste_between_documents_keeps_key():  # A16
    src, _ = _doc({"fonteGas": [{"ativo": True, "vazao": 5}], "ipr": [{"x": 1}]})
    text, key = copy_payload(src, "/fonteGas")
    assert key == "fonteGas"
    assert copy_payload(src, "/fonteGas/0")[1] is None  # list items never become numeric keys
    clip = TreeClipboard()
    clip.remember(text, key)
    assert clip.key_for(text.replace("\n", "\r\n")) == "fonteGas"
    assert clip.key_for("{}") is None
    dst, ed = _doc({"fonteGas": [], "outro": 1})
    rev = dst.revision
    assert plan_paste(dst, "/fonteGas", key) == ("replace-same", "/fonteGas", "fonteGas")
    assert plan_paste(dst, "", key) == ("insert", "", "fonteGas")
    assert plan_paste(dst, "", None)[0] == "ask-key"
    assert plan_paste(dst, "/outro", None)[0] == "replace"
    assert dst.revision == rev  # planning writes nothing
    ed.insert("", key, json.loads(text), dst.revision)
    assert dst.value["fonteGas"] == [{"ativo": True, "vazao": 5}]
    assert dst.revision == rev + 1 and dst.path is None  # edited in memory; never saved automatically


def test_sort_by_schema_preserves_number_spelling():
    text = '{\n  "b": 1.50,\n  "x": {"z": 1e5, "y": 2},\n  "a": [ {"q": 1, "p": 2} ]\n}\n'
    d = Document(text)
    schema = SchemaIndex({"properties": {"a": {"items": {"properties": {"p": {}, "q": {}}}}, "b": {},
                                         "x": {"properties": {"y": {}, "z": {}}}}})
    Editor(d, schema).sort_by_schema(d.revision)
    assert d.text == '{\n  "a": [ {"p": 2, "q": 1} ],\n  "b": 1.50,\n  "x": {"y": 2, "z": 1e5}\n}\n'


def test_add_row_from_schema_when_list_empty():
    sch = SchemaIndex({"properties": {"l": {"type": "array", "items": {
        "type": "object", "required": ["id"], "properties": {"id": {"type": "integer", "default": 0}}}}}})
    d = Document('{"l": []}')
    Editor(d, sch).add_row("/l", d.revision)
    assert d.value == {"l": [{"id": 0}]}


# ---------------------------------------------------------------- settings


def test_engine_ids_and_validation():
    assert settings.make_engine_id("Motor Açaí", []) == "motor-acai"
    assert settings.make_engine_id("Motor Açaí", ["MOTOR-ACAI"]) == "motor-acai-2"
    s = settings.Settings(engines=[settings.Engine("a", "A", "/x", default=True),
                                   settings.Engine("A", "B", "", default=True)])
    problems = settings.validate(s)
    assert any("duplicate" in p for p in problems) and any("empty" in p for p in problems)
    assert any("default" in p for p in problems)


def test_wsl_paths_and_distribution_conflict():  # A47
    assert settings.wsl_target("\\\\wsl.localhost\\Ubuntu\\opt\\Marlim3", None) == ("Ubuntu", "/opt/Marlim3")
    assert settings.wsl_target("\\\\wsl$\\Ubuntu\\opt\\M", "ubuntu") == ("Ubuntu", "/opt/M")
    assert settings.wsl_target("/opt/M", None) == (None, "/opt/M")
    with pytest.raises(settings.SettingsError, match="contradicts"):
        settings.wsl_target("\\\\wsl.localhost\\Ubuntu\\opt\\M", "Debian")
    with pytest.raises(settings.SettingsError):
        settings.wsl_target("C:\\M.exe", None)
    data = {"version": 1, "settings": {"engines": [{"id": "w", "name": "W", "kind": "wsl",
                                                    "executable": "\\\\wsl$\\Ubuntu\\M", "distribution": "Debian"}]}}
    with pytest.raises(settings.SettingsError):
        settings.from_json(data)
    assert settings.host_to_wsl("C:\\Users\\a b\\c.mr3") == "/mnt/c/Users/a b/c.mr3"


# ---------------------------------------------------------------- batch, engines, parallelism


def test_two_engine_destinations_are_sibling_folders(tmp_path):  # A25
    inp = tmp_path / "caso.mr3"
    assert jobs.destination(inp, "m1", 1, "") == tmp_path / "caso"
    assert jobs.destination(inp, "m1", 2, "") == tmp_path / "caso_m1"
    assert jobs.destination(inp, "m2", 2, "out") == tmp_path / "out" / "caso_m2"
    assert jobs.destination(inp, "m2", 2, str(tmp_path / "abs")) == tmp_path / "abs" / tmp_path.name / "caso_m2"


def test_batch_respects_parallelism(fake_engine, tmp_path, monkeypatch):  # A26  # noqa: F811 - pytest fixture
    monkeypatch.setenv("FAKE_MODE", "sleep")
    svc = jobs.JobService(tmp_path / "storage")
    svc.parallelism = 2
    started = []
    for i in range(3):
        d = tmp_path / f"c{i}"
        d.mkdir()
        (d / "caso.mr3").write_text(json.dumps(model()))
        plan = svc.plan(d / "caso.mr3", fake_engine, "")
        assert plan.ok, plan.errors
        started.append(svc.start(plan, False))
    t0 = time.time()
    while sum(1 for j in started if svc.jobs[j.id].state == "running") < 2 and time.time() - t0 < 15:
        time.sleep(0.05)
    states = [svc.jobs[j.id].state for j in started]
    assert states.count("running") == 2 and states.count("queued") == 1
    svc.stop(started[2].id)  # a queued job is cancelled without ever starting
    assert svc.jobs[started[2].id].state == "cancelled"
    for j in started[:2]:
        svc.stop(j.id)
    for j in started[:2]:
        assert _wait(svc, j).state == "cancelled"


def test_clear_list_hides_only_finished_jobs(fake_engine, case, tmp_path):  # noqa: F811 - pytest fixture
    svc = jobs.JobService(tmp_path / "storage")
    job = svc.start(svc.plan(case, fake_engine, ""), False)
    _wait(svc, job)
    assert svc.clear_finished() == 1 and svc.visible() == []
    again = jobs.JobService(tmp_path / "storage")
    assert again.jobs[job.id].hidden and (Path(job.output) / "simulacao.log").exists()


def test_wsl_engine_is_refused_off_windows():
    if sys.platform.startswith("win"):
        pytest.skip("Windows host")
    check = jobs.check_engine(settings.Engine("w", "W", "/opt/M", kind="wsl"))
    assert not check.ok


# ---------------------------------------------------------------- summary, ambient


def test_summary_and_fluid_type():
    m = model(configuracaoInicial={"linhaGas": False, "modeloFluidoTabelaFlash": True, "transiente": True})
    s = summary.summarize(m)
    assert s.fluid_key == "summary.fluid.pvt" and s.transient and not s.service_enabled
    assert s.lines[0].cell_count == 20 and summary.format_length(s.lines[0].total_length) == "200.0"
    inj = {"sistema": "INJETOR", "CondicaoContPocInjec": {"tipoFluido": 1}}
    assert summary.summarize(inj).fluid_key == "summary.fluid.water"


def test_summary_lists_each_lines_equipment_by_position():
    import json
    from marlim3_ui.tests.test_ui_shell import DEMO
    s = summary.summarize(json.loads(DEMO.read_text()))
    prod, serv = s.lines
    assert [e.name for e in prod.equipment] == ["ipr", "fonteGasLift", "master1", "separador"]
    assert [e.s for e in prod.equipment] == sorted(e.s for e in prod.equipment)
    assert prod.equipment[0].pointer == "/ipr/0" and [e.pointer for e in serv.equipment] == ["/gasInj"]


def _parts(line) -> dict:
    return {p.key.split(".")[1]: (p.length, p.volume) for p in line.stretches}


def _no_environment(doc: dict) -> dict:
    """``doc`` with no duct in a formation nor coupled to the annulus."""
    out = copy.deepcopy(doc)
    for key in ("dutosProducao", "dutosServico"):
        for duct in out.get(key, []):
            duct.pop("idFormacao", None)
            duct.pop("acoplamentoTermico", None)
    return out


def test_summary_gives_the_length_and_volume_of_the_well_the_lines_and_the_annulus():
    import json
    from marlim3_ui.tests.test_ui_shell import DEMO
    doc = json.loads(DEMO.read_text())
    prod, serv = summary.summarize(doc).lines
    bore = math.pi * 0.2032 ** 2 / 4
    assert _parts(prod) == {"well": (1000, pytest.approx(1000 * bore)),  # the ducts in the formation
                            "productionLine": (2000, pytest.approx(2000 * bore))}
    assert prod.total_volume == pytest.approx(3000 * bore)
    ring = math.pi * (0.3683 ** 2 - 0.2159 ** 2) / 4  # the area between the annular section's two diameters
    assert _parts(serv) == {"serviceLine": (2000, pytest.approx(2000 * math.pi * 0.127 ** 2 / 4)),
                            "annulus": (800, pytest.approx(800 * ring))}
    assert summary.format_size(800, 800 * ring) == "800.0 m · 55.94 m³"

    inside = _no_environment(doc)  # no duct tells: the wellhead valve does
    inside["master1"]["comprimentoMedido"] = 900  # within a duct: its volume is shared
    assert _parts(summary.summarize(inside).lines[0])["well"] == (900, pytest.approx(900 * bore))
    injector = {**_no_environment(doc), "sistema": "INJETOR"}  # flows into the well, past the valve
    assert [(p.key, p.length) for p in summary.summarize(injector).lines[0].stretches] == [
        ("summary.productionLine", 1000), ("summary.well", 2000)]
    no_bore = copy.deepcopy(doc)
    no_bore["secaoTransversal"][0].pop("diametroInterno")
    line = summary.summarize(no_bore).lines[0]
    assert line.total_volume is None and summary.format_size(line.total_length, None).endswith("· — m³")


def test_summary_splits_the_lines_by_the_environment_and_checks_the_wellhead_valves_against_it():
    """Ducts in a formation, or coupled to the annulus, are in the well; master1 and master2 tell when none is."""
    import json
    from marlim3_ui.tests.test_ui_shell import DEMO
    doc = json.loads(DEMO.read_text())  # the well's ducts: production up to 1000 m, service from 2000 m

    def lines(doc=doc, **valves):
        d = {**doc, **{k: {"comprimentoMedido": v, "tempo": [0], "abertura": [1]} for k, v in valves.items()}}
        return summary.summarize(d).lines

    prod, serv = lines(master1=1000, master2=2080)
    assert _parts(prod)["well"][0] == 1000 and not prod.wellhead.far
    assert [v[0] for v in _parts(serv).values()] == [2000, 800]  # the annular section's position, not the valve's
    assert serv.wellhead.distance == 80 and not serv.wellhead.far  # near enough
    prod, serv = lines(master1=2500, master2=600)
    assert _parts(prod)["well"][0] == 1000 and prod.wellhead.far and prod.wellhead.environment == 1000
    assert _parts(serv)["annulus"][0] == 800 and serv.wellhead.far and serv.wellhead.environment == 2000
    serv = lines()[1]  # no master2: nothing to check
    assert serv.wellhead.at is None and [v[0] for v in _parts(serv).values()] == [2000, 800] and not serv.wellhead.far
    bare = _no_environment(doc)
    prod, serv = lines(bare, master1=1200, master2=2080)  # no duct tells: the valves do
    assert _parts(prod)["well"][0] == 1200 and [v[0] for v in _parts(serv).values()] == [2080, 720]
    assert not prod.wellhead.far and not serv.wellhead.far
    bare.pop("master1", None)
    prod = summary.summarize(bare).lines[0]  # nothing tells where the well ends
    assert prod.wellhead.position is None and _parts(prod) == {"well": (None, None), "productionLine": (None, None)}
    assert summary.format_size(None, None) == "—"


def test_ambient_interpolation_gaps_and_single_values():
    m = model(dutosProducao=[
        {**model()["dutosProducao"][0], "condicoesIniciais": {"compInter": [0, 1], "tempExterna": [10, 20]}},
        {**model()["dutosProducao"][1], "condicoesIniciais": {"tempExterna": 40}},
    ])
    line = geometry.build_line(m, geometry.PRODUCTION)
    s = ambient.series(line, "tempExterna")
    finite = [(x, v) for x, v in zip(s.s, s.values) if not math.isnan(v)]
    assert finite[0] == (0, 10) and finite[10] == (100, 20)
    assert finite[11] == (100, 20) and finite[-1] == (200, 40)  # single value from previous known one
    vel = ambient.series(line, "velExterna")
    assert all(math.isnan(v) for v in vel.values)  # absent field: no fabricated values
    wall = ambient.series(line, "diametroInterno")
    assert wall.values[:2] == [0.1, 0.1]


def test_ambient_series_are_cut_at_the_wellhead():
    """The well, the line, or both: a duct that crosses the wellhead is cut there, between two cells too."""
    m = model(dutosProducao=[
        {**model()["dutosProducao"][0], "condicoesIniciais": {"compInter": [0, 1], "tempExterna": [10, 20]}},
        {**model()["dutosProducao"][1], "condicoesIniciais": {"compInter": [0, 1], "tempExterna": [30, 40]}},
    ], master1={"comprimentoMedido": 150, "tempo": [0], "abertura": [1]})
    line, service = (geometry.build_line(m, k) for k in (geometry.PRODUCTION, geometry.SERVICE))
    assert summary.wells(m, line, service) == [(0.0, 150.0), None]  # no service line
    whole = ambient.series(line, "tempExterna")

    def points(s):
        return [(x, v) for x, v in zip(s.s, s.values) if not math.isnan(v)]

    well, rest = ambient.within(whole, 0, 154), ambient.within(whole, 154, 200)
    assert points(well)[0] == (0, 10) and points(well)[-1] == (154, pytest.approx(35.4))  # inside a cell
    assert points(rest)[0] == (154, pytest.approx(35.4)) and points(rest)[-1] == (200, 40)
    assert sum(math.isnan(v) for v in well.values) == 1  # the joint of the ducts stays a gap
    assert points(ambient.within(whole, 0, 200)) == points(whole)
    wall = ambient.within(ambient.series(line, "diametroInterno"), 154, 200)
    assert points(wall) == [(154, 0.1), (200, 0.1)]

    show = ambient.window
    assert show(200, (0, 150), True, True) == (0, 200) and show(200, (0, 150), False, False) is None
    assert show(200, (0, 150), True, False) == (0, 150) and show(200, (0, 150), False, True) == (150, 200)
    assert show(200, (150, 200), False, True) == (0, 150)  # an annulus: the well comes last
    assert show(200, None, True, False) is None and show(200, None, False, True) == (0, 200)  # no well: all line
    assert show(200, (0, 200), False, True) is None  # all well
