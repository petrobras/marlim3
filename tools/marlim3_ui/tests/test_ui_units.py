"""Units shown by the interface: Preferências › Unidades, and every view that shows or takes a value.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_units.py``
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.preferences import Preferences  # noqa: E402
from marlim3_ui.core import unit_system as us  # noqa: E402
from marlim3_ui.ui import unit_prefs  # noqa: E402
from marlim3_ui.ui.live import UnitAware, broadcast_units  # noqa: E402
from marlim3_ui.tests.test_ui_qt import model, window  # noqa: E402,F401  (fixtures)


class Probe(UnitAware, QWidget):
    def __init__(self):
        super().__init__()
        self.heard = 0

    def apply_units(self) -> None:
        self.heard += 1


@pytest.fixture
def prefs(tmp_path):
    yield Preferences(QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat))
    us.set_current(us.UnitSystem())  # the next test starts as the engine


def test_the_units_card_saves_the_system_makes_it_current_and_tells_every_widget(prefs, qtbot):
    card = unit_prefs.UnitsCard(prefs)
    probe = Probe()
    qtbot.addWidget(card)
    qtbot.addWidget(probe)
    assert card.preset.currentData() == us.ENGINE and not us.current().converts
    card.preset.setCurrentIndex(card.preset.findData(us.SI))
    assert prefs.get(pref.UNIT_SYSTEM) == us.SI and us.current().shown("kgf/cm2") == "bar"
    assert probe.heard == 1
    pressure = card.combos["pressure"]
    assert pressure.itemText(0).endswith("(bar)")  # the preset's unit, named
    pressure.setCurrentIndex(pressure.findData("psi"))
    assert prefs.get(pref.UNIT_OVERRIDES) == ["pressure=psi"] and us.current().shown("kgf/cm2") == "psi"
    assert probe.heard == 2
    again = unit_prefs.load(prefs)  # the next start
    assert again == us.UnitSystem(us.SI, {"pressure": "psi"})


def test_saved_overrides_of_unknown_quantities_or_units_are_ignored(prefs):
    prefs.set(pref.UNIT_OVERRIDES, ["pressure=m", "nothing=bar", "temperature=F"])
    assert unit_prefs.read(prefs) == us.UnitSystem(us.ENGINE, {"temperature": "F"})


def test_display_and_engine_text_convert_numbers_and_lists_but_leave_other_text():
    si = us.UnitSystem(us.SI)
    assert us.display_text(10, "kgf/cm2", system=si) == us.display_text(9.80665, "", system=si)
    assert us.display_text([100, 200], "kgf/cm2", system=si).replace(" ", "") == "98.0665,196.133"
    assert float(us.engine_text("98.0665", "kgf/cm2", system=si)) == pytest.approx(100)
    assert json.loads("[" + us.engine_text("98,665", "kgf/cm2", system=si) + "]") == [
        pytest.approx(98 / 0.980665), pytest.approx(665 / 0.980665)]  # two values, never 98.665
    assert float(us.engine_text("14.2233 psi", "kgf/cm2", system=si)) == pytest.approx(1.0, rel=1e-5)
    assert us.engine_text("abc", "kgf/cm2", system=si) == "abc"
    with pytest.raises(us.UnitError):
        us.engine_text("10 m", "kgf/cm2", system=si)


def _row(table, key):
    m = table.model
    return next(r for r in range(m.rowCount()) if m.data(m.index(r, 0), Qt.ItemDataRole.EditRole) == key)


def test_the_model_table_shows_and_takes_values_in_the_shown_units(window, model, prefs):  # noqa: F811 - pytest fixture
    window.open_path(model)
    window.docs.select("/separador")
    table = window.current_tab().table
    m = table.model
    idx = m.index(_row(table, "pressao"), 1)
    assert m.data(idx) == "10"  # the engine's kgf/cm2
    us.set_current(us.UnitSystem(us.SI))
    broadcast_units()
    idx = m.index(_row(table, "pressao"), 1)
    assert m.data(idx) == "9.80665"  # a list: the comma separates its items
    assert "bar" in m.data(m.index(_row(table, "pressao"), 0), Qt.ItemDataRole.DisplayRole)
    assert m.setData(idx, "19.6133", Qt.ItemDataRole.EditRole)
    assert window.docs.doc.value["separador"]["pressao"] == [pytest.approx(20)]
    assert m.setData(m.index(_row(table, "pressao"), 1), "14.2233 psi", Qt.ItemDataRole.EditRole)
    assert window.docs.doc.value["separador"]["pressao"] == [pytest.approx(1, rel=1e-5)]
    errors = []
    window.docs.error.connect(errors.append)
    assert not m.setData(m.index(_row(table, "pressao"), 1), "3 m", Qt.ItemDataRole.EditRole)
    assert errors and "m" in errors[0]


def test_the_fluids_table_shows_and_takes_the_units_chosen(window, model, prefs):  # noqa: F811 - fixture
    tab = window.open_path(model)
    tab.show_view("fluids")
    us.set_current(us.UnitSystem(us.FIELD))
    broadcast_units()
    fluids = tab.fluids.table
    fluids.fill(window.docs.model, [])
    heads = [fluids.horizontalHeaderItem(c).text() for c in range(fluids.columnCount())]
    assert "rgo (scf/STB)" in heads
    col = heads.index("rgo (scf/STB)")
    rgo = window.docs.model["fluidosProducao"][0]["rgo"]
    assert float(fluids.item(0, col).text()) == pytest.approx(rgo * 5.614583, rel=1e-4)
    fluids.item(0, col).setText("100 Sm3/Sm3")
    assert window.docs.model["fluidosProducao"][0]["rgo"] == pytest.approx(100)


def test_charts_follow_the_unit_system_unless_a_unit_was_chosen_for_them(prefs, qtbot, tmp_path):
    from marlim3_ui.app.context import AppContext, install
    from marlim3_ui.ui.charts import MultiAxisPlot
    from marlim3_ui.ui.services import Services

    ctx = install(AppContext())
    ctx.set_services(Services(prefs.settings, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    try:
        plot = MultiAxisPlot(export_name="units-test")
        qtbot.addWidget(plot)
        plot.reset("Comprimento", "m")
        plot.add_curve([0, 1], [10, 20], "kgf/cm2", "Pressão", "#ff0000")
        left = plot.getPlotItem().getAxis("left")
        assert left.shown_unit() == "kgf/cm2"
        us.set_current(us.UnitSystem(us.FIELD))
        broadcast_units()
        assert left.shown_unit() == "psi" and plot.getPlotItem().getAxis("bottom").shown_unit() == "ft"
        assert plot.table()[0] == ["Pressão · x (ft)", "Pressão · y (psi)"]
        assert float(plot.table()[1][1]) == pytest.approx(142.233, rel=1e-4)
        plot.units.set(left, "bar")  # chosen for this chart: kept whatever the system
        us.set_current(us.UnitSystem(us.SI))
        broadcast_units()
        assert left.shown_unit() == "bar"
        plot.units.set(left, None)  # the engine's unit, chosen: kept too
        us.set_current(us.UnitSystem(us.FIELD))
        broadcast_units()
        assert left.shown_unit() == "kgf/cm2"
    finally:
        install(AppContext())


def test_charts_export_source_values_on_log_axes_and_keep_differences_and_gas_apart(prefs, qtbot, tmp_path):
    """H7: a log axis copies 10, 100, 1000 (not 1, 2, 3); the crosshair reads in the axes' units. C4, L8:
    a subcooling gets its own axis, converted without offset; a gas rate's extra axis is in Mscf/d."""
    from marlim3_ui.app.context import AppContext, install
    from marlim3_ui.ui.charts import MultiAxisPlot
    from marlim3_ui.ui.services import Services

    ctx = install(AppContext())
    ctx.set_services(Services(prefs.settings, tmp_path / "storage", tmp_path / "settings.json", tasks=ctx.tasks))
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        plot = MultiAxisPlot(export_name="units-log-test", log_y=True)
        qtbot.addWidget(plot)
        plot.reset("Comprimento", "m")
        plot.log_y = True
        plot.add_curve([0, 1, 2], [10, 100, 1000], "kgf/cm2", "Pressão", "#ff0000")
        ys = [float(r[1]) for r in plot.table()[1:]]
        assert ys == [pytest.approx(v * 14.2233433, rel=1e-6) for v in (10, 100, 1000)]
        readout = plot.crosshair.readout(1.0)
        assert "ft" in readout and "psi" in readout

        chart = MultiAxisPlot(export_name="units-axes-test")
        qtbot.addWidget(chart)
        chart.reset("Tempo", "s")
        chart.add_curve([0, 1], [50, 60], "C", "Temperatura", "#ff0000")
        chart.add_curve([0, 1], [5, 5], "C", "Subresfriamento", "#00ff00")
        chart.add_curve([0, 1], [100, 100], "Sm3/d", "Vazão de líquido", "#0000ff")
        chart.add_curve([0, 1], [1000, 1000], "Sm3/d", "Vazão de gás", "#000000")
        assert len(chart.viewboxes()) == 4
        sub = chart._axes[0]
        assert sub.difference and sub._ab == (pytest.approx(1.8), 0.0)
        assert [a.shown_unit() for a in chart._axes[1:]] == ["STB/d", "Mscf/d"]
    finally:
        us.set_current(us.UnitSystem())
        install(AppContext())
