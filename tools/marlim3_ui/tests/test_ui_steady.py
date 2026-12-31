"""Modelos › Permanente: XY beside the steady-state form; geometry, selected settings, fluids, flow model,
boundary conditions.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_steady.py``
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QItemSelectionModel, QSettings, QStandardPaths, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.app.context import AppContext, install  # noqa: E402
from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.core import steady as st  # noqa: E402
from marlim3_ui.ui import problems as problems_mod  # noqa: E402
from marlim3_ui.ui import theme  # noqa: E402
from marlim3_ui.ui.main_window import MainWindow, windows  # noqa: E402
from marlim3_ui.ui.services import Services, services  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DEMO = REPO / "demos" / "simplifiedProduction" / "simplifiedProduction.mr3"


@pytest.fixture
def prefs(tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    app.setOrganizationName("Marlim3Test")
    app.setApplicationName(f"steady-{tmp_path.name}")
    theme.apply(app, theme.LIGHT)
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
def tab(prefs, tmp_path, qtbot):
    w = MainWindow(prefs)
    w.resize(1600, 1000)
    w.show()
    folder = tmp_path / "case"
    shutil.copytree(DEMO.parent, folder)
    t = w.open_path(folder / DEMO.name)
    t.show_view("steady")
    for _ in range(20):
        QApplication.processEvents()
    yield t
    w.hide()


def _saved(t) -> dict:
    t.docs.flush()
    return json.loads(t.docs.doc.text)


def test_permanente_holds_the_xy_and_gives_it_back(tab):
    assert tab.view_buttons["steady"].text() in ("Permanente", "Steady state")
    assert tab.xy.parent() is tab.steady.slot and tab.xy.isVisible()
    shot = os.environ.get("STEADY_SHOT")
    if shot:
        tab.window().grab().save(shot)
        bar = tab.steady.form_scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        QApplication.processEvents()
        tab.window().grab().save(shot.replace(".png", "-2.png"))
    tab.show_view("overview")
    assert tab.xy.parent() is tab.overview.split and tab.overview.split.indexOf(tab.xy) == 0
    tab.show_view("steady")
    assert tab.xy.parent() is tab.steady.slot


def test_settings_and_fluids_write_the_model(tab):
    geo, s = tab.steady.geometry_settings, tab.steady.selected_settings
    assert tab.steady.sections[:2] == (geo, s)  # the geometry apart from the selected settings
    assert (geo.title.text(), s.title.text()) == (i18n.tr("steady.geometry"), i18n.tr("steady.selected"))
    assert list(geo.fields) == [path for path, _kind in st.GEOMETRY] and "xProdInicio" in geo.fields
    assert list(s.fields) == ["Avancado/acopColAnulPermForte", "Formacao/TempoProducao"]
    assert "(" in s.labels["Formacao/TempoProducao"].text()  # its unit, from the schema
    assert s.fields["Avancado/acopColAnulPermForte"].placeholderText() == "0"  # the default, greyed
    field = s.fields["Formacao/TempoProducao"]
    field.setText("30")
    field.setModified(True)
    field.commit()
    assert _saved(tab)["initialConfig"]["formation"]["productionTime"] == 30  # English keys kept
    assert geo.fields["xProdInicio"].isVisibleTo(geo)  # modoXY is on
    assert geo.fields["xServInicio"].isVisibleTo(geo) == (_saved(tab)["initialConfig"].get("gasLine") is True)
    geo.fields["modoXY"].click()
    assert _saved(tab)["initialConfig"]["xyMode"] is False
    assert not geo.fields["xProdInicio"].isVisibleTo(geo)
    f = tab.steady.fluids
    item = f.table.item(0, 2)  # RGO of fluid 0
    item.setText("120")
    assert _saved(tab)["productionFluid"][0]["gor"] == 120
    f.mode.buttons["table"].click()
    assert _saved(tab)["initialConfig"]["flashTableFluidModel"] is True


def test_a_transient_model_is_told_most_settings_are_for_steady_runs_only(tab):
    from marlim3_ui.core import run_mode as rm
    steady = tab.steady
    assert not steady.notice.isVisibleTo(steady)  # a steady-state model
    assert tab.docs.set_values(rm.regime_changes(tab.docs.model, "transient"))
    for _ in range(5):
        QApplication.processEvents()
    assert steady.notice.isVisibleTo(steady) and steady.notice_text.text() == i18n.tr("steady.transient")
    assert i18n.catalogue("en")["steady.transient"] == ("This model runs in transient mode. Most of the settings "
                                                        "below apply to steady-state runs only.")
    steady.to_steady.click()
    assert rm.regime(tab.docs.model) == "steady"


def test_flow_model_drift_and_black_box(tab, monkeypatch):
    flow = tab.steady.flow
    assert flow.drift.isChecked() and flow.drift_box.isVisibleTo(flow)
    flow.correlation.setCurrentIndex(flow.correlation.findData(4))
    flow.correlation.activated.emit(flow.correlation.currentIndex())
    patterns = _saved(tab)["initialConfig"]["correlationsByPattern"]
    assert patterns == {"stratified": 4, "slugBubble": 4, "annularChurn": 4}
    flow.drift.click()
    assert _saved(tab)["initialConfig"]["driftModel"] is False
    assert flow.black_box.isVisibleTo(flow)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    flow.vertical.setCurrentIndex(flow.vertical.findData(3))
    flow.horizontal.setCurrentIndex(flow.horizontal.findData(6))
    flow.angle.setValue(45)
    assert flow.apply_black_box()
    assert "4" in asked[0]
    assert [p.get("ssFlowModel") for p in _saved(tab)["productionPipe"]] == [3, 3, 6, 3]
    tab.docs.undo()  # one undo step for the whole change
    assert all("ssFlowModel" not in p for p in _saved(tab)["productionPipe"])


def test_flow_model_51_is_offered_and_says_what_it_needs(tab, monkeypatch):
    """TUFFP's unified model (the engine's 51, not in the schema yet): an external library, told when chosen."""
    flow = tab.steady.flow
    assert tab.docs.set_values(st.set_changes(tab.docs.model, st.setting_pointer(st.DRIFT), False))
    flow.refresh(tab.docs.model)
    for box in (flow.vertical, flow.horizontal):
        assert box.itemText(box.findData(51)) == "51 · TUFFP UM 2026"
    assert not flow.tuffp_note.isVisibleTo(flow)
    flow.vertical.setCurrentIndex(flow.vertical.findData(51))
    flow.vertical.activated.emit(flow.vertical.currentIndex())
    assert flow.tuffp_note.isVisibleTo(flow) and "MARLIM3_TUFFP_LIB" in flow.tuffp_note.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    flow.angle.setValue(45)
    assert flow.apply_black_box()
    pipes = _saved(tab)["productionPipe"]
    assert [p.get("ssFlowModel") for p in pipes].count(51) == 3
    assert "3 × TUFFP UM 2026" in flow.summary.text()
    assert not [m for m in problems_mod.schema_issues(tab.docs) if "correlacaoMR2" in m.pointer
                or "ssFlowModel" in m.pointer]  # the schema has no list of values: 51 is accepted


def test_boundary_conditions_edit_one_or_many(tab, monkeypatch):
    bc = tab.steady.boundary
    table = bc.table
    rows = {(r.group, r.quantity): i for i, r in enumerate(table.rows)}
    assert table.item(rows[("separator", "pressao")], 4).text() == "kgf/cm2"
    table.item(rows[("separator", "pressao")], table.VALUE).setText("12")
    assert _saved(tab)["separator"]["pressure"] == [12]
    bc.kind.buttons["temperature"].click()
    bc.kind.changed.emit("temperature")
    shown = bc.targets()
    assert shown and all(r.kind == "temperature" for r in shown)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    bc.operation.setCurrentIndex(bc.operation.findData("add"))
    bc.amount.setText("5")
    assert bc.apply()
    saved = _saved(tab)
    assert saved["ipr"][0]["temperatures"] == [95] and saved["gasInj"]["temperature"] == [45]
    table = bc.table
    gas = next(i for i, r in enumerate(table.rows) if r.group == "gasSource")
    table.item(gas, 0).setCheckState(Qt.CheckState.Checked)
    assert _saved(tab)["gasSource"][0]["active"] is True


def test_one_value_is_pasted_in_the_boundary_conditions_selected(tab, monkeypatch):
    table = tab.steady.boundary.table
    rows = [i for i, r in enumerate(table.rows) if r.kind == "temperature"]
    assert len(rows) > 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    before = _saved(tab)
    table.setCurrentCell(rows[-1], table.VALUE)
    for r in rows:
        table.selectionModel().select(table.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                                      | QItemSelectionModel.SelectionFlag.Rows)
    QApplication.clipboard().setText("55")
    QTest.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    saved = _saved(tab)
    assert saved["ipr"][0]["temperatures"] == [55] and saved["gasInj"]["temperature"] == [55]
    assert saved["separator"] == before["separator"]
    tab.docs.undo()
    assert _saved(tab) == before


def test_the_steady_form_shows_and_takes_values_in_the_units_chosen(tab, monkeypatch):
    from marlim3_ui.core import unit_system as us
    from marlim3_ui.ui.live import broadcast_units
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        broadcast_units()
        for _ in range(5):
            QApplication.processEvents()
        bc = tab.steady.boundary
        table = bc.table
        rows = {(r.group, r.quantity): i for i, r in enumerate(table.rows)}
        sep = rows[("separator", "pressao")]
        assert table.item(sep, 4).text() == "psi"
        table.item(sep, table.VALUE).setText("1 bar")  # a unit typed wins over the one shown
        assert _saved(tab)["separator"]["pressure"] == [pytest.approx(1.0197162129779)]
        table = bc.table
        table.item(sep, table.VALUE).setText("14.223343")
        assert _saved(tab)["separator"]["pressure"] == [pytest.approx(1.0, rel=1e-6)]
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        bc.kind.changed.emit("temperature")
        bc.operation.setCurrentIndex(bc.operation.findData("add"))
        bc.amount.setText("9")  # 9 °F more is 5 °C more
        assert bc.apply()
        saved = _saved(tab)
        assert saved["ipr"][0]["temperatures"] == [pytest.approx(95)]
        warned = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
        bc.operation.setCurrentIndex(bc.operation.findData("multiply"))
        bc.amount.setText("2")  # °C × 2 is not °F × 2: refused
        assert not bc.apply() and warned
        assert _saved(tab)["ipr"][0]["temperatures"] == [pytest.approx(95)]
    finally:
        us.set_current(us.UnitSystem())


def test_bulk_set_and_add_refuse_rows_of_different_units(tab, monkeypatch):
    """C3: the "flow" kind mixes gas and liquid rates (and kg/s, ppm): one amount cannot fit them all."""
    from marlim3_ui.core import steady as st
    bc = tab.steady.boundary
    rows = [st.Boundary(pointer=f"/a/{q}", group="g", item="0", quantity=q, kind="flow", value=1, active=True,
                        owner="/a", series=0) for q in ("vazaoGas", "vazaoLiquido")]
    units = {"/a/vazaoGas": "sm3/d", "/a/vazaoLiquido": "kg/s"}
    monkeypatch.setattr("marlim3_ui.ui.edit.steady_view.unit_of", lambda docs, p: units[p])
    monkeypatch.setattr(bc, "targets", lambda: rows)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    bc.operation.setCurrentIndex(bc.operation.findData("add"))
    bc.amount.setText("10")
    assert not bc.apply() and warned
