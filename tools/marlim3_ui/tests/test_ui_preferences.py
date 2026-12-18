"""Typed preferences (``app/preferences.py``): conversion, choices, families, migrations, user data files.

Run: ``uv run pytest tests/test_ui_preferences.py``
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings  # noqa: E402

from marlim3_ui.app import preferences as pref  # noqa: E402
from marlim3_ui.app.preferences import Preferences  # noqa: E402

PACKAGE = Path(pref.__file__).resolve().parents[1]


@pytest.fixture
def prefs(tmp_path):
    return Preferences(QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat))


def test_defaults_when_nothing_is_stored(prefs):
    assert prefs.get(pref.THEME) == "system" and prefs.get(pref.RESTORE_SESSION) is True
    assert prefs.get(pref.RECENT_FILES) == [] and prefs.get(pref.WINDOW_GEOMETRY) is None
    assert prefs.get(pref.TABLE_FIT.of("results")) is None  # the table decides


def test_values_come_back_typed_from_an_ini_file(prefs, tmp_path):
    prefs.set(pref.RESTORE_SESSION, False)
    prefs.set(pref.FONT_SIZE, 12.5)
    prefs.set(pref.RECENT_FILES, ["/a.mr3"])
    prefs.sync()
    again = Preferences(QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat))
    assert again.get(pref.RESTORE_SESSION) is False  # "false" in the file
    assert again.get(pref.FONT_SIZE) == 12.5
    assert again.get(pref.RECENT_FILES) == ["/a.mr3"]  # a one-item list is a plain string in an ini file


def test_choices_are_enforced_on_write_and_on_read(prefs):
    with pytest.raises(ValueError):
        prefs.set(pref.THEME, "purple")
    prefs.settings.setValue(pref.THEME.name, "purple")  # edited by hand
    assert prefs.get(pref.THEME) == "system"
    prefs.settings.setValue(pref.FONT_SIZE.name, "big")
    assert prefs.get(pref.FONT_SIZE) == 0.0


def test_families_make_one_key_per_name():
    assert pref.PANE_SIZES.of("tramo").name == "layout/tramo/sizes"
    assert pref.AXIS_UNIT.of("trends", "y", "bar").name == "plots/trends/y/bar"
    with pytest.raises(ValueError):
        pref.PANE_SIZES.of("")
    with pytest.raises(ValueError):
        pref.AXIS_UNIT.of("trends")


def test_migration_moves_the_batch_and_the_draft_to_files(prefs, tmp_path):
    prefs.settings.setValue("batch/files", ["/m/a.mr3", "/m/b.mr3"])
    prefs.settings.setValue("settings/draft", json.dumps({"parallelism": 3}))
    data = tmp_path / "data"
    assert pref.migrate(prefs, data) == 0
    assert json.loads((data / pref.BATCH_FILE).read_text(encoding="utf-8")) == ["/m/a.mr3", "/m/b.mr3"]
    assert json.loads((data / pref.DRAFT_FILE).read_text(encoding="utf-8")) == {"parallelism": 3}
    assert not prefs.settings.contains("batch/files") and not prefs.settings.contains("settings/draft")
    assert prefs.get(pref.VERSION) == pref.CURRENT_VERSION
    assert pref.migrate(prefs, data) == pref.CURRENT_VERSION  # runs once


def test_services_keep_the_batch_and_draft_in_the_data_folder(tmp_path):
    from marlim3_ui.ui.services import Services

    model = tmp_path / "a.mr3"
    model.write_text("{}", encoding="utf-8")
    svc = Services(QSettings(str(tmp_path / "p.ini"), QSettings.IniFormat), tmp_path / "data", tmp_path / "s.json")
    assert svc.add_to_batch([model]) == 1
    assert json.loads((tmp_path / "data" / pref.BATCH_FILE).read_text(encoding="utf-8")) == [str(model.resolve())]
    draft = svc.draft()
    svc.save_draft(draft)
    assert svc.has_draft and (tmp_path / "data" / pref.DRAFT_FILE).is_file()
    svc.discard_draft()
    assert not svc.has_draft
    svc.jobs.stop_all()


def test_unreadable_user_data_is_ignored(tmp_path):
    (tmp_path / "batch.json").write_text("{not json", encoding="utf-8")
    assert pref.read_json(tmp_path / "batch.json", []) == []


def test_every_key_is_declared_once():
    names = [k.name for k in pref.KEYS] + [f.template for f in pref.FAMILIES]
    assert len(names) == len(set(names))


def test_no_module_outside_preferences_spells_a_key():
    """Preference keys appear only in ``app/preferences.py``: everything else uses the typed constants."""
    sections = "|".join(sorted({n.split("/")[0] for n in [k.name for k in pref.KEYS] +
                                [f.template for f in pref.FAMILIES]} | {"batch", "settings"}))
    spelled = re.compile(rf"[\"'f]({sections})/[\w{{}}.]+")
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name == "preferences.py" or {"devtools", "tests", ".venv"} & set(path.relative_to(PACKAGE).parts):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if spelled.search(line) and ("value(" in line or "setValue(" in line or "remove(" in line):
                found.append(f"{path.relative_to(PACKAGE)}:{n}: {line.strip()}")
    assert not found, "\n".join(found)
