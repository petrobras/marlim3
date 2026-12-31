"""Flow patterns: what the engine's numbers mean for each criterion, the criterion of a run whose model changed
later, and the legend under the charts that draw the numbers.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_flow_patterns.py``
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402

from marlim3_ui.core import case_model, dat, results  # noqa: E402
from marlim3_ui.core import flow_patterns as fp  # noqa: E402
from marlim3_ui.core import results_service as rs  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.core.i18n import LANGUAGES, catalogue, tr  # noqa: E402
from marlim3_ui.tests.test_ui_core import case, fake_engine, model  # noqa: E402, F401 (fixtures)
from marlim3_ui.tests.test_ui_core import _wait, duct  # noqa: E402
from marlim3_ui.tests.test_ui_results import prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.tests.test_ui_theme import contrast  # noqa: E402
from marlim3_ui.ui import flow_art, plot_menu, plotting, theme  # noqa: E402
from marlim3_ui.ui.charts import MultiAxisPlot  # noqa: E402
from marlim3_ui.ui.design.flow import FLOW  # noqa: E402
from marlim3_ui.ui.design.tokens import tokens_for  # noqa: E402

PATTERN = "Indicador de arranjo de fases (-) F"
HEADER = f"Comprimento (m) F;Comprimento (m) C;Tempo (s);Pressao (bar) C;Holdup de liquido (-) C;{PATTERN};\n"


def drift(**config):
    return model(configuracaoInicial={"linhaGas": False, "tipoModeloDrift": True, **config})


def black_box(*correlations):
    """A line of 100 m ducts, one per correlation (``None``: the key is missing)."""
    ducts = [duct(i, **({} if c is None else {"correlacaoMR2": c})) for i, c in enumerate(correlations)]
    return model(configuracaoInicial={"linhaGas": False, "tipoModeloDrift": False}, dutosProducao=ducts)


def write_run(folder: Path, doc: dict, numbers, holdup=0.5, instants=(0, 100)) -> Path:
    """A finished run of ``doc``: its model beside the folder, a profile per instant and a trend at 150 m."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.with_suffix(".mr3").write_text(json.dumps(doc))
    step = 200 / len(numbers)
    (folder / "PERFISP-0.dat").write_text(HEADER + "".join(
        f"{i * step};{(i + 0.5) * step};{t};{100 - i + t / 100};{holdup};{n};\n"
        for t in instants for i, n in enumerate(numbers)))
    (folder / "TENDP-150.dat").write_text(
        "# Rotulo = meio\n# Comprimento (m) = 150\nTempo (s);Pressao (bar);Indicador de arranjo de fases (-);\n"
        + "".join(f"{t};{100 + t};{numbers[-1]};\n" for t in instants))
    return folder


# ---------------------------------------------------------------- the numbers


def test_the_drift_model_is_barneas_map_simplified_or_complete():
    assert fp.line_criteria(drift()).criteria == (fp.BARNEA,)
    assert fp.line_criteria(drift(mapaArranjo=1)).criteria == (fp.BARNEA_COMPLETE,)
    assert fp.line_criteria(drift(mapaArranjo=2)).criteria == (fp.BARNEA,)  # the engine asks for 1
    assert fp.line_criteria(model()).criteria == (fp.BARNEA,)  # the drift model is the schema's default
    assert [fp.BARNEA.pattern(n) for n in (-2, -1, 0, 1, 2, 7, math.nan)] == [
        fp.ANNULAR_CHURN, fp.STRATIFIED, fp.SINGLE, fp.BUBBLE, fp.SLUG, fp.UNKNOWN, fp.UNKNOWN]


def test_each_duct_has_the_criterion_of_its_own_correlation():
    line = fp.line_criteria(black_box(16, 16, 6, None, 51))
    assert [(x.start, x.end, x.criterion.title) for x in line.stretches] == [
        (0, 200, "Gomez"), (200, 300, "Beggs & Brill"), (300, 400, fp.correlation(0).title),
        (400, 500, fp.correlation(51).title)]
    assert "TUFFP" in fp.correlation(51).title
    # the engine writes at a boundary the pattern of the duct before it
    assert [line.at(s).model for s in (0, 199, 200, 200.0001, 210, 300, 499, 500, 900)] == [
        16, 16, 16, 16, 6, 6, 51, 51, 51]
    assert line.ranges(line.criteria[0]) == [(0, 200)]
    assert fp.line_criteria(drift()).ranges(fp.BARNEA) == []  # the whole line
    assert fp.correlation(99) == fp.UNIDENTIFIED


def test_the_same_number_means_what_its_correlation_says():
    assert [fp.correlation(6).pattern(n) for n in range(1, 7)] == [
        fp.LIQUID, fp.GAS, fp.DISTRIBUTED, fp.INTERMITTENT, fp.TRANSITION, fp.SEGREGATED]
    assert [fp.correlation(7).pattern(n) for n in range(3, 7)] == [fp.BUBBLE, fp.SLUG, fp.STRATIFIED, fp.MIST]
    assert fp.correlation(16).pattern(1) == fp.BUBBLE  # and not a line full of liquid
    for number, correlation in fp.BLACK_BOX.items():
        assert fp.correlation(number).codes[2:] == correlation


def test_a_correlation_whose_pattern_the_engine_does_not_record_is_said_not_guessed():
    line = fp.line_criteria(black_box(6, 16))
    lengths = [0, 50, 100, 150, 200]
    assert fp.decode(line, lengths, [1, 1, 1, 2, 1]) == [
        fp.NOT_RECORDED, fp.NOT_RECORDED, fp.NOT_RECORDED, fp.SLUG, fp.BUBBLE]
    # the liquid holdup tells the cells with a single phase
    assert fp.decode(line, lengths, [1, 1, 1, 2, 1], [1, 0.4, 0, 0.5, 0.5]) == [
        fp.LIQUID, fp.NOT_RECORDED, fp.GAS, fp.SLUG, fp.BUBBLE]
    assert fp.decode(line, lengths[:3], [1, 1, 1], [1, 1, 1]) == [fp.LIQUID] * 3  # a line full of liquid: a real 1
    # an engine that records it: every number is what the correlation says
    assert fp.decode(line, lengths[:3], [1, 4, 6]) == [fp.LIQUID, fp.INTERMITTENT, fp.SEGREGATED]


def test_only_the_pattern_columns_are_recognised():
    for name in (PATTERN, "Phase pattern indicator (-) F", "Phase pattern indicator (-)"):
        assert fp.is_pattern_column(name)
    assert not fp.is_pattern_column("Holdup de liquido (-) C")


# ---------------------------------------------------------------- the criterion of the run


def test_the_criteria_go_through_the_runs_manifest():
    for doc in (drift(), drift(mapaArranjo=1), black_box(16, 6, 51)):
        line = fp.line_criteria(doc)
        assert fp.from_record(json.loads(json.dumps(line.to_record()))) == line
    for bad in (None, [], "x", [[0, 1]], [[0, None, "other", None]], [["a", None, "barnea", None]]):
        assert fp.from_record(bad) is None


def test_a_run_records_what_chose_its_patterns(fake_engine, case, tmp_path):  # noqa: F811
    from marlim3_ui.core import jobs

    svc = jobs.JobService(tmp_path / "storage")
    job = _wait(svc, svc.start(svc.plan(case, fake_engine, ""), False))
    out = Path(job.output)
    assert json.loads((out / results.MANIFEST_FILE).read_text())[results.FLOW_PATTERNS] == [[0.0, None, "barnea", None]]
    found = case_model.load(out, results.input_model(out))
    assert found.path == case and found.criteria.criteria == (fp.BARNEA,) and not found.changed
    case.write_text(json.dumps(drift(mapaArranjo=1)))  # edited after the run: the run's criterion stays
    found = case_model.load(out, results.input_model(out))
    assert found.changed and not found.criteria_changed and found.criteria.criteria == (fp.BARNEA,)


def test_a_model_changed_after_a_run_that_recorded_nothing_is_told(tmp_path):
    folder = write_run(tmp_path / "caso", drift(), [1, 2])
    path = folder.with_suffix(".mr3")
    assert case_model.load(folder, path).criteria.criteria == (fp.BARNEA,)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (folder / results.MANIFEST_FILE).write_text(json.dumps({"inputHash": digest}))  # written by an older version
    assert not case_model.load(folder, path).criteria_changed
    path.write_text(json.dumps(drift(mapaArranjo=1)))
    assert case_model.load(folder, path).criteria_changed
    path.write_text("{bad")
    assert case_model.load(folder, path).criteria == fp.LineCriteria()
    assert case_model.load(folder, None).path is None


def test_a_model_with_english_keys_gives_the_same_criteria():
    from marlim3_ui.core import translation

    doc = black_box(16, 6)
    english = translation.to_en(doc)
    assert english != doc
    assert fp.line_criteria(case_model.parse_model(json.dumps(english).encode())) == fp.line_criteria(doc)
    for bad in (b"[1]", b"\xff\xfe", b"{"):
        assert case_model.parse_model(bad) is None


def test_the_models_are_read_once_until_they_change(tmp_path):
    folder = write_run(tmp_path / "caso", drift(), [1, 2])
    found = rs.CaseFolder(folder, sorted(folder.glob("*.dat")))
    store = case_model.ModelStore()
    assert store.peek(found) == case_model.CaseModel()  # never reads
    first = store.get(found)
    assert first.criteria.criteria == (fp.BARNEA,) and store.get(found) is first is store.peek(found)
    folder.with_suffix(".mr3").write_text(json.dumps(black_box(16)))
    assert [c.model for c in store.get(found).criteria.criteria] == [16]
    store.retain([])
    assert store.peek(found) == case_model.CaseModel()


# ---------------------------------------------------------------- what the legend says


def shown(name, doc, lengths, numbers, holdups=None, changed=False):
    return fp.Shown(name, fp.line_criteria(doc), lengths, numbers, holdups, changed)


def test_criteria_that_number_alike_share_one_list():
    blocks = fp.legend([shown("a", drift(), [0, 50], [1, 2]), shown("b", drift(mapaArranjo=1), [0, 50], [1, 2])])
    assert len(blocks) == 1 and blocks[0].codes == fp.DRIFT_CODES
    assert [(s.criterion.key, s.cases) for s in blocks[0].sources] == [("barnea", ("a",)), ("barneaComplete", ("b",))]
    same = fp.legend([shown("a", drift(), [0], [1]), shown("b", drift(), [0], [1])])
    assert [s.cases for s in same[0].sources] == [()]  # one criterion for every case: they are not named
    assert fp.legend([]) == ()


def test_a_line_that_mixes_criteria_says_where_each_one_is():
    blocks = fp.legend([shown("a", black_box(16, 6, 16), [0, 50, 110, 160, 210], [1, 2, 1, 1, 1])])
    assert [b.sources[0].criterion.title for b in blocks] == ["Gomez", "Beggs & Brill"]
    assert blocks[0].sources[0].ranges == ((0, 100), (200, 300)) and blocks[1].sources[0].ranges == ((100, 200),)
    assert blocks[1].codes == ((1, fp.NOT_RECORDED),)


def test_every_pattern_has_a_name_and_a_drawing():
    patterns = {p for codes in (fp.DRIFT_CODES, fp.MECHANISTIC_CODES, *fp.BLACK_BOX.values()) for _n, p in codes}
    patterns |= {fp.LIQUID, fp.GAS, fp.NOT_RECORDED, fp.UNKNOWN}
    assert patterns <= set(fp.DRAWN) and set(fp.DRAWN.values()) <= set(flow_art._PAINTERS)
    for language in LANGUAGES:
        assert {f"pattern.{p}" for p in fp.DRAWN} <= set(catalogue(language))


def test_liquid_gas_and_pipe_are_told_apart_in_both_themes(qtbot, prefs):  # noqa: F811
    for name, colors in FLOW.items():
        assert contrast(colors.liquid, colors.gas) >= 3
        assert contrast(colors.wall, tokens_for(name).surface) >= 3
    for pattern in fp.DRAWN:  # each drawing keeps to its box
        image = QImage(80, 40, QImage.Format.Format_RGB32)
        image.fill(QColor("#123456"))
        p = QPainter(image)
        flow_art.paint_pattern(p, 10, 10, 20, pattern)
        p.end()
        assert image.pixelColor(10 + int(10 * flow_art.ASPECT), 20) != QColor("#123456")
        assert all(image.pixelColor(x, 5) == QColor("#123456") for x in range(80))


# ---------------------------------------------------------------- the legend on the charts


def _select(qtbot, view, *names):
    variables = view.boxes["production"].variables
    qtbot.waitUntil(lambda: variables.count() > 0, timeout=5000)
    variables.clearSelection()
    for i in range(variables.count()):
        if any(dat.fold(variables.item(i).text()).startswith(n) for n in names):
            variables.item(i).setSelected(True)


def _show(window, *folders, view):  # noqa: F811
    window.show_results(list(folders))
    ws = window.results.folders
    ws.show_view(view)
    return ws


def test_a_profile_of_the_pattern_has_the_legend_titled_with_the_criterion(window, tmp_path, qtbot):  # noqa: F811
    ws = _show(window, write_run(tmp_path / "caso", drift(), [1, 1, 2, 2, -2]), view="profiles")
    view = ws.profiles
    _select(qtbot, view, "pressao")
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 1, timeout=5000)
    assert view.plot.patterns is None  # no pattern drawn
    _select(qtbot, view, "pressao", "indicador")
    qtbot.waitUntil(lambda: view.plot.patterns is not None, timeout=5000)
    text = view.plot.patterns.text()
    assert text.startswith(tr("pattern.criterion.barnea") + " · ")
    assert "−2 " + tr("pattern.annularChurn") in text and "2 " + tr("pattern.slug") in text
    legend = view.plot.patterns
    axis = view.plot.getPlotItem().getAxis("bottom")
    qtbot.waitUntil(lambda: legend.geometry().width() > 0, timeout=5000)  # laid out
    assert legend.geometry().top() >= axis.geometry().bottom()  # under the chart: it never covers a curve
    curve = view.plot.named_curves()[0]
    view.slider.setValue(view.slider.maximum())  # another instant: nothing is built again
    qtbot.waitUntil(lambda: list(curve.getData()[1])[:1] == [101], timeout=5000)
    assert view.plot.patterns is legend
    _select(qtbot, view, "pressao")
    qtbot.waitUntil(lambda: view.plot.patterns is None, timeout=5000)


def test_compared_cases_say_whose_criterion_is_whose(window, tmp_path, qtbot):  # noqa: F811
    ws = _show(window, write_run(tmp_path / "um", drift(), [1, 2]),
               write_run(tmp_path / "dois", black_box(6, 16), [1, 1, 1, 1, 2, 1]), view="profiles")
    view = ws.profiles
    _select(qtbot, view, "indicador")
    qtbot.waitUntil(lambda: view.plot.patterns is not None and len(view.plot.patterns.blocks) == 3, timeout=5000)
    lines = view.plot.patterns.text().splitlines()
    assert lines[0].startswith(tr("pattern.criterion.barnea") + " · um · ")
    assert lines[1] == "Beggs & Brill · dois, " + tr("pattern.range", start=0, end=100, unit="m") + " · 1 " + tr(
        "pattern.notRecorded")
    assert lines[2].startswith("Gomez · dois, " + tr("pattern.range", start=100, end=200, unit="m"))
    us.set_current(us.UnitSystem(overrides={"length": "ft"}))
    try:
        assert tr("pattern.range", start=0, end=328.084, unit="ft") in view.plot.patterns.text()
    finally:
        us.set_current(us.UnitSystem())


def test_a_trend_of_the_pattern_has_the_legend_of_its_position(window, tmp_path, qtbot):  # noqa: F811
    ws = _show(window, write_run(tmp_path / "caso", black_box(6, 16), [1, 1, 1, 2]), view="trends")
    view = ws.trends
    _select(qtbot, view, "indicador")
    qtbot.waitUntil(lambda: view.plot.patterns is not None, timeout=5000)
    assert view.plot.patterns.text().startswith("Gomez")  # at 150 m, the second duct


def test_the_profiles_of_a_parametric_study_have_the_legend(window, tmp_path, qtbot):  # noqa: F811
    from marlim3_ui.tests.test_parametric import write_standard

    folder = write_standard(tmp_path / "padrao")
    folder.with_suffix(".mr3").write_text(json.dumps(drift(mapaArranjo=1)))
    for path in folder.glob("PERFISP-*.dat"):
        lines = path.read_text().splitlines()
        rows = [f"{line}{1 + i % 2} ;" for i, line in enumerate(lines[2:])]
        path.write_text("\n".join([lines[0], f"{lines[1]}{PATTERN};", *rows]) + "\n")
    ws = _show(window, folder, view="parametric-profiles")
    view = ws.parametric_profiles
    qtbot.waitUntil(lambda: len(view.plot.named_curves()) == 2, timeout=5000)
    assert view.plot.patterns is None
    variable = view.combos["variable"]
    variable.setCurrentIndex(variable.findData(PATTERN))
    qtbot.waitUntil(lambda: view.plot.patterns is not None, timeout=5000)
    assert view.plot.patterns.text().startswith(tr("pattern.criterion.barneaComplete"))


def test_the_legend_fits_its_width_and_hides_with_the_charts_legend(qtbot, prefs):  # noqa: F811
    plot = MultiAxisPlot()
    qtbot.addWidget(plot)
    plot.resize(1400, 500)
    plot.show()
    plot.add_curve([0, 1, 2], [1, 2, 2], "-", "arranjo", "#0072B2")
    plot.set_patterns((fp.Block((fp.Source(fp.BARNEA),), fp.DRIFT_CODES),))
    plot.finish()
    view = plot.getPlotItem().getViewBox()

    def heights():
        plot.getPlotItem().layout.activate()
        return round(plot.patterns.geometry().height()), round(view.geometry().height())

    wide, chart = heights()
    plot.resize(300, 500)
    narrow, squeezed = heights()
    assert narrow > wide and squeezed < chart  # its entries wrapped
    plot.resize(1400, 500)
    assert heights() == (wide, chart)  # and went back to one line
    plot_menu.set_legend(plot, False)
    assert not plot.patterns.isVisible() and heights()[1] == chart + wide  # hidden, it takes no room
    plot.set_patterns(plot.patterns.blocks)
    assert not plot.patterns.isVisible()  # drawn again, it stays hidden
    plot_menu.set_legend(plot, True)
    assert heights() == (wide, chart)
    plot.reset("x")
    assert plot.patterns is None


def test_an_image_of_the_chart_has_the_legend(qtbot, prefs):  # noqa: F811
    plot = MultiAxisPlot()
    qtbot.addWidget(plot)
    plot.resize(900, 500)
    plot.show()
    plot.add_curve([0, 1, 2], [1, 2, 2], "-", "arranjo", "#0072B2")

    def liquid(image):
        want = QColor(FLOW[theme.tokens().name].liquid)
        return sum(image.pixelColor(x, y) == want for x in range(0, image.width(), 2)
                   for y in range(image.height() * 3 // 4, image.height()))

    def drawing():
        image = QImage(1200, 700, QImage.Format.Format_RGB32)
        plotting._paint_plot(plot.getPlotItem(), image, 1200, 700)
        return image

    assert liquid(drawing()) == 0
    plot.set_patterns((fp.Block((fp.Source(fp.BARNEA),), fp.DRIFT_CODES),))
    plot.finish()
    assert liquid(drawing()) > 50
    assert liquid(plot.grab().toImage()) > 50
