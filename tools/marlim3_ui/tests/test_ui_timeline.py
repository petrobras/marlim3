"""The timeline strip at the top of a model tab: the changes over time and the progress of a run.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_timeline.py``
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

from marlim3_ui.core import timeline as tl

REPO = Path(__file__).resolve().parents[3]
SHUTDOWN = (REPO / "demos" / "extended-shutdown-combined-ESP-CGL-PIG-complete"
            / "parada-longo-Combinado-BCS-GLC-PIG-completo.mr3")


# ---------------------------------------------------------------- core (no Qt)


def test_changes_are_rows_that_differ_from_the_row_before():
    doc = {
        "tempo": {"tempoFinal": 100, "tempos": [0, 50], "dtmax": [1, 1]},  # constant: no track
        "master1": {"comprimentoMedido": 10, "tempo": [0, 40, 45, 80], "abertura": [1, 1, 0, 0]},
        "chokeSup": {"tempo": [0, 10, 10], "abertura": [0.3, 0.3, 0.1], "modelo": 0},
        "bcs": [{"ativo": False, "tempo": [0, 5], "frequencia": [60, 0]},  # inactive
                {"tempo": [0, 5], "frequencia": [60, 0]}],
        "bcs_reserva": [{"tempo": [0, 5], "frequencia": [60, 0]}],  # ignored by the engine
        "perfilProducao": {"tempo": [0, 10, 20]},  # output request
        "separador": {"tempo": [0, 10], "pressao": [10, 10]},  # never changes
        "pig": [{"tempo": 30, "lancador": 100, "recebedor": 900}],
    }
    t = tl.build(doc)
    assert t.final_time == 100.0 and t.span == 100.0
    assert [k.label for k in t.tracks] == ["master1", "chokeSup", "bcs[1]", "pig[0]"]
    master = t.tracks[0]
    assert master.pointer == "/master1" and master.icon == "_Master1.svg"
    assert master.columns == ("abertura",)  # comprimentoMedido is not a schedule column
    assert master.changes == (tl.Change(2, 40.0, 45.0, (("abertura", 1, 0),)),)
    assert master.changes[0].ramp
    step = t.tracks[1].changes[0]
    assert (step.start, step.end, step.ramp) == (10.0, 10.0, False)
    assert t.tracks[2].pointer == "/bcs/1"
    pig = t.tracks[3]
    assert pig.event and pig.times == (30.0,) and dict(pig.details) == {"lancador": 100, "recebedor": 900}
    assert t.change_count == 4


def test_time_step_table_nested_conditions_and_bad_input():
    doc = {
        "tempo": {"tempoFinal": 10, "tempos": [0, 5], "dtmax": [1, 0.1]},
        "configuracaoInicial": {"condicaoPressao": {"tempo": [0, 2], "pressao": [5, 6]}},
        "valvula": [{"tempo": [0, "x"], "abertura": [1, 0]}],
    }
    t = tl.build(doc)
    assert [k.pointer for k in t.tracks] == ["/tempo", "/configuracaoInicial/condicaoPressao"]
    assert t.issues == ("valvula[0]: tempo",)
    assert tl.build(None).tracks == () and tl.build([]).final_time is None
    # no final time: the axis covers the last instant
    assert tl.build({"master1": {"tempo": [0, 70], "abertura": [1, 0]}}).span == 70.0


def test_demo_has_the_expected_changes():
    t = tl.build(json.loads(SHUTDOWN.read_text(encoding="utf-8")))
    labels = [k.label for k in t.tracks]
    assert labels == ["gasInj", "fonteGas[0]", "bcs[0]", "master1", "master2", "separador", "chokeSup", "pig[0]"]
    assert t.final_time == 50001.0 and t.change_count == 18
    master = next(k for k in t.tracks if k.key == "master1")
    assert [(c.start, c.end) for c in master.changes] == [(7000.0, 7065.0), (35000.0, 35060.0)]
    assert tl.changes_near(master, 7050, 7100) == [master.changes[0]]


def test_last_time_reads_the_transient_loop_output():
    # with screen output (tela): "<step>  <time> <dt> [variables]" after each step, CRLF on Windows
    out = "Lendo arquivo\r\n1  0.5 0.5 12.3 4\r\n2  1.5 1 12.1 4\r\n3  2.5 1"
    assert tl.last_time(out) == 1.5  # the last line is not finished yet
    # without it: a percentage every 5 %, which needs the final time
    pct = "5 % da simulacao alcancado\n10.0002 % da simulacao alcancado\n"
    assert tl.last_time(pct, 50000) == pytest.approx(5000.1)
    assert tl.last_time(pct) is None
    assert tl.last_time("2020 10 5\n12 abc\n") is None  # numbers, but not the step line


def test_last_time_reads_complete_engine_lines():
    out = "Tempo= 12.5\nResiduo= 1; norma0= 2\nTempo= 1.25e3\n////\nTempo= 99"
    assert tl.last_time(out) == 1250.0  # the last line is not finished yet
    assert tl.last_time("tempo= 3\n") == 3.0  # the permanent-regime solver prints it in lower case
    assert tl.last_time("") is None and tl.last_time("Residuo= 1\n") is None
    assert tl.last_time("iterTempo= 4\n") is None  # another counter
    assert tl.fraction(25, 100) == 0.25 and tl.fraction(200, 100) == 1.0
    assert tl.fraction(None, 100) is None and tl.fraction(1, 0) is None
    assert tl.last_time_in_file(Path("/nonexistent/stdout.log")) is None


def test_last_time_in_file_reads_the_end_of_a_long_log(tmp_path):
    log = tmp_path / "stdout.log"
    log.write_text("".join(f"Tempo= {t}\nResiduo= 0\n" for t in range(20000)), encoding="utf-8")
    assert log.stat().st_size > tl.SCAN_BYTES
    assert tl.last_time_in_file(log) == 19999.0
    assert tl.format_clock(7065) == "1:57:45" and tl.format_clock(65) == "1:05" and tl.format_clock(-1) == ""


# ---------------------------------------------------------------- widgets

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def qt():
    pytest.importorskip("PySide6")
    pytest.importorskip("pytestqt")
    pytest.importorskip("pyqtgraph")


@pytest.fixture
def prefs(qt, tmp_path):
    from PySide6.QtCore import QSettings, QStandardPaths
    from PySide6.QtWidgets import QApplication

    from marlim3_ui.app.context import AppContext, install
    from marlim3_ui.ui import theme
    from marlim3_ui.ui.main_window import MainWindow, windows
    from marlim3_ui.ui.services import Services, services

    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"timeline-{tmp_path.name}")
    theme.apply(app, theme.DARK)
    p = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(p, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    yield p
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, MainWindow):
            w.deleteLater()


@pytest.fixture
def window(qtbot, prefs):
    # Not registered with qtbot: closing it would ask about the unsaved tabs before the ``prefs``
    # teardown discards the documents (and deletes the window).
    from marlim3_ui.ui.main_window import MainWindow

    w = MainWindow(prefs)
    w.resize(1700, 1000)
    w.show()
    yield w
    w.hide()  # its deletion waits for the event loop: out of the way of the next test's mouse


@pytest.fixture
def model(tmp_path):
    folder = tmp_path / "case"
    shutil.copytree(SHUTDOWN.parent, folder)  # with the files the model refers to
    return folder / SHUTDOWN.name


def _timeline(window, model, qtbot):
    from PySide6.QtWidgets import QApplication

    tab = window.open_path(model)
    QApplication.processEvents()
    bar = tab.timeline
    qtbot.waitUntil(lambda: bool(bar.canvas.markers), timeout=5000)
    return tab, bar


def _marker_of(canvas, key):
    """The first symbol holding a change of the object ``key``, and that object's index."""
    k = next(i for i, t in enumerate(canvas.timeline.tracks) if t.key == key)
    return next(m for m in canvas.markers if k in m.tracks()), k


def test_one_line_the_width_of_the_tab_at_its_top(window, model, qtbot):
    from marlim3_ui.ui.edit import timeline as tw

    tab, bar = _timeline(window, model, qtbot)
    canvas = bar.canvas
    assert bar.isVisible() and bar.height() == tw.HEIGHT  # a thin strip
    panel = tab.top.panes["timeline"]  # a pane: its title, the line, the chevron
    assert panel.width() > 0.95 * tab.width() and bar.width() > 0.8 * tab.width()  # as wide as the tab
    assert bar.mapTo(tab, bar.rect().topLeft()).y() < tab.views.mapTo(tab, tab.views.rect().topLeft()).y()
    for view in ("table", "text"):  # above every view, not only Tramo
        tab.show_view(view)
        assert bar.isVisible()
    tab.show_view("overview")
    assert "timeline" not in tab.xy.split.panes
    assert len(canvas.timeline.tracks) == 8
    assert "18" in canvas.summary and "8" in canvas.summary
    # every change is drawn once, alone or merged with the ones close to it, whatever its object
    assert sum(len(m.items) for m in canvas.markers) == canvas.timeline.change_count
    together = max(canvas.markers, key=lambda m: len(m.tracks()))
    assert len(together.tracks()) == 5  # gasInj, bcs, master1, master2 and chokeSup all start at 7000 s
    assert {c.start for _k, c in together.items} == {7000.0}
    # changes merged only because they are close apart when zoomed in
    near = next(m for m in canvas.markers if len({c.start for _k, c in m.items}) > 1)
    starts = sorted({c.start for _k, c in near.items})
    canvas.view = (starts[0] - 1, starts[-1] + 1)
    canvas._layout()
    assert len([m for m in canvas.markers if starts[0] - 1 <= canvas.t_at(m.x) <= starts[-1] + 1]) == len(starts)
    canvas.fit()
    assert canvas.view[0] < 0 < 50001 < canvas.view[1]


def test_hover_shows_the_whole_schedules_at_once_and_click_selects(window, model, qtbot):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QToolTip

    from marlim3_ui.ui.edit import timeline as tw

    tab, bar = _timeline(window, model, qtbot)
    canvas = bar.canvas
    canvas.view = (400.0, 700.0)  # the separator closes at 500 s, alone
    canvas._layout()
    marker, _k = _marker_of(canvas, "separador")
    assert len(marker.items) == 1
    at = QPointF(marker.x, tw.LINE_Y)
    tip = canvas.tooltip_at(at)
    assert "separador" in tip and "pressao" in tip and "4060" in tip  # every row of the schedule
    assert "500" in tip and "560" in tip and "background" in tip  # the hovered change is marked
    assert canvas.tooltip_at(QPointF(marker.x, 2)) == canvas.summary  # off the symbols: the summary
    pos = at.toPoint()
    qtbot.mouseMove(canvas, pos)
    qtbot.waitUntil(lambda: QToolTip.isVisible() and "separador" in QToolTip.text(), timeout=2000)
    # the hovered symbol is highlighted (sent to the canvas: offscreen, the tooltip opens under the pointer)
    move = QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), canvas.mapToGlobal(QPointF(pos)), Qt.MouseButton.NoButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(canvas, move)
    assert canvas.hover == canvas.markers.index(marker)
    qtbot.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=pos)
    assert tab.docs.selection == "/separador"
    # a merged symbol lists the schedules of each of its objects
    canvas.fit()
    merged = max(canvas.markers, key=lambda m: len(m.tracks()))
    tip = canvas.tooltip_at(QPointF(merged.x, tw.LINE_Y))
    shown = min(len(merged.tracks()), tw.MAX_TIP_OBJECTS)
    assert tip.count("<hr>") >= shown - 1
    assert all(canvas.timeline.tracks[k].label in tip for k in merged.tracks()[:shown])
    assert ("1" in tip and ("more" in tip or "mais" in tip)) == (len(merged.tracks()) > tw.MAX_TIP_OBJECTS)
    pig, _k = _marker_of(canvas, "pig")
    assert "20000" in canvas.tooltip_at(QPointF(pig.x, tw.LINE_Y))
    assert canvas.tooltip_at(QPointF(pig.x, QPoint(0, 0).y())) == canvas.summary


def test_overlapping_symbols_list_every_object_to_choose_from(window, model, qtbot, monkeypatch):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QMenu

    from marlim3_ui.ui.edit import timeline as tw

    tab, bar = _timeline(window, model, qtbot)
    canvas = bar.canvas
    together = max(canvas.markers, key=lambda m: len(m.tracks()))
    labels = [canvas.timeline.tracks[k].label for k in together.tracks()]
    assert len(labels) == 5  # five objects change at 7000 s: one stacked symbol
    tip = canvas.tooltip_at(QPointF(together.x, tw.LINE_Y))
    assert "5" in tip and ("clique" in tip or "click" in tip)
    menu = tw.marker_menu(canvas, together)  # every one of them, not only the one drawn on top
    texts = [a.text() for a in menu.actions()]
    assert [t.split(" · ")[0] for t in texts] == labels and all("7000" in t for t in texts)
    chosen = []
    canvas.activated.connect(chosen.append)
    menu.actions()[3].trigger()  # the fourth object, hidden under the first before
    assert chosen == [canvas.timeline.tracks[together.tracks()[3]].pointer]
    assert tab.docs.selection == chosen[0]
    shown = []
    monkeypatch.setattr(QMenu, "popup", lambda self, _pos, *_a: shown.append([a.text() for a in self.actions()]))
    qtbot.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPointF(together.x, tw.LINE_Y).toPoint())
    assert shown and len(shown[0]) == 5  # a click on the stack opens the list


def test_wheel_and_keys_zoom_and_pan(window, model, qtbot):
    from PySide6.QtCore import Qt

    _tab, bar = _timeline(window, model, qtbot)
    canvas = bar.canvas
    width = canvas.view[1] - canvas.view[0]
    canvas.zoom(0.5, canvas.x_at(10000))
    assert canvas.view[1] - canvas.view[0] == pytest.approx(width / 2)
    assert canvas.t_at(canvas.x_at(10000)) == pytest.approx(10000)
    before = canvas.view
    canvas.setFocus()
    qtbot.keyClick(canvas, Qt.Key.Key_Right)
    assert canvas.view[0] > before[0]
    qtbot.keyClick(canvas, Qt.Key.Key_0)
    assert canvas.view[1] - canvas.view[0] == pytest.approx(width)
    canvas.zoom(0.5)
    bar.fit_btn.click()
    assert canvas.view[1] - canvas.view[0] == pytest.approx(width)


def test_edits_update_and_english_models_get_their_timeline(window, model, qtbot):
    from marlim3_ui.core import jsonpointer as jp

    tab, bar = _timeline(window, model, qtbot)
    before = bar.canvas.timeline.change_count
    tab.docs.replace(jp.join(["master1", "abertura"]), [1, 1, 1, 1, 1])  # no longer closes
    qtbot.waitUntil(lambda: bar.canvas.timeline.change_count == before - 2, timeout=5000)
    assert "master1" not in [k.key for k in bar.canvas.timeline.tracks]
    # the English twin of the demo: read with Portuguese keys, as the engine reads it
    english = model.parent / "extended-shutdown-combined-ESP-CGL-PIG-complete.mr3"
    tab2 = window.open_path(english)
    qtbot.waitUntil(lambda: tab2.timeline.canvas.timeline.change_count == before, timeout=5000)
    marker, _k = _marker_of(tab2.timeline.canvas, "master1")
    tab2.timeline.canvas.activated.emit(tab2.timeline.canvas.timeline.tracks[_k].pointer)
    assert tab2.docs.selection == "/masterValve"  # selected with the document's own keys


FAKE = """#!{python}
import os, sys, time
args = sys.argv[1:]
if "-h" in args:
    print("Marlim3 versao 9.9\\n -i entrada\\n -d saida\\n -o log\\n -p deps")
    sys.exit(0)
opt = dict(zip(args[::2], args[1::2]))
open(opt["-o"], "w").write("ok\\n")
for k, t in enumerate((100, 12500.5, 25000), 1):  # the transient loop with screen output (tela)
    sys.stdout.write("%d  %s 0.5 12.3 4\\r\\n" % (k, t))
    sys.stdout.flush()
    time.sleep(0.3)
time.sleep(float(os.environ.get("FAKE_SLEEP", "1.5")))
open(os.path.join(opt["-d"], "TENDP-1.dat"), "w").write("Tempo (s);P (bar) F\\n0;1\\n")
"""


def test_run_progress_follows_the_engine_output(window, model, qtbot, tmp_path):
    if sys.platform.startswith("win"):
        pytest.skip("POSIX fake engine")
    from marlim3_ui.core import settings as settings_mod
    from marlim3_ui.ui.services import services

    exe = tmp_path / "eng" / "Marlim3"
    exe.parent.mkdir()
    exe.write_text(FAKE.format(python=sys.executable))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    services().apply_settings(settings_mod.Settings(engines=[settings_mod.Engine("a", "A", str(exe), default=True)]))
    tab, bar = _timeline(window, model, qtbot)
    assert bar.canvas.run is None and not bar.progress.isVisible()
    tab.runs.run(window)
    qtbot.waitUntil(lambda: bar.canvas.run is not None and bar.canvas.run.time == 25000.0, timeout=20000)
    assert bar.canvas.run.state == "running"
    assert "50%" in bar.progress.text() and bar.progress.kind() == "info"
    job = tab.runs.current_job()
    qtbot.waitUntil(lambda: services().jobs.jobs[job.id].state == "completed", timeout=20000)
    qtbot.waitUntil(lambda: bar.canvas.run is not None and bar.canvas.run.state == "completed", timeout=5000)
    assert bar.canvas.run.time == 25000.0 and bar.progress.kind() == "success"


def test_results_built_after_the_model_opened_shows_its_timeline(window, model, qtbot):
    _tab, bar = _timeline(window, model, qtbot)
    window.show_page("results")  # built now: the model's signals came before it
    shown = window.results.current.timeline
    qtbot.waitUntil(lambda: shown.canvas.timeline.change_count == bar.canvas.timeline.change_count, timeout=5000)
    assert shown.canvas.timeline.tracks and shown.fit_btn.isVisible()


def test_the_final_time_of_a_run_is_read_in_both_languages(tmp_path):
    from marlim3_ui.ui.edit.timeline import _final_time_of

    for name, doc in (("pt", {"sistema": "MULTIFASICO", "tempo": {"tempoFinal": 100}}),
                      ("en", {"system": "PROD", "time": {"finalTime": 100}})):
        file = tmp_path / f"{name}.mr3"
        file.write_text(json.dumps(doc), encoding="utf-8")
        assert _final_time_of(file, None) == 100.0  # the file's, not the fallback
    assert _final_time_of(tmp_path / "missing.mr3", 7.0) == 7.0


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX fake engine")
def test_results_follow_the_percentages_of_an_english_model(window, model, qtbot, tmp_path):
    """Results was built, not shown, when the run started: its timeline had no final time to fall back on."""
    from marlim3_ui.core import settings as settings_mod
    from marlim3_ui.ui.services import services

    exe = tmp_path / "eng" / "Marlim3"
    exe.parent.mkdir()
    exe.write_text(FAKE.format(python=sys.executable).replace(
        '"%d  %s 0.5 12.3 4\\r\\n" % (k, t)', '"%s %% da simulacao alcancado\\n" % (t / 500.0)'))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    services().apply_settings(settings_mod.Settings(engines=[settings_mod.Engine("a", "A", str(exe), default=True)]))
    tab = window.open_path(model.parent / "extended-shutdown-combined-ESP-CGL-PIG-complete.mr3")
    shown = window.results.current.timeline
    tab.runs.run(window)
    qtbot.waitUntil(lambda: tab.runs.current_job() is not None, timeout=10000)
    window.show_page("results")
    qtbot.waitUntil(lambda: "50%" in shown.progress.text(), timeout=10000)
    assert shown.canvas.run.state == "running"
