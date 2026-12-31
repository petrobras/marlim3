"""The licence texts of a portable build (``devtools/licenses.py``), and what *Sobre* says about them.

Run: ``uv run pytest tests/test_ui_licenses.py``
"""

from __future__ import annotations

import re
import tomllib

import pytest

from marlim3_ui import resources
from marlim3_ui.core.i18n import tr
from marlim3_ui.devtools import licenses


def test_a_build_has_the_licence_of_everything_in_it(tmp_path):
    folder = tmp_path / licenses.FOLDER
    (folder / "old").mkdir(parents=True)
    lines = licenses.collect(folder)
    assert not (folder / "old").exists()  # an earlier build's
    with open(resources.PACKAGE_DIR / "pyproject.toml", "rb") as f:
        direct = [re.split(r"[<>=]", d)[0] for d in tomllib.load(f)["project"]["dependencies"]]
    listed = {line.split()[0]: line for line in lines}
    assert {*direct, "Python", "shiboken6", "attrs", "Lucide"} <= set(listed)
    assert all(line.split(": ", 1)[1].strip() for line in lines)
    assert "LGPL" in listed["pyside6"] and "pytest" not in listed
    for name in set(listed) - licenses.QT - {"Python", "Lucide"}:
        assert any(p.is_file() and p.stat().st_size for p in (folder / name).rglob("*")), name
    for text, words in (("LICENSE.md", "Apache License"), ("qt/LGPL-3.0.txt", "LESSER GENERAL PUBLIC LICENSE"),
                        ("qt/GPL-3.0.txt", "GNU GENERAL PUBLIC LICENSE"), ("lucide/LICENSE", "ISC License"),
                        ("python/LICENSE.txt", "PYTHON SOFTWARE FOUNDATION"), ("THIRD-PARTY.txt", "PySide6")):
        assert words in (folder / text).read_text(encoding="utf-8"), text


def test_a_package_without_a_text_stops_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(licenses, "texts", lambda dist: [])
    with pytest.raises(FileNotFoundError):
        licenses.collect(tmp_path / "licenses")


def test_about_names_them_and_leads_to_the_folder(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from marlim3_ui.ui.splash import about_html

    assert tr("about.licenses") in about_html() and "<a href" not in about_html()
    monkeypatch.setattr(resources, "licenses_dir", lambda: tmp_path)
    assert tmp_path.as_uri() in about_html()
