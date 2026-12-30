"""One rule for numbers at every entry (``core/numbers.py``): typed, pasted, and in the number boxes, whatever
the system's language.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_numbers.py``
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from marlim3_ui.core import ap_input as ap  # noqa: E402
from marlim3_ui.core import numbers  # noqa: E402
from marlim3_ui.core.i18n import tr  # noqa: E402
from marlim3_ui.core.presentation import CellError, parse_number  # noqa: E402


@pytest.mark.parametrize("cells, read", [
    (["1,5", "1.5"], ["1.5", "1.5"]),
    (["1.234,5"], ["1234.5"]),
    (["1,234.5"], ["1234.5"]),
    (["2\u00a0500", "2\u202f500,5"], ["2500", "2500.5"]),
    (["1e3", "1,5e3 bar"], ["1e3", "1.5e3 bar"]),
    (["1.234", "10,5"], ["1234", "10.5"]),  # the other cell says what the dot is
    (["1,234", "10.5"], ["1234", "10.5"]),
    (["1.234"], ["1.234"]),
    (["1,234"], ["1.234"]),
    (["0,125", "-3"], ["0.125", "-3"]),
    (["10:50:10", "10, 20", "texto"], ["10:50:10", "10, 20", "texto"]),  # no single number: as it is
])
def test_a_pasted_cell_is_one_value(cells, read):
    assert numbers.pasted(cells) == read


@pytest.mark.parametrize("cells", [["2 500"], ["1.234", "10,5", "1.5"], ["1.234", "1,234"]])
def test_a_pasted_cell_with_two_readings_is_refused(cells):
    with pytest.raises(numbers.AmbiguousNumber):
        numbers.pasted(cells)


@pytest.mark.parametrize("text", ["1,5", "1.234,5", "1,234.5", "10; 2,5", "1,5:10:1", "1,5 psi"])
def test_a_typed_decimal_comma_is_refused_in_a_series(text):
    with pytest.raises(ap.DecimalComma):
        ap.typed_series(text, "kgf/cm2")


@pytest.mark.parametrize("text, values", [
    ("1.5", [1.5]), ("1e3", [1000]), ("1e3 2e3", [1000, 2000]), ("10,20,30", [10, 20, 30]), ("1, 5", [1, 5]),
    ("1.5,2.5", [1.5, 2.5]), ("10 20", [10, 20]), ("10;20", [10, 20])])
def test_a_typed_series(text, values):
    assert ap.typed_series(text, "kgf/cm2") == values


def test_a_decimal_comma_is_explained():
    with pytest.raises(CellError) as e:
        parse_number("1,5")
    assert str(e.value) == tr("edit.commaNumber", text="1,5")
    assert numbers.refusal("abc") == tr("edit.notNumber", text="abc")


# ---------------------------------------------------------------- the fields

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QItemSelectionModel, QLocale  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from marlim3_ui.tests.test_ui_library import window  # noqa: E402,F401  (fixture)


@pytest.fixture(params=["C", "pt_BR"])
def language(request):
    before = QLocale()
    QLocale.setDefault(QLocale(request.param))
    yield request.param
    QLocale.setDefault(before)


@pytest.mark.parametrize("text, value", [("1.5", 1.5), ("1,5", 1.5), ("12.25", 12.25), ("-3", -3)])
def test_a_number_box_reads_both_decimal_marks_in_any_language(qtbot, language, text, value):
    from marlim3_ui.ui.components import DecimalBox

    box = DecimalBox(minimum=-1e6, maximum=1e6, decimals=3, prefix="Xref ")
    qtbot.addWidget(box)
    box.lineEdit().setSelection(5, 99)
    QTest.keyClicks(box.lineEdit(), text)
    box.interpretText()
    assert box.value() == value and "," not in box.text()


def test_every_number_box_of_the_interface_is_a_decimal_box():
    from pathlib import Path

    from marlim3_ui import ui

    used = [p.name for p in Path(ui.__file__).parent.rglob("*.py") if "QDoubleSpinBox" in p.read_text(encoding="utf-8")]
    assert used == ["number_field.py"]


@pytest.fixture
def temperature(window):  # noqa: F811
    window.show_page("library")
    return window.library.profiles["temperature"].editor


def _paste(table, text):
    QApplication.clipboard().setText(text)
    table.paste()


def test_a_profile_pasted_with_decimal_commas_keeps_every_row(temperature):
    table = temperature.table
    _paste(table, "Y (m)\tT (°C)\r\n0\t25,5\r\n-1.500,5\t4,0\r\n")
    assert table.points() == ([0, -1500.5], [25.5, 4]) and table.unread() == []


def test_a_paste_with_an_unreadable_row_changes_nothing_and_says_which(temperature):
    from marlim3_ui.app.services import services

    told = []
    services().problem.connect(lambda _about, text: told.append(text))
    table = temperature.table
    table.set_points([0], [20])
    _paste(table, "0\t25\n-500\t#N/A\n-1000\t4")
    assert table.points() == ([0], [20]) and told == [tr("lib.err.paste", rows="2")]
    _paste(table, "2 500\t4")
    assert table.points() == ([0], [20]) and told[1] == tr("edit.ambiguousPaste", text="2 500")


def test_a_profile_with_an_unread_cell_is_marked_and_not_saved(temperature, monkeypatch):
    from marlim3_ui.core import unit_system as us

    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: said.append(a[2]))
    table = temperature.table
    table.set_points([0, -100, -200], [25, 10, 4])
    table.item(1, 1).setText("10,5")
    assert table.item(1, 1).toolTip() == tr("edit.commaNumber", text="10,5") and table.unread() == [2]
    assert not table.item(0, 1).toolTip()
    temperature.name.setText("Mar")
    assert temperature.save() is None and said == [tr("lib.err.unread", rows="2")]
    us.set_current(us.UnitSystem(us.FIELD))
    try:
        table.apply_units()  # the points convert; what isn't one stays as typed
        assert table.item(1, 1).text() == "10,5" and table.item(0, 1).text() == "77"
    finally:
        us.set_current(us.UnitSystem())
        table.apply_units()
    table.item(1, 1).setText("10.5")
    assert not table.item(1, 1).toolTip() and temperature.save() is not None


def test_one_column_is_pasted_beside_the_other(temperature):
    from marlim3_ui.app.services import services

    told = []
    services().problem.connect(lambda _about, text: told.append(text))
    table = temperature.table
    _paste(table, "Y (m)\r\n0\r\n-500\r\n-1000\r\n")  # with nothing selected: the column still empty
    assert table.points() == ([], []) and table.unread() == [1, 2, 3]  # kept, and told at the save if left so
    _paste(table, "25,5\r\n10\r\n4\r\n")
    assert table.points() == ([0, -500, -1000], [25.5, 10, 4]) and not told
    table.setCurrentCell(1, 1)
    _paste(table, "8\n3\n2")  # from the cell selected on: the last row has no Y yet
    assert table.points() == ([0, -500, -1000], [25.5, 8, 3]) and table.unread() == [4]
    _paste(table, "1\n\n#N/A")
    assert told == [tr("lib.err.pasteOne", rows="2, 3")]


def test_one_value_fills_the_cells_selected_in_the_library(temperature):
    table = temperature.table
    table.set_points([0, -100, -200, -300], [1, 2, 3, 4])
    for row in (1, 2, 3):
        table.item(row, 1).setSelected(True)
    table.setCurrentCell(3, 1, QItemSelectionModel.SelectionFlag.NoUpdate)
    _paste(table, "4,5")
    assert table.points() == ([0, -100, -200, -300], [1, 4.5, 4.5, 4.5])
