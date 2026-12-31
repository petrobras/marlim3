"""The run logs in Simulação and in the bottom panel: the engine's ``simulacao.log`` as a report, other logs as text.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_logs.py``
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QSettings, QStandardPaths, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import run_log  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.core.jobs import Job  # noqa: E402
from marlim3_ui.tests.test_run_log import END, RULE, STEP, entry, log  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

DEMO = Path(__file__).resolve().parents[3] / "demos" / "simplifiedProduction" / "producaoSimplificado.mr3"
FAILED = log(STEP, entry("FALHA", "1003", RULE + "tempExterna requerida", "#/dutosServico/0/condicoesIniciais/tempExterna"),
             entry("FALHA", "1003", RULE + "BSW > 1", "#/fluidosProducao", "BSW>1"))


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


@pytest.fixture
def window(qapp, tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    qapp.setOrganizationName("Marlim3Test")
    qapp.setApplicationName(f"logs-{tmp_path.name}")
    theme.apply(qapp, theme.LIGHT)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    ctx = install(AppContext())
    ctx.set_services(Services(prefs, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    w = MainWindow(prefs)
    w.resize(1500, 900)
    w.show()
    settle()
    yield w
    services().jobs.stop_all()
    for w in list(windows()):
        for t in w.documents.all_tabs():
            t.docs.doc = None
    ctx.workspace.clear()
    for w in QApplication.topLevelWidgets():
        if isinstance(w, MainWindow):
            w.deleteLater()


@pytest.fixture
def job(window, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    model = Path(shutil.copy(DEMO, tmp_path))
    job = Job("j1", str(model), str(out), {"id": "a", "name": "A"}, state="failed", startedAt="2026-12-22T10:00:00")
    services().jobs.jobs[job.id] = job
    yield job
    services().jobs.jobs.pop(job.id, None)


def line_of(tab) -> str:
    """The line of Texto with the cursor."""
    return tab.text.edit.textCursor().block().text().strip()


def write(job: Job, name: str, text: str) -> None:
    (Path(job.output) / name).write_text(text, encoding="utf-8")


def test_the_engine_s_log_is_a_report_and_its_json_a_click_away(window, job):
    write(job, "simulacao.log", FAILED)
    window.show_page("simulation")
    window.simulation.show_log(job.id)
    settle()
    panel, view = window.simulation.log_panel, window.simulation.log_view
    text = view.toPlainText()
    assert text.startswith(tr("logs.failed")) and "caso.mr3 · 2026-02-03 07:05 · Marlim 3.10.3" in text
    assert tr("logs.section.error", count=2) in text and tr("logs.step.json") in text
    assert "tempExterna requerida" in text and "{" not in text and "codigo" not in text
    assert view.raw_cb.isVisible() and not panel.autoscroll.isVisible()
    view.raw_cb.click()
    assert view.toPlainText() == FAILED and panel.autoscroll.isVisible()
    view.raw_cb.click()
    assert view.toPlainText() == text
    panel.log_filter.setText("bsw")
    assert "BSW > 1" in view.toPlainText() and "tempExterna" not in view.toPlainText()
    assert tr("logs.section.error", count=1) in view.toPlainText()
    panel.log_filter.setText("nada disso")
    assert tr("logs.noMatch", text="nada disso") in view.toPlainText()


def test_a_run_with_warnings_and_one_without(window, job):
    warning = entry("AVISO", "1003", RULE + "Busca de valores iniciais atingiu maximo de iteracoes")
    write(job, "simulacao.log", log(STEP, *[warning] * 12, END, status="sucesso"))
    window.simulation.show_log(job.id)
    view = window.simulation.log_view
    text = view.toPlainText()
    assert text.startswith(tr("logs.doneWarnings")) and tr("logs.section.warning", count=12) in text
    assert text.count("Busca de valores") == 1 and tr("logs.times", count=12) in text
    write(job, "simulacao.log", log(STEP, END, status="sucesso"))
    window.simulation.log_panel.refresh()
    assert view.toPlainText().startswith(tr("logs.done") + "\n") and tr("logs.step.finished") in view.toPlainText()


def test_other_logs_stay_as_they_are(window, job):
    write(job, "stdout.log", "passo 1\npasso 2 ok\n")
    window.show_page("simulation")
    window.simulation.show_log(job.id)
    settle()
    panel, view = window.simulation.log_panel, window.simulation.log_view
    assert view.toPlainText() == "passo 1\npasso 2 ok\n"
    assert not view.raw_cb.isVisible() and panel.autoscroll.isVisible()
    panel.log_filter.setText("OK")
    assert view.toPlainText() == "passo 2 ok"
    panel.log_filter.clear()
    write(job, "simulacao.log", FAILED[:200])  # being written: text until it is whole
    panel.fill_files()
    assert view.toPlainText() == FAILED[:200] and not view.raw_cb.isVisible()
    write(job, "simulacao.log", FAILED)
    panel.refresh()
    assert view.toPlainText().startswith(tr("logs.failed"))


def test_an_unchanged_log_is_not_read_again(window, job, monkeypatch):
    write(job, "simulacao.log", FAILED)
    window.simulation.show_log(job.id)
    reads = []
    monkeypatch.setattr(run_log, "read", lambda path: reads.append(path))
    window.simulation.log_panel.refresh()  # the timer's tick
    assert not reads


def test_a_property_opens_in_the_model(window, job):
    write(job, "simulacao.log", FAILED)
    window.simulation.show_log(job.id)
    view = window.simulation.log_view
    links = [pointer for pointer, _line in view._links]
    assert links == ["/dutosServico/0/condicoesIniciais/tempExterna", "/fluidosProducao"]
    assert f'title="{tr("logs.goto")}"' in view.report.toHtml()
    view.report.anchorClicked.emit(QUrl("1"))
    settle()
    tab = window.current_tab()
    assert window.current_page() == "models" and tab.path == Path(job.input) and tab.current_view() == "text"
    assert line_of(tab).startswith('"fluidosProducao"')
    view.report.anchorClicked.emit(QUrl("0"))
    settle()
    assert line_of(tab).startswith('"tempExterna"')
    text = tab.docs.doc.text
    at = text.index('"tempExterna"', text.index('"dutosServico"'))
    assert tab.docs.set_document_text(text[:at] + '"outra"' + text[at + len('"tempExterna"'):])
    view.report.anchorClicked.emit(QUrl("0"))  # a property that is missing: the closest there is
    settle()
    assert line_of(tab).startswith('"condicoesIniciais"')


def test_a_syntax_failure_opens_its_line(window, job):
    broken = DEMO.read_text(encoding="utf-8").replace(",", "", 1)
    Path(job.input).write_text(broken, encoding="utf-8")
    write(job, "simulacao.log", log(entry("FALHA", "1001", "O arquivo lido apresentou falha na sintaxe JSON:Verificar",
                                          "Posicao = 31", "Falta virgula", 3)))
    window.simulation.show_log(job.id)
    view = window.simulation.log_view
    assert view._links == [("", 3)]
    view.report.anchorClicked.emit(QUrl("0"))
    settle()
    tab = window.current_tab()
    assert tab.current_view() == "text" and tab.text.edit.textCursor().blockNumber() == 2


def test_the_report_follows_the_language_and_the_theme(window, job, qapp):
    write(job, "simulacao.log", FAILED)
    window.show_page("simulation")
    window.simulation.show_log(job.id)
    view = window.simulation.log_view
    light = view.report.toHtml()
    try:
        window.set_language("en")
        settle()
        assert view.toPlainText().startswith("Failure in the simulation") and view.raw_cb.text() == "Show the JSON"
        window.set_theme("dark")
        settle()
        assert theme.tokens().error in view.report.toHtml() and theme.tokens().error not in light
    finally:
        window.set_theme("light")
        window.set_language("pt-BR")


def test_the_bottom_panel_shows_the_output_then_the_report(window, job):
    write(job, "stdout.log", "passo 1\n")
    window.set_bottom_visible(True)
    window.bottom.show_log(job.id)
    settle()
    tail = window.bottom.log
    assert tail.view.toPlainText() == "passo 1\n" and "stdout.log" in tail.label.text()
    write(job, "simulacao.log", FAILED)
    write(job, "resultado.log", "out/PERFISP-0.dat\n")  # a list of files: not what tells how the run went
    tail.refresh()
    assert tail.view.toPlainText().startswith(tr("logs.failed")) and "simulacao.log" in tail.label.text()
    assert tail.view.raw_cb.isVisible() and tail.view.report.verticalScrollBar().value() == 0
    tail.view.report.anchorClicked.emit(QUrl("1"))
    settle()
    assert window.current_page() == "models" and window.current_tab().current_view() == "text"
    tail.show_job(None)
    assert tail.view.toPlainText() == "" and tail.label.text() == tr("logs.noJobs")
