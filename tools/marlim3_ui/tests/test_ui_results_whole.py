"""Resultados says what it leaves out, keeps what the user chose, and copies and refreshes everything.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_results_whole.py``
"""

from __future__ import annotations

import os
import shutil
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, Qt  # noqa: E402
from PySide6.QtWidgets import QTableView, QTableWidget, QTableWidgetItem  # noqa: E402

from marlim3_ui.core import dat  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.tests.test_ui_results import _write_instants, _write_results, model, prefs, window  # noqa: E402, F401
from marlim3_ui.ui import table_tools  # noqa: E402

WIDE = "0 ; 5 ; 0 ; 150 ; 60 ; 7 ; \n"  # a column more than the header, as with ``correlacaoBB``


def _ticks(ws) -> list[bool]:
    return [ws.cases_list.item(i).checkState() == Qt.CheckState.Checked for i in range(ws.cases_list.count())]


def test_rows_left_out_are_told_above_the_chart(window, tmp_path, qtbot):  # noqa: F811
    folder = _write_instants(tmp_path / "wide")
    for name in ("PERFISP-0.dat", "PERFISP-10.dat"):
        with open(folder / name, "a") as fh:
            fh.write(WIDE * 2)
    (folder / "TENDP-1.dat").write_text("# Rotulo = PDG\nTempo (s);P (bar);\n0;1;\n1;2;3;\n2;3;\n")
    window.show_results([folder])
    ws = window.results.folders
    more = tr("results.andOthers", count=1)
    wanted = tr("results.rowsIgnored", rows=4, file="PERFISP-0.dat" + more)
    for key in ("profiles", "pt"):
        ws.show_view(key)
        view = ws.tabs.currentWidget()
        qtbot.waitUntil(lambda v=view: wanted in v.status.text() and bool(v.plot.named_curves()), timeout=5000)
    ws.show_view("trends")
    cut = tr("results.rowsIgnored", rows=1, file="TENDP-1.dat")
    qtbot.waitUntil(lambda: cut in ws.trends.status.text(), timeout=5000)


def test_profiles_with_no_row_that_fits_say_why(window, tmp_path, qtbot):  # noqa: F811
    folder = tmp_path / "none"
    folder.mkdir()
    (folder / "PERFISP-0.dat").write_text("Comprimento (m) F;Comprimento (m) C;Tempo (s);P (bar) C;T (C) C;\n" + WIDE * 3)
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("profiles")
    qtbot.waitUntil(lambda: ws.profiles.status.text() == tr("results.rowsIgnored", rows=3, file="PERFISP-0.dat"),
                    timeout=5000)


def test_a_summary_that_cannot_be_read_says_so(window, tmp_path, qtbot, monkeypatch):  # noqa: F811
    folder = _write_results(tmp_path / "summary")
    read = dat.read
    monkeypatch.setattr(dat, "read", lambda p: dat.Dataset(str(p), "x", "summary", "unknown", partial=True, error="denied")
                        if "resumo" in str(p) else read(p))
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("summary")
    view = ws.tabs.currentWidget()
    qtbot.waitUntil(lambda: view.status.isVisible() and "denied" in view.status.text(), timeout=5000)


def test_a_refresh_keeps_the_cases_unticked(window, model, tmp_path, qtbot):  # noqa: F811
    root = model.parent / model.stem
    _write_results(root / "a")
    window.open_path(model)
    window.show_page("results")
    ws = window.results.ws
    qtbot.waitUntil(lambda: ws.cases_list.count() == 2, timeout=5000)
    ws.cases_list.item(1).setCheckState(Qt.CheckState.Unchecked)
    ws.link.follow(force=True)  # a run ended
    assert _ticks(ws) == [True, False]
    shutil.rmtree(root / "a")
    ws.link.follow(force=True)
    assert _ticks(ws) == [True]
    _write_results(root / "a")
    ws.link.follow(force=True)
    assert _ticks(ws) == [True, False]  # back, as it was left
    ws.cases_list.item(1).setCheckState(Qt.CheckState.Checked)
    ws.link.follow(force=True)
    assert _ticks(ws) == [True, True]


def test_a_new_trend_file_does_not_move_the_position_chosen(window, tmp_path, qtbot):  # noqa: F811
    folder = tmp_path / "trends"
    folder.mkdir()
    for n in (500, 900):
        (folder / f"TENDP-{n}.dat").write_text(f"# Rotulo = P{n}\nTempo (s);P (bar);\n0;1;\n1;2;\n")
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("trends")
    box = ws.trends.boxes["production"].position
    qtbot.waitUntil(lambda: box.count() == 3, timeout=5000)
    box.setCurrentIndex(2)
    assert "TENDP-900" in box.currentText()
    (folder / "TENDP-700.dat").write_text("# Rotulo = P700\nTempo (s);P (bar);\n0;1;\n1;2;\n")
    ws.refresh()
    qtbot.waitUntil(lambda: box.count() == 4, timeout=5000)
    assert "TENDP-900" in box.currentText()


def test_the_cursor_stays_when_the_chart_is_drawn_again(window, tmp_path, qtbot):  # noqa: F811
    window.show_results([_write_instants(tmp_path / "inst")])
    ws = window.results.folders
    ws.show_view("profiles")
    view = ws.profiles
    qtbot.waitUntil(lambda: bool(view.plot.named_curves()), timeout=5000)
    view.plot.set_crosshair(True)
    vb = view.plot.getPlotItem().getViewBox()
    view.plot.crosshair.moved(QPointF(vb.sceneBoundingRect().center()))
    before = view.plot.crosshair.items[2].toPlainText()
    view.slider.setValue(2)
    qtbot.waitUntil(lambda: view.plot.crosshair.items[2].toPlainText() != before, timeout=5000)  # the new values
    generation = view.plot.generation
    view.markers.toggle()
    qtbot.waitUntil(lambda: view.plot.generation > generation, timeout=5000)
    assert view.plot.crosshair.on and all(it.scene() is not None for it in view.plot.crosshair.items)
    view.plot.set_crosshair(False)
    assert not view.plot.crosshair.items


def test_the_data_are_of_the_case_highlighted_last(window, tmp_path, qtbot, monkeypatch):  # noqa: F811
    from marlim3_ui.tests.test_parametric import write_standard

    window.show_results([write_standard(tmp_path / "padrao")])
    ws = window.results.folders
    ws.show_view("parametric-profiles")
    view = ws.parametric_profiles
    qtbot.waitUntil(lambda: view.table is not None and len(view.plot.named_curves()) == 2, timeout=5000)
    qtbot.wait(200)
    slow, read, shown = threading.Event(), dat.read, []

    def late(path):
        if "-0-" in str(path):
            slow.wait(5)
        return read(path)

    monkeypatch.setattr(dat, "read", late)
    monkeypatch.setattr(view.details, "set_dataset", lambda ds, *_a: shown.append(ds.file if ds else None))
    view.cases.setCurrentCell(1, 0)
    view.cases.setCurrentCell(0, 0)
    view._show_details()
    view.cases.setCurrentCell(1, 0)
    view._show_details()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    last = shown[-1]
    slow.set()
    qtbot.wait(300)
    assert shown[-1] == last  # the first case's answer, late, changes nothing


def test_cases_in_subfolders_are_refreshed_too(window, model, qtbot):  # noqa: F811
    root = model.parent / model.stem
    _write_results(root / "a")
    window.open_path(model)
    window.show_page("results")
    page = window.results
    ws = page.ws
    qtbot.waitUntil(lambda: ws.cases_list.count() == 2, timeout=5000)
    qtbot.wait(300)
    page.live.tick()
    (root / "a" / "TENDP-2.dat").write_text("# Rotulo = WH\nTempo (s);Pressao (bar) F;\n0;1;\n")
    page.live.tick()
    assert [len(c.files) for c in ws.results.cases] == [3, 4]
    _write_results(root / "b")  # another case appears
    qtbot.waitUntil(lambda: page.live.tick() or ws.cases_list.count() == 3, timeout=5000)


class _Numbers(QAbstractTableModel):
    def rowCount(self, parent=QModelIndex()):  # noqa: N802, B008 - Qt API
        return 5000

    def columnCount(self, parent=QModelIndex()):  # noqa: N802, B008 - Qt API
        return 16

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        return f"{index.row()}.{index.column()}" if role == Qt.ItemDataRole.DisplayRole else None


def test_a_large_table_is_copied_quickly(qtbot):
    view = QTableView()
    qtbot.addWidget(view)
    view.setModel(_Numbers(view))
    view.selectAll()
    start = time.perf_counter()
    text = table_tools.selection_tsv(view)
    took = time.perf_counter() - start
    lines = text.split("\n")
    assert len(lines) == 5000 and lines[4999].split("\t")[15] == "4999.15"
    assert took < 1.0, took  # it took 2.2 s


def test_a_copy_holds_the_cells_chosen_in_the_order_shown(qtbot):
    t = QTableWidget(4, 4)
    qtbot.addWidget(t)
    for r in range(4):
        for c in range(4):
            t.setItem(r, c, QTableWidgetItem(f"{r}{c}"))
    t.setColumnHidden(1, True)
    t.setRowHidden(2, True)
    t.horizontalHeader().moveSection(3, 0)
    t.selectAll()
    assert table_tools.selection_tsv(t) == "03\t00\t02\n13\t10\t12\n33\t30\t32"
    t.clearSelection()
    for r, c in ((0, 0), (1, 2)):
        t.item(r, c).setSelected(True)
    assert table_tools.selection_tsv(t) == "00\t\n\t12"
    t.clearSelection()
    t.setCurrentCell(3, 3)
    t.clearSelection()
    assert table_tools.selection_tsv(t) == "33"
