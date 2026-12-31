"""Error bars: a message goes once what it tells is put right, and *Verificar erros* checks again.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_errors.py``
"""

from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtWidgets import QPushButton  # noqa: E402

from marlim3_ui.app.services import SETTINGS, TOOL, VALUE  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.ui.problems import problems as problems_of  # noqa: E402
from marlim3_ui.core.jobs.plan import FILES  # noqa: E402
from marlim3_ui.core.settings import Settings  # noqa: E402
from marlim3_ui.tests.test_ui_core import fake_engine  # noqa: E402,F401  (fixtures)
from marlim3_ui.tests.test_ui_logs import DEMO, settle, window  # noqa: E402,F401
from marlim3_ui.ui.launcher import launch  # noqa: E402
from marlim3_ui.ui.services import services  # noqa: E402
from marlim3_ui.ui.shell.run_menu import fill_run_menu  # noqa: E402

API, PVT = "/fluidosProducao/0/api", "/configuracaoInicial/pvtsimArq"
READS = "/configuracaoInicial/latente"  # the engine opens the table


@pytest.fixture
def tab(window, tmp_path):  # noqa: F811
    shutil.copytree(DEMO.parent, tmp_path / "case")
    return window.open_path(tmp_path / "case" / DEMO.name)


@pytest.fixture
def said(window):  # noqa: F811
    """The notices shown."""
    out: list[str] = []
    services().notice.connect(out.append)
    return out


def told(owner) -> str:
    """The message in the bar of a window or of a tab; "" for none."""
    return "" if owner.banner.isHidden() else owner.banner.text.text()


def button(owner, key: str) -> QPushButton:
    return next(b for b in owner.banner.findChildren(QPushButton) if b.text() == tr(key))


# ---------------------------------------------------------------- the bar of a tab


def test_a_parse_error_goes_once_the_text_is_valid_again(tab):
    good = tab.docs.doc.text
    tab.docs.set_document_text(good.replace(",", "", 1))
    settle()
    assert tr("table.invalidDoc") in told(tab)
    tab.docs.set_document_text(good)
    assert not told(tab)


def test_a_refused_edit_is_told_until_the_next_one_is_accepted(tab):
    assert not tab.docs.edit_text("/separador/tempo", "abc")
    tab.docs.edit_text(API, "21")  # the same click may commit a cell and then do its own edit: still told
    assert told(tab)
    settle()
    tab.docs.edit_text(API, "22")
    assert not told(tab)


def test_a_failed_save_is_told_until_the_file_is_saved(tab, monkeypatch):
    def full(*_a, **_k):
        raise OSError("disco cheio")

    tab.docs.edit_text(API, "21")
    with monkeypatch.context() as m:
        m.setattr(type(tab.docs.doc), "save", full)
        assert not tab.docs.save()
    settle()
    tab.docs.edit_text(API, "22")  # an edit does not save it
    assert "disco cheio" in told(tab)
    assert tab.docs.save() and not told(tab)


def test_a_failed_run_is_told_until_the_model_is_corrected_and_saved(tab):
    tab.runs.runFailed.emit("Simulação falhou")
    settle()
    tab.docs.edit_text(API, "21")
    assert told(tab)  # the file is still the one that failed
    tab.docs.undo()
    assert told(tab) and not tab.docs.doc.dirty
    tab.docs.edit_text(API, "22")
    assert tab.docs.save() and not told(tab)


def test_why_a_model_cannot_run_goes_once_it_can(window, tab, fake_engine):  # noqa: F811
    window.run_tab(tab)
    settle()
    assert told(tab) == tr("bar.run.noEngine")
    tab.docs.edit_text(API, "21")
    assert told(tab)
    services().apply_settings(Settings(engines=[fake_engine]))
    settle()
    assert not told(tab)


# ---------------------------------------------------------------- Verificar erros


def test_the_check_says_what_is_wrong_until_each_error_is_corrected(window, tab):  # noqa: F811
    command = window.commands.action("model.check")
    assert command.isEnabled() and command.shortcut().toString() == "F7"
    assert command in fill_run_menu(window.command_bar.run_menu, window).actions()
    tab.docs.set_values([(PVT, "falta.tab"), (READS, True), ("/dutosProducao/2/idCorte", 99)])
    command.trigger()
    settle()
    found = told(tab)
    assert found.startswith(tr("check.found", count=2, name=DEMO.name))
    assert found.count("/dutosProducao/2/idCorte: ") == 1 and found.count(PVT) == 1  # nothing is said twice
    button(tab, "check.see").click()
    problems = window.bottom.problems
    assert window.bottom.isVisible() and window.bottom.tabs.currentWidget() is problems and problems.count == 2
    assert [i.pointer for i in problems_of(tab.docs) if i.source == FILES] == [PVT] and problems.missing_files
    tab.docs.set_values([("/dutosProducao/2/idCorte", 0)])
    assert told(tab).startswith(tr("check.found", count=1, name=DEMO.name))
    (tab.path.parent / "falta.tab").write_text("x")  # copied there with another program
    services().cameBack.emit()
    assert not told(tab) and problems.count == 0


def test_a_check_that_finds_nothing_takes_the_message_away(window, tab, said):  # noqa: F811
    tab.runs.runFailed.emit("Simulação falhou")
    settle()
    window.docs.notice.connect(said.append)
    button(tab, "menu.check").click()
    assert not told(tab)
    assert said[-1] == tr("check.none", name=DEMO.name) + " " + tr("check.runAgain")  # the engine may know more
    text = tab.docs.doc.text
    tab.docs.set_document_text(text.replace('"MULTIFASICO"', '"OUTRO"'))  # against the schema: only a warning
    window.bottom.check_btn.click()
    assert not told(tab) and said[-1] == f"{tr('check.none', name=DEMO.name)} {tr('check.warnings', count=1)}"


def test_the_check_applies_the_cell_being_edited_first(window, tab, said):  # noqa: F811
    window.docs.notice.connect(said.append)
    tab.docs.register_flusher(lambda: tab.docs.error.emit("valor recusado"))
    window.check_current()
    assert told(tab) == "valor recusado" and not said


def test_problems_leads_to_the_closest_place_when_something_is_missing(window, tab):  # noqa: F811
    tab.docs.set_values([("/configuracaoInicial/AP", True)])  # no file named: the engine reads leituraAP.json
    window.show_problems()
    problems = window.bottom.problems
    row = next(problems.topLevelItem(i) for i in range(problems.topLevelItemCount())
               if "leituraAP.json" in problems.topLevelItem(i).text(3))
    assert row.text(1) == tr("problems.src.files") and row.text(2) == "/configuracaoInicial/arquivoAP"
    problems.itemClicked.emit(row, 0)
    assert tab.current_view() == "text" and '"configuracaoInicial"' in tab.text.edit.textCursor().block().text()


# ---------------------------------------------------------------- cases that did not start


@pytest.fixture
def blocked(window, tab, fake_engine, qtbot):  # noqa: F811
    """The model names a file that is not there: the run does not start, and the window says why."""
    services().apply_settings(Settings(engines=[fake_engine], confirmReplace=False))
    tab.docs.set_values([(PVT, "falta.tab"), (READS, True)])
    tab.docs.save()
    window.run_tab(tab)
    qtbot.waitUntil(lambda: "falta.tab" in told(window), timeout=10000)
    settle()
    return services().blocked


def test_a_run_left_out_is_checked_again_when_the_model_is_corrected(window, tab, blocked, qtbot):  # noqa: F811
    assert f"• {DEMO.name} · Fake: " in told(window)
    tab.docs.edit_text(API, "21")  # not the correction: still told, after the check
    qtbot.waitUntil(lambda: not blocked._timer.isActive() and not services().tasks.active, timeout=10000)
    assert "falta.tab" in told(window)
    tab.docs.remove(PVT)  # not even saved
    qtbot.waitUntil(lambda: not told(window), timeout=10000)
    assert not blocked.cases and not blocked.message


def test_the_window_s_check_button(window, tab, blocked, said, qtbot):  # noqa: F811
    button(window, "menu.check").click()
    services().blocked.check()  # another check takes its place: the answer still comes, once
    qtbot.waitUntil(lambda: said == [tr("check.runs.left", count=1)], timeout=10000)
    assert "falta.tab" in told(window)
    (tab.path.parent / "falta.tab").write_text("x")
    button(window, "menu.check").click()
    qtbot.waitUntil(lambda: not told(window), timeout=10000)
    assert said[-1] == tr("check.runs.none")


def test_a_run_left_out_is_not_told_again_once_dismissed_or_replaced(window, tab, blocked):  # noqa: F811
    cases = list(blocked.cases)
    window.banner.close_btn.click()
    assert not blocked.cases
    tab.docs.edit_text(API, "21")
    assert not blocked._timer.isActive() and not told(window)  # nothing left to check
    blocked.cases = cases
    services().problem.emit("run", "não começou")
    settle()
    services().error.emit("outro erro")
    assert not blocked.cases and told(window) == "outro erro"


def test_running_again_starts_over(window, tab, blocked, qtbot):  # noqa: F811
    (tab.path.parent / "falta.tab").write_text("x")
    window.run_tab(tab)
    assert not told(window)
    qtbot.waitUntil(lambda: tab.runs.current_job() is not None and tab.runs.current_job().state == "completed",
                    timeout=20000)
    assert not told(window)


def test_a_case_whose_folder_another_one_took_can_run_once_that_one_ends(window, tab, fake_engine, qtbot,  # noqa: F811
                                                                         monkeypatch):
    """Two models of one name share the results folder: the second waits, and the bar says so until it can go."""
    twin = tab.path.with_suffix(".json")
    shutil.copy(tab.path, twin)
    monkeypatch.setenv("FAKE_MODE", "sleep")
    services().apply_settings(Settings(engines=[fake_engine], confirmReplace=False, parallelism=2))
    launch(window, [tab.path, twin], [fake_engine])
    jobs = services().jobs
    qtbot.waitUntil(lambda: any(j.state == "running" for j in jobs.jobs.values()), timeout=10000)
    assert twin.name in told(window) and DEMO.name not in told(window) and len(jobs.jobs) == 1
    jobs.stop_all()
    qtbot.waitUntil(lambda: not told(window), timeout=10000)


def test_an_engine_taken_out_of_the_settings_ends_its_message(window, blocked, qtbot):  # noqa: F811
    services().apply_settings(Settings())
    qtbot.waitUntil(lambda: not told(window), timeout=10000)
    assert not blocked.cases


# ---------------------------------------------------------------- other messages of the window


def test_a_file_that_did_not_open_is_told_until_it_opens(window, tab, tmp_path):  # noqa: F811
    late = tmp_path / "depois.mr3"
    assert window.open_path(late) is None
    settle()
    other = shutil.copy(DEMO, tmp_path / "outro.mr3")
    window.open_path(other)
    assert str(late) in told(window)  # another file does not put it right
    shutil.copy(DEMO, late)
    assert window.open_path(late) is not None and not told(window)


def test_a_value_refused_in_parametrization_is_told_until_the_next_one(window, tab):  # noqa: F811
    window.show_page("generator")
    window.generator.show_tab("cases")
    grid = window.generator.cases.grid
    grid.set_cell(0, 0, "10")
    grid.item(0, 0).setText("10:50:0")  # the cell keeps the text, and the edit goes on
    assert tr("ap.badSeries", key=tr("gen.column", n=1), text="10:50:0") in told(window)
    settle()
    grid.item(0, 0).setText("10:50:20")
    assert not told(window) and grid.cells(0)[:3] == ["10", "30", "50"]
    page = window.generator.ap
    services().problem.emit(VALUE, "recusado")
    settle()
    page.change(lambda _data: None)
    assert not told(window)


def test_a_path_that_leads_nowhere_is_told_until_it_is_changed(window, tab, tmp_path):  # noqa: F811
    window.show_page("simulation")
    batch = window.simulation.batch_panel
    good, wrong = str(tab.docs.doc.path), str(tmp_path / "errado.mr3")
    for edit, use in ((batch.case_edit, batch.run_case), (batch.path_edit, batch.add_path)):
        edit.setText(wrong)
        use()
        assert wrong in told(window)
        settle()
        edit.setText(good)
        assert not told(window)
    window.show_page("tools")
    tools = window.tools.tplppl
    tools.folder.setText(wrong)
    tools._convert()
    assert wrong in told(window)
    settle()
    tools.folder.setText(str(tmp_path))
    assert not told(window)


def test_the_missing_files_of_the_batch_are_named_until_it_changes(window, tmp_path):  # noqa: F811
    gone = tmp_path / "sumiu.mr3"
    shutil.copy(DEMO, gone)
    services().add_to_batch([gone])
    gone.unlink()
    window.show_page("simulation")
    window.simulation.batch_panel.run_batch()
    assert "sumiu.mr3" in told(window)  # which file, not only that there is no case to run
    settle()
    services().clear_batch()
    assert not told(window)


def test_an_option_a_converter_needs_is_told_until_it_is_given(window, tmp_path):  # noqa: F811
    window.show_page("tools")
    box = window.tools.flowedit
    sheet = tmp_path / "caso.xlsx"
    sheet.touch()
    box.source.setText(str(sheet))
    box.dest.setText(str(tmp_path / "caso.mr3"))
    box.model.setCurrentIndex(box.model.findData("tab"))
    box.run()
    assert told(window) == tr("conv.flowedit.needsPvt")
    settle()
    box.pvt.setText("fluido.tab")
    assert not told(window)
    box.template.setChecked(True)
    box.run()
    assert told(window) == tr("conv.flowedit.noTemplate")
    settle()
    window.open_path(DEMO)
    assert not told(window)


def test_a_message_goes_when_what_it_is_about_is_tried_again(window):  # noqa: F811
    svc = services()
    window.show_page("generator")
    window.generator.show_tab("cases")
    window.generator.cases.generate()
    settle()
    assert told(window) == tr("gen.noBasePath")
    window.open_path(DEMO)
    assert not told(window)
    svc.problem.emit(TOOL, "não gerou")
    settle()
    svc.settled.emit(SETTINGS, "")
    assert told(window)  # about something else
    svc.begin_tool("study")
    assert not told(window)
    svc.end_tool("study")
    svc.problem.emit(SETTINGS, "motor sem nome")
    settle()
    svc.apply_settings(Settings())
    assert not told(window)
