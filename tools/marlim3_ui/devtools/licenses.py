"""The licence texts that go with a portable build: this project's, and those of what the build contains.

``collect(folder)`` writes them there (``packaging/marlim3-ui.spec`` calls it) with ``THIRD-PARTY.txt``, the list
of the packages, their versions and licences. The packages are the dependencies of ``pyproject.toml`` and theirs;
each text comes from the installed package, so it is the one of the version shipped. A package with no text of its
own, unless it is one of Qt's (``QT``), stops the build.
"""

from __future__ import annotations

import importlib.metadata as md
import re
import shutil
import sys
import sysconfig
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

from ..resources import ICONS, PACKAGE_DIR, project_license

FOLDER = "licenses"  # beside the executable
TEXTS = PACKAGE_DIR / "packaging" / FOLDER  # of the packages that bring none
QT = frozenset({"pyside6", "pyside6-essentials", "pyside6-addons", "shiboken6"})
LEFT_OUT = frozenset({"pyside6-pdf", "pyside6-webengine"})  # installed with PySide6, excluded by the spec
QT_TEXTS = ("LGPL-3.0.txt", "GPL-3.0.txt")  # the LGPL adds permissions to the GPL: both are needed
LICENSE_NAME = re.compile(r"licen[cs]e|copying|notice|authors", re.IGNORECASE)
HEAD = """Marlim 3 (interface): third-party software

This folder has the licence of Marlim 3 (LICENSE.md) and those of the software that this build contains.

Qt and PySide6 are used under the GNU Lesser General Public License, version 3 (qt/LGPL-3.0.txt, which adds
permissions to qt/GPL-3.0.txt). They are the unmodified libraries of the PyPI packages, kept as separate files in
the _internal folder, where they can be replaced by compatible versions. Their source code:
https://download.qt.io/official_releases/ . Software that Qt itself contains:
https://doc.qt.io/qt-6/licenses-used-in-qt.html

"""


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def shipped() -> list[md.Distribution]:
    """The installed packages that the interface needs to run, by name."""
    with open(PACKAGE_DIR / "pyproject.toml", "rb") as f:
        waiting = [Requirement(r) for r in tomllib.load(f)["project"]["dependencies"]]
    found: dict[str, md.Distribution] = {}
    while waiting:
        need = waiting.pop()
        name = canonical(need.name)
        if name in found or name in LEFT_OUT or need.marker is not None and not need.marker.evaluate({"extra": ""}):
            continue
        found[name] = md.distribution(need.name)
        waiting += [Requirement(r) for r in found[name].requires or ()]
    return [found[name] for name in sorted(found)]


def texts(dist: md.Distribution) -> list[tuple[Path, str]]:
    """(file, its name in the folder) of the licence texts that ``dist`` installs."""
    out = []
    for file in dist.files or ():
        parts = file.parts
        if parts[0].endswith(".dist-info") and LICENSE_NAME.search(file.name):
            inner = parts[2:] if parts[1] == "licenses" else parts[1:]
            out.append((Path(str(dist.locate_file(file))), "/".join(inner)))
    return out


def license_of(dist: md.Distribution) -> str:
    """The licence as the package names it, in one line."""
    meta = dist.metadata
    named = meta.get("License-Expression") or meta.get("License") or ""
    line = named.strip().splitlines()[0] if named.strip() else ""
    classifiers = [c.rsplit("::", 1)[-1].strip() for c in meta.get_all("Classifier") or () if c.startswith("License ::")]
    return line if line and len(line) < 100 else ", ".join(classifiers) or "see its text"


def python_license() -> Path | None:
    places = (Path(sys.base_prefix) / "LICENSE.txt", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt")
    return next((p for p in places if p.is_file()), None)


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def collect(folder: Path) -> list[str]:
    """Write the texts and the list in ``folder``, emptied first; what the list names."""
    if folder.exists():
        shutil.rmtree(folder)
    _copy(project_license(), folder / "LICENSE.md")
    _copy(ICONS / "lucide" / "LICENSE", folder / "lucide" / "LICENSE")
    for name in QT_TEXTS:
        _copy(TEXTS / name, folder / "qt" / name)
    lines = [f"Python {sys.version.split()[0]}: PSF-2.0"]
    python = python_license()
    if python is None:
        raise FileNotFoundError("The licence of Python was not found beside it")
    _copy(python, folder / "python" / "LICENSE.txt")
    for dist in shipped():
        name = canonical(dist.metadata["Name"])
        found = texts(dist)
        for source, inner in found:
            _copy(source, folder / name / inner)
        if not found and name not in QT:
            raise FileNotFoundError(f"{name} {dist.version} brings no licence text: add it to {TEXTS}")
        lines.append(f"{name} {dist.version}: {license_of(dist)}")
    lines.append("Lucide icons: ISC")
    (folder / "THIRD-PARTY.txt").write_text(HEAD + "\n".join(lines) + "\n", encoding="utf-8")
    return lines
