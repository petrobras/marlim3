"""Every text of the window follows the language: a text left in Portuguese after a switch to English is found by
looking it up in the catalogue.

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_language_all.py``
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QTabWidget, QWidget,
)

from marlim3_ui.core import ambient, geometry, i18n  # noqa: E402
from marlim3_ui.core.settings import Engine  # noqa: E402
from marlim3_ui.tests.test_ui_results import _write_results, model, prefs, window  # noqa: E402, F401 (fixtures)
from marlim3_ui.ui.charts import MultiAxisPlot  # noqa: E402
from marlim3_ui.ui.components.icon_label import IconLabel  # noqa: E402
from marlim3_ui.ui.widgets import Banner, plain_tip  # noqa: E402


def _texts(w: QWidget) -> list[str]:
    out = [w.toolTip(), w.accessibleName(), w.windowTitle()]
    if isinstance(w, (QLabel, QAbstractButton)):
        out.append(w.text())
    if isinstance(w, QLineEdit):
        out.append(w.placeholderText())
    if isinstance(w, QGroupBox):
        out.append(w.title())
    if isinstance(w, QComboBox):
        out += [w.itemText(i) for i in range(w.count())]
    if isinstance(w, QTabWidget):
        out += [w.tabText(i) for i in range(w.count())]
    if isinstance(w, QListWidget):
        out += [w.item(i).text() for i in range(w.count())]
    return out


def _place(w: QWidget) -> str:
    """The classes of ours around ``w``, the nearest first."""
    names, p = [], w.parentWidget()
    while p is not None and len(names) < 2:
        if type(p).__module__.startswith("marlim3_ui"):
            names.append(type(p).__name__)
        p = p.parentWidget()
    return " < ".join(names) or "nothing"


def _banner_put_away(w: QWidget) -> bool:
    """A closed banner keeps the last message, which nobody sees: each opening says it again."""
    p: QWidget | None = w
    while p is not None and not isinstance(p, Banner):
        p = p.parentWidget()
    return p is not None and p.isHidden()


def left_in_portuguese(window: QWidget) -> set[str]:  # noqa: F811
    pt, en = i18n.catalogue("pt-BR"), i18n.catalogue("en")
    english = {*en.values(), "BCS"}  # BCS: also a column of the engine's files, which isn't translated
    only = {v: k for k, v in pt.items() if v != en[k] and v not in english and "{" not in v}
    return {f"{type(w).__name__} in {_place(w)}: {only[t]} = {t[:60]!r}" for w in (window, *window.findChildren(QWidget))
            if not _banner_put_away(w) for t in _texts(w) if t in only}


def walk(window, qtbot) -> None:  # noqa: F811
    """Every page and every view of the model, as a person would open them (they fill in when shown)."""
    for page in ("simulation", "results", "generator", "library", "tools", "settings", "models"):
        window.show_page(page)
        if page == "generator":
            for name in ("cases", "ap", "vfp"):
                window.generator.show_tab(name)
    tab = window.current_tab()
    for name in tab.view_buttons:
        tab.show_view(name)
        qtbot.wait(50)
    qtbot.wait(300)


def test_every_text_follows_the_language(window, model, qtbot):  # noqa: F811
    window.svc.settings.engines = [Engine("e", "Marlim", "/nowhere/Marlim3", default=True)]
    window.svc.settingsChanged.emit()
    window.open_path(model)
    walk(window, qtbot)
    window.tools.mr2.source.setText("nowhere.mr2")  # the complaint too
    window.tools.tplppl.folders = ["a folder"]
    window.tools.tplppl._render()
    window.set_language("en")
    walk(window, qtbot)
    left = left_in_portuguese(window)
    assert not left, "\n".join(sorted(left))


def test_a_folder_with_results_follows_the_language_too(window, tmp_path, qtbot):  # noqa: F811
    window.show_results([_write_results(tmp_path / "a")])
    ws = window.results.folders

    def views() -> None:
        for i in range(ws.tabs.count()):
            ws.tabs.setCurrentIndex(i)
            qtbot.wait(150)

    views()
    window.set_language("en")
    views()
    left = left_in_portuguese(window)
    assert not left, "\n".join(sorted(left))


def test_messages_of_the_model_have_both_languages():
    duct = {"id": 0, "ativo": True, "idCorte": 0, "angulo": 0, "discretizacao": [{"nCelulas": 1, "comprimento": 100.0}],
            "condicoesIniciais": {"tempExt": [20.0, 4.0], "compInter": [1.0, 0.0]}}
    line = geometry.build_line({"corte": [{"id": 0, "diamInt": 0.1}], "dutosProducao": [duct]}, geometry.PRODUCTION)
    try:
        for code, words in (("pt-BR", "frações inválidas"), ("en", "invalid fractions")):
            i18n.set_language(code)
            assert any(words in issue for issue in ambient.series(line, "tempExt").issues)
    finally:
        i18n.set_language(i18n.DEFAULT)


IMAGE = '<img src="file:///nowhere/x.png"> P'


def test_texts_of_files_are_never_read_as_html(qtbot):
    banner, icon_label = Banner(), IconLabel()
    for w in (banner, icon_label):
        qtbot.addWidget(w)
    assert banner.text.textFormat() == icon_label.label.textFormat() == Qt.TextFormat.PlainText
    assert plain_tip("PERFISP-0.dat") == "PERFISP-0.dat"
    doc = QTextDocument()
    doc.setHtml(plain_tip(IMAGE + "\nT"))
    assert doc.toPlainText() == IMAGE + "\nT"

    chart = MultiAxisPlot()
    qtbot.addWidget(chart)
    main = chart.add_curve([0, 1], [1, 2], "bar", IMAGE, "#123456")
    other = chart.add_curve([0, 1], [1, 2], "C", "T", "#123456")
    chart.rename(other, IMAGE)
    assert [chart.legend.getLabel(c).item.toPlainText() for c in (main, other)] == [IMAGE, IMAGE]
    chart.getPlotItem().setLabel("left", IMAGE)
    assert IMAGE in chart.getAxis("left").label.toPlainText()


def test_a_trend_label_with_markup_is_shown_as_written(window, tmp_path, qtbot):  # noqa: F811
    folder = _write_results(tmp_path / "a")
    for f in folder.glob("TEND*.dat"):
        f.write_text(f.read_text(encoding="utf-8").replace("PDG", IMAGE), encoding="utf-8")
    window.show_results([folder])
    ws = window.results.folders
    ws.show_view("trends")
    qtbot.wait(500)
    view = ws.trends
    for label in (view.status, view.details.meta):
        assert label.textFormat() == Qt.TextFormat.PlainText
    tip = view.details.meta.toolTip()
    assert "Rotulo" in tip and "<img" not in tip
