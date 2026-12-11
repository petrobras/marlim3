"""The reference screenshot script keeps working (pytest-qt, offscreen).

Run: ``QT_QPA_PLATFORM=offscreen uv run pytest tests/test_ui_screenshots.py``
"""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QStandardPaths  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

from marlim3_ui.core import i18n  # noqa: E402
from marlim3_ui.devtools import screenshots  # noqa: E402
from marlim3_ui.ui import main_window  # noqa: E402


@pytest.fixture
def app(qapp, tmp_path):
    QStandardPaths.setTestModeEnabled(True)
    qapp.setOrganizationName("Marlim3Test")
    qapp.setApplicationName(f"shots-{tmp_path.name}")
    yield qapp
    main_window.context().workspace.clear()


def test_screens_are_saved_with_a_manifest(app, tmp_path):
    out = tmp_path / "shots"
    language = i18n.language()
    manifest = screenshots.capture(out, themes=["light"], size=(1280, 800),
                                   only={"start", "tramo", "error-dialog"}, settle=0.2)
    assert sorted(p.name for p in out.glob("*.png")) == ["light-error-dialog.png", "light-start.png",
                                                         "light-tramo.png"]
    start = QImage(str(out / "light-start.png"))
    assert (start.width(), start.height()) == (1280, 800)
    saved = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert saved == manifest
    assert saved["size"] == [1280, 800] and saved["model"] == screenshots.DEFAULT_MODEL.name
    assert [s["screen"] for s in saved["screens"]] == ["start", "tramo", "error-dialog"]
    assert all(v > 0 for v in saved["minimumSizeHint"])
    assert i18n.language() == language and not main_window.windows()  # nothing left behind


def test_screen_names_are_unique():
    names = [name for name, _action in screenshots._screens(None, screenshots.DEFAULT_MODEL)]
    assert len(names) == len(set(names)) >= 12
