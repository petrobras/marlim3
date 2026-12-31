"""Generating into a folder that has files already, repeated names, and studies of very many cases."""

from __future__ import annotations

import json

import pytest

from marlim3_ui.core import study as st
from marlim3_ui.core.i18n import language, set_language
from marlim3_ui.core.presentation import file_size

BASE = {"n": 1}


def study(values, template="%b_%n", directory="estudo"):
    return st.StudyConfig(directory=directory, nameTemplate=template, columns=[st.StudyColumn("/n", values)])


@pytest.fixture
def base(tmp_path):
    path = tmp_path / "base.mr3"
    path.write_text(json.dumps(BASE))
    return path


def generate(config, base, **options):
    return st.generate(config, BASE, base.read_text(), base, **options)


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_a_taken_folder_is_told_before_anything_is_written(base, tmp_path):
    """M9: the configuration and the manifest of the earlier study were replaced, then the generation stopped."""
    assert generate(study([1, 2, 3]), base).state == "completed"
    before = snapshot(tmp_path)
    with pytest.raises(st.StudyExists) as e:
        generate(study([7, 8]), base)
    assert e.value.replaceable and e.value.count == 0 + len({"base_1.mr3", "base_2.mr3"})
    assert snapshot(tmp_path) == before
    assert st.free_directory(base, "estudo") == "estudo_2" and st.free_directory(base, "") == "estudo_base_2"


def test_replacing_a_study_takes_its_cases_away_and_no_other_file(base, tmp_path):
    generate(study([1, 2, 3]), base)
    folder = tmp_path / "estudo"
    (folder / "notas.txt").write_text("mine")
    trash = []

    def discard(path):
        trash.append(path.name)
        path.unlink()
        return True

    res = generate(study([7, 8]), base, replace=True, discard=discard)
    assert res.state == "completed" and trash == ["base_1.mr3", "base_2.mr3", "base_3.mr3"]
    assert sorted(p.name for p in folder.iterdir()) == ["base_1.mr3", "base_2.mr3", "notas.txt", st.MANIFEST]
    assert json.loads((folder / "base_1.mr3").read_text())["n"] == 7
    assert json.loads((folder / st.MANIFEST).read_text())["files"] == ["base_1.mr3", "base_2.mr3"]


def test_a_file_that_no_study_wrote_is_never_replaced(base, tmp_path):
    (tmp_path / "estudo").mkdir()
    (tmp_path / "estudo" / "BASE_1.mr3").write_text("mine")  # the same file for Windows
    for replace in (False, True):
        with pytest.raises(st.StudyExists) as e:
            generate(study([1, 2]), base, replace=replace)
        assert not e.value.replaceable
    assert snapshot(tmp_path / "estudo") == {"BASE_1.mr3": b"mine"} and not (tmp_path / "estudo.json").exists()


def test_a_manifest_that_names_files_elsewhere_removes_nothing_there(base, tmp_path):
    generate(study([1]), base)
    (tmp_path / "fora.mr3").write_text("mine")
    manifest = tmp_path / "estudo" / st.MANIFEST
    manifest.write_text(json.dumps({"files": ["base_1.mr3", "../fora.mr3", str(tmp_path / "fora.mr3"), 3]}))
    assert generate(study([2]), base, replace=True).state == "completed"
    assert (tmp_path / "fora.mr3").read_text() == "mine"


def test_a_repeated_name_past_the_first_page_writes_nothing(base, tmp_path):
    """A study stopped at case 151, and the 150 files it left made the next attempt fail too."""
    values = [*range(150), 0]
    with pytest.raises(st.StudyError, match="casos 1 e 151"):
        generate(study(values, "%b-%v1"), base)
    assert [p.name for p in tmp_path.iterdir()] == ["base.mr3"]


def test_the_messages_of_a_study_follow_the_language(base):
    before = language()
    try:
        set_language("en")
        with pytest.raises(st.StudyError, match="Column 1: no values"):
            st.plan(study([]), BASE, "b.mr3")
        with pytest.raises(st.StudyError, match="Start: invalid number"):
            st.solve_sequence("x", "2", "3")
    finally:
        set_language(before)


def test_a_file_size_is_short():
    assert [file_size(n) for n in (0, 9_400, 1_400_000, 29_000_000_000)] == ["0 KB", "9 KB", "1.4 MB", "29 GB"]
