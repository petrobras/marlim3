"""Language and theme changes as events (``ui/live.py``).

Run: ``uv run pytest tests/test_ui_live.py``
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QWidget  # noqa: E402

import marlim3_ui  # noqa: E402
from marlim3_ui.ui.live import Retranslatable, Themed, UnitAware, broadcast_language, broadcast_theme  # noqa: E402

PACKAGE = Path(marlim3_ui.__file__).resolve().parent
OWNED = {"self.highlighter", "self.commands"}  # non-widget objects a widget updates itself


class Probe(Retranslatable, Themed, QWidget):
    def __init__(self, name, log, parent=None):
        super().__init__(parent)
        self.name, self.log = name, log

    def retranslate(self):
        self.log.append(("lang", self.name))

    def apply_theme(self):
        self.log.append(("theme", self.name))


class ProbeDialog(Retranslatable, QDialog):
    def __init__(self, log, parent=None):
        super().__init__(parent)
        self.log = log

    def retranslate(self):
        self.log.append(("lang", "dialog"))


def test_every_widget_hears_once_parents_first(qtbot):
    log = []
    top = Probe("top", log)
    qtbot.addWidget(top)
    child = Probe("child", log, top)
    Probe("grandchild", log, child)
    ProbeDialog(log, top)  # its own window, but heard through its parent: once
    broadcast_language()
    assert [n for k, n in log if k == "lang"] == ["top", "child", "grandchild", "dialog"]
    log.clear()
    broadcast_theme()
    assert [n for k, n in log if k == "theme"] == ["top", "child", "grandchild"]


@pytest.mark.parametrize("change", ["language", "theme", "units"])
def test_a_window_that_goes_while_another_is_told_does_not_stop_the_change(qtbot, change):
    """Python deletes a window without a parent when it collects it, which can be at that moment: now and then a
    change failed with "Internal C++ object already deleted"."""
    import shiboken6

    from marlim3_ui.ui import live

    told = []

    class Window(Retranslatable, Themed, UnitAware, QWidget):
        def retranslate(self):
            told.append(self)
            shiboken6.delete(windows[1 - windows.index(self)])  # Qt gives the windows in any order

        apply_theme = apply_units = retranslate

    windows = [Window(), Window()]
    getattr(live, f"broadcast_{change}")()
    assert len(told) == 1
    qtbot.addWidget(told[0])


def _widget_classes():
    for info in pkgutil.walk_packages([str(PACKAGE)], "marlim3_ui."):
        if ".devtools" in info.name or info.name.endswith("__main__"):
            continue
        module = importlib.import_module(info.name)
        for obj in vars(module).values():
            if isinstance(obj, type) and issubclass(obj, QWidget) and obj.__module__ == module.__name__:
                yield obj


def test_widgets_with_retranslate_or_apply_theme_listen_for_the_event():
    missing = []
    for cls in _widget_classes():
        if "retranslate" in vars(cls) and not issubclass(cls, Retranslatable):
            missing.append(f"{cls.__module__}.{cls.__name__}: Retranslatable")
        if "apply_theme" in vars(cls) and not issubclass(cls, Themed):
            missing.append(f"{cls.__module__}.{cls.__name__}: Themed")
        if "apply_units" in vars(cls) and not issubclass(cls, UnitAware):
            missing.append(f"{cls.__module__}.{cls.__name__}: UnitAware")
    assert not missing, "\n".join(missing)


def test_no_hand_written_chains():
    """``retranslate`` / ``apply_theme`` never call another widget's: each widget gets its own event."""
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if ".venv" in path.relative_to(PACKAGE).parts:  # a uv environment made in the folder: not ours
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef) or fn.name not in ("retranslate", "apply_theme", "apply_units"):
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("retranslate", "apply_theme", "apply_units")):
                    target = ast.unparse(node.func.value)
                    if target not in ("self", "super()") and target not in OWNED:
                        found.append(f"{path.relative_to(PACKAGE)}:{node.lineno}: {target}.{node.func.attr}()")
    assert not found, "\n".join(found)


def test_set_language_switches_qt_strings_and_tells_each_widget_once(qtbot):
    from PySide6.QtWidgets import QDialogButtonBox

    from marlim3_ui.core import i18n
    from marlim3_ui.ui import live

    log = []
    top = Probe("top", log)
    qtbot.addWidget(top)
    try:
        live.set_language("en")
        assert i18n.language() == "en"
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        assert {b.text() for b in box.buttons()} == {"Save", "Cancel"}
        live.set_language("pt-BR")
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        assert {b.text() for b in box.buttons()} == {"Salvar", "Cancelar"}  # Qt's own translation
        assert log.count(("lang", "top")) <= 3  # once per switch (and once when the translator is installed)
    finally:
        live.set_language(i18n.DEFAULT)
