"""Measured data (``core/measured.py``, ``ui/measured.py``, ``ui/measured_dialog.py``)."""

from __future__ import annotations

import json
import math
import os
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from marlim3_ui.core import dat, numbers  # noqa: E402
from marlim3_ui.core import measured as ms  # noqa: E402

PRESSURE = "Pressao (kgf/cm2)"


def series(points, **kw) -> ms.Series:
    return ms.Series(**{"name": "PDG", "kind": ms.TREND, "line": "production", "variable": PRESSURE,
                        "unit": "kgf/cm2", "points": tuple(points), "place": ms.Place("Fundo", 30.0, "TENDP-30.dat"),
                        **kw})


# ---------------------------------------------------------------- tables


@pytest.mark.parametrize("text", [
    "tempo (h);PDG (bar);Chegada (bar)\n0;182,5;21\n1;181,25;21,5\n",
    "tempo (h)\tPDG (bar)\tChegada (bar)\n0\t182.5\t21\n1\t181.25\t21.5\n",
    "tempo (h),PDG (bar),Chegada (bar)\n0,182.5,21\n1,181.25,21.5\n",
    "# a comment\ntempo;PDG;Chegada\nh;bar;bar\n1;181,25;21,5\n0;182,5;21\n"])
def test_a_table_is_read_whatever_separates_its_cells(text):
    table = ms.read_table(text)
    assert [(c.title, c.unit) for c in table.columns] == [("tempo", "h"), ("PDG", "bar"), ("Chegada", "bar")]
    assert table.rows == ((0, 182.5, 21), (1, 181.25, 21.5))
    assert ms.points_of(table, 1, "h") == ((0, 182.5), (3600, 181.25))
    assert ms.points_of(table, 1, "h", zero=1) == ((-3600, 182.5), (0, 181.25))


def test_a_table_without_a_header_and_with_spaces():
    table = ms.read_table("0 0,5\n10 1,5\n")
    assert [c.title for c in table.columns] == ["1", "2"] and table.rows == ((0, 0.5), (10, 1.5))


def test_dates_are_seconds_from_the_first():
    table = ms.read_table("Data;P (bar)\n10/12/2025 08:00;1\n10/12/2025 08:30:30;2\n")
    assert (table.start, table.end) == (datetime(2025, 12, 10, 8), datetime(2025, 12, 10, 8, 30, 30))
    assert [r[0] for r in table.rows] == [0, 1830]
    assert ms.read_table("d;P\n12/25/2025;1\n12/26/2025;2\n").start == datetime(2025, 12, 25)  # no month 25
    assert ms.read_table("d;P\n01/31/25 10:00;1\n02/01/25 10:00;2\n").start == datetime(2025, 1, 31, 10)
    assert ms.read_table("d,P\n2025-01-02T03:04:05,1\n2025-01-03T00:00:00,2\n").start == datetime(2025, 1, 2, 3, 4, 5)


def test_empty_cells_are_left_out_and_texts_are_counted():
    table = ms.read_table("t (s);P\n0;1\n10;\n20;bad\n30;NaN\n40;5\n")
    assert ms.points_of(table, 1) == ((0, 1), (40, 5)) and table.unread == 1


@pytest.mark.parametrize("text, key", [("a\nb\n", "measured.bad.columns"), ("", "measured.bad.columns"),
                                       ("time;P\n", "measured.bad.rows")])
def test_what_is_no_table_says_why(text, key):
    with pytest.raises(ms.BadTable, match=key):
        ms.read_table(text)


def test_a_number_with_two_readings_is_refused():
    with pytest.raises(numbers.AmbiguousNumber):
        ms.read_table("t;P\n0;1.234\n1;1,234\n")


def test_a_file_of_a_spreadsheet_is_decoded():
    assert ms.decode("Pressão".encode("cp1252")) == ms.decode("Pressão".encode("utf-8-sig")) == "Pressão"
    assert ms.decode("Pressão".encode("utf-16")) == "Pressão"


def test_a_column_is_matched_with_its_variable():
    known = [("Temperatura (C) C", "C"), ("Pressao (kgf/cm2) C", "kgf/cm2"), ("Holdup de liquido (-) C", "")]
    assert ms.guess("Pressure", "psi", known) == "Pressao (kgf/cm2) C"
    assert ms.guess("PDG", "bar", known) == "Pressao (kgf/cm2) C"
    assert ms.guess("Temp. de chegada", "", known) == "Temperatura (C) C"
    assert ms.guess("PT-101", "", known) == ""


# ---------------------------------------------------------------- against the results


def test_the_error_is_simulated_less_measured():
    e = ms.errors([0, 10, 20], [100, 110, 100], series([(-5, 1), (0, 98), (5, 110), (20, 100), (30, 1)]), "kgf/cm2")
    assert (e.compared, e.points) == (3, 5)
    assert e.mean == pytest.approx((2 - 5 + 0) / 3) and e.absolute == pytest.approx(7 / 3)
    assert e.rms == pytest.approx(math.sqrt(29 / 3)) and e.worst == -5
    assert e.relative == pytest.approx((2 / 98 + 5 / 110) / 3)


def test_units_are_brought_to_those_of_the_results():
    e = ms.errors([0, 10], [10, 10], series([(5, 9.80665)], unit="bar"), "kgf/cm2")
    assert e.mean == pytest.approx(0, abs=1e-9)
    t = ms.errors([0, 10], [100, 100], series([(5, 212)], unit="F", variable="Temperatura (C)"), "C")
    assert t.mean == pytest.approx(0, abs=1e-9) and t.relative is None
    assert ms.errors([0, 10], [1, 1], series([(50, 1)]), "kgf/cm2").compared == 0
    assert ms.errors([0, 10], [math.nan, 1], series([(5, 1), (10, 1)]), "kgf/cm2").compared == 1


def test_a_variable_is_found_in_results_of_the_other_language():
    ds = dat.Dataset("f", "", "trend", "production", [dat.Column("Time (s)", "s", ""),
                                                      dat.Column("Pressure (kgf/cm2)", "kgf/cm2", "")])
    assert ms.column_of(series([(0, 1)]), ds) == 1
    assert ms.column_of(series([(0, 1)], variable="Holdup (-)"), ds) == -1


def test_the_data_goes_and_comes_back(tmp_path):
    path = ms.file_of(tmp_path / "well.mr3", tmp_path / "well")
    assert path.name == "well.measured.json" and ms.load(path) == []
    found = [series([(0, 1), (5, 2)]), series([(100, 3)], kind=ms.PROFILE, place=None, time=60.0, shown=False)]
    ms.save(path, found)
    assert ms.load(path) == found
    path.write_text('{"series": [{"kind": "x"}]}')
    with pytest.raises(ms.BadFile):
        ms.load(path)
    assert ms.file_of(tmp_path / "well-600s.mr3", tmp_path, origin=600).name == "well.measured.json"
    assert ms.file_of(None, tmp_path / "res").name == "res.measured.json"
    again = ms.read_table(ms.text_of(found[0]))
    assert ms.points_of(again, 1, "s") == found[0].points and again.columns[1].unit == "kgf/cm2"


# ---------------------------------------------------------------- the window

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QMessageBox  # noqa: E402

from marlim3_ui.core.results import MANIFEST_FILE  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui import measured as layer  # noqa: E402
from marlim3_ui.ui import measured_dialog  # noqa: E402


@pytest.fixture
def case(tmp_path) -> Path:
    folder = tmp_path / "well"
    folder.mkdir()
    (tmp_path / "well.mr3").write_text("{}")
    (folder / MANIFEST_FILE).write_text(json.dumps({"input": str(tmp_path / "well.mr3")}))
    for name, label, p in (("TENDP-30.dat", "Fundo", 100), ("TENDP-900.dat", "Chegada", 20)):
        (folder / name).write_text(
            f"# Comprimento = 900 m\n# Label = {label}\n Tempo (s) ; Pressao (kgf/cm2) ; Temperatura (C) ;\n"
            f"0 ; {p} ; 60 ;\n3600 ; {p + 10} ; 50 ;\n")
    (folder / "PERFISP-0.dat").write_text(
        "Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (kgf/cm2) C;\n" + "".join(
            f"{100 * i};{100 * i + 50};{t};{100 - 10 * i + t / 100};\n" for t in (0, 100) for i in range(5)))
    return folder


def bring(monkeypatch, text: str, change=lambda d: None) -> list:
    """The next window of measured data takes ``text``."""
    seen: list = []

    def run(d) -> bool:
        seen.append(d)
        if text:
            d.text.setPlainText(text)
        d.read()
        change(d)
        d.accept()
        return bool(d.result())

    monkeypatch.setattr(measured_dialog.MeasuredDialog, "exec", run)
    return seen


def shown(window, case: Path, view: str, qtbot):  # noqa: F811
    window.show_results([case])
    ws = window.results.folders
    ws.show_view(view)
    v = getattr(ws, view)
    qtbot.waitUntil(lambda: v.measured.button.isEnabled() and len(v.plot.getPlotItem().listDataItems()) > 0, timeout=5000)
    return v


def cells(v, row: int) -> dict[str, str]:
    return {name: v.measured.table.item(row, c).text() for c, name in enumerate(layer.COLUMNS)}


def points(v) -> list:
    return [c for c in v.plot.getPlotItem().listDataItems() if c.name() and "(" in c.name()]


def test_trends_show_the_points_and_the_errors(window, case, qtbot, monkeypatch):  # noqa: F811
    v = shown(window, case, "trends", qtbot)
    assert v.measured.isHidden()
    seen = bring(monkeypatch, "t (h);Fundo (bar);Chegada (bar)\n0;98,0665;19,6133\n0,5;98,0665;19,6133\n")
    v.measured.add()
    assert [r.where.currentData().label for r in seen[0].rows] == ["Fundo", "Chegada"]
    qtbot.waitUntil(lambda: len(v.measured.lines) == 2, timeout=5000)
    assert not v.measured.isHidden() and (case.parent / "well.measured.json").is_file()
    row = cells(v, 0)  # the same length is written for both points: only their own file is compared
    assert (row["name"], row["points"], row["mean"], row["worst"]) == ("Fundo", "2/2", "2.5", "5")
    qtbot.waitUntil(lambda: len(points(v)) == 1, timeout=5000)
    assert list(points(v)[0].xData) == [0, 1800] and list(points(v)[0].yData) == pytest.approx([100, 100])
    v.measured._go(1)  # the other point, drawn too
    qtbot.waitUntil(lambda: len(points(v)) == 2, timeout=5000)


def test_the_points_are_hidden_changed_and_removed(window, case, qtbot, monkeypatch):  # noqa: F811
    ms.save(case.parent / "well.measured.json", [series([(0, 90), (3600, 90)])])
    v = shown(window, case, "trends", qtbot)
    qtbot.waitUntil(lambda: len(points(v)) == 1, timeout=5000)
    from PySide6.QtCore import Qt

    v.measured.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    qtbot.waitUntil(lambda: not points(v), timeout=5000)
    assert not ms.load(case.parent / "well.measured.json")[0].shown and cells(v, 0)["mean"] == "15"
    bring(monkeypatch, "", lambda d: d.rows[0].name.setText("Gauge"))
    v.measured.table.selectRow(0)
    v.measured.edit()
    kept = ms.load(case.parent / "well.measured.json")
    assert [(s.name, s.points, s.place.label, s.shown) for s in kept] == [("Gauge", ((0, 90), (3600, 90)), "Fundo", False)]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    qtbot.waitUntil(lambda: cells(v, 0)["name"] == "Gauge", timeout=5000)
    v.measured.table.selectRow(0)
    v.measured.remove()
    assert ms.load(case.parent / "well.measured.json") == []
    qtbot.waitUntil(v.measured.isHidden, timeout=5000)


def test_a_profile_is_compared_at_its_instant(window, case, qtbot, monkeypatch):  # noqa: F811
    v = shown(window, case, "profiles", qtbot)
    bring(monkeypatch, "Length (m);Pressure\n50;101\n250;81\n5000;1\n", lambda d: d.rows[0].where.setText("90"))
    v.measured.add()
    qtbot.waitUntil(lambda: len(v.measured.lines) == 1, timeout=5000)
    assert "100" in cells(v, 0)["points"] and not points(v)  # the instant 0 is shown
    v.measured._go(0)
    qtbot.waitUntil(lambda: cells(v, 0)["points"] == "2/3", timeout=5000)
    qtbot.waitUntil(lambda: len(points(v)) == 1, timeout=5000)
    assert v.slider.value() == 1 and float(cells(v, 0)["mean"]) == pytest.approx(0, abs=1e-9)


def test_what_is_missing_is_said_in_the_window(window, case, qtbot, monkeypatch):  # noqa: F811
    v = shown(window, case, "trends", qtbot)
    seen = bring(monkeypatch, "t;PT-101;X\n0;1;2\n1;1;2\n")
    v.measured.add()
    assert "PT-101" in seen[0].said.text() and not (case.parent / "well.measured.json").exists()
    seen = bring(monkeypatch, "Date;P (bar)\n01/02/2025 00:00;1\n01/02/2025 01:00;1\n",
                 lambda d: d.zero.setText("2025-02-01 00:30"))
    v.measured.add()
    assert ms.load(case.parent / "well.measured.json")[0].points == ((-1800, 1), (1800, 1))
    bring(monkeypatch, "Date;P (bar)\n01/02/2025 00:00;1\n01/02/2025 01:00;1\n", lambda d: d.zero.setText("noon"))
    v.measured.add()
    assert len(ms.load(case.parent / "well.measured.json")) == 1


def test_a_file_that_cannot_be_read_is_told(window, case, qtbot):  # noqa: F811
    (case.parent / "well.measured.json").write_text("{")
    told: list = []
    window.svc.problem.connect(lambda _area, text: told.append(text))
    window.show_results([case])
    window.results.folders.show_view("trends")
    v = window.results.folders.trends
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    assert "well.measured.json" in told[0] and not v.measured.button.isEnabled()  # never written over
