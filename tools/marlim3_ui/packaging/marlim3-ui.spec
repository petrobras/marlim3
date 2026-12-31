# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the PySide6 Marlim 3 UI (one-folder build).

    cd tools/marlim3_ui && uv run --group build pyinstaller packaging/marlim3-ui.spec --noconfirm

What it takes from the engine repository is ``ENGINE_FILES`` and ``ENGINE_DIRS`` in ``resources.py``.

The engine is not bundled by default. Put it in ``dist/Marlim3-UI/engine/``
(or set ``MARLIM3_ENGINE=<path to the engine executable>`` when building and
the spec copies it there): at first start, with no engine configured, the app
uses it as the default engine, named from its version.
"""

import os
import shutil
import sys
from pathlib import Path

pkg = Path(SPECPATH).resolve().parent
tools = pkg.parent
sys.path.insert(0, str(tools))
from marlim3_ui.resources import BUILD_ICONS, ENGINE_DIRS, ENGINE_FILES, REPO_ROOT, ui_demos_dir, ui_version  # noqa: E402

datas = [
    (str(pkg / "resources"), "marlim3_ui/resources"),
    (str(pkg / "pyproject.toml"), "marlim3_ui"),  # the interface's version (resources.ui_version)
    *((str(REPO_ROOT / src), dest) for src, dest in ENGINE_FILES),
]
missing = [src for src, _ in datas if not Path(src).exists()]
if missing:
    raise FileNotFoundError("Missing build inputs: " + ", ".join(missing))

from PyInstaller.utils.hooks import collect_data_files  # noqa: E402

# jsonschema imports rfc3987_syntax when it is installed, and that package reads
# its grammar file at import time: without it the bundled app stops at start-up.
datas += collect_data_files("rfc3987_syntax")

a = Analysis(
    [str(pkg / "packaging" / "launch.py")],
    pathex=[str(tools)],
    datas=datas,
    # Imported only by the converter, which PyInstaller does not analyse.
    hiddenimports=["decimal", "glob", "functools", "PySide6.QtSvg", "PySide6.QtNetwork"],
    excludes=[
        "tkinter", "_tkinter", "IPython", "pytest", "marlim3_ui.tests", "scipy", "matplotlib", "pandas",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia",
        "PySide6.QtPdf",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

# One version source (the interface's pyproject.toml): the Windows version resource and the installer read it too.
version = ui_version()
numbers = tuple((list(int(p) for p in version.split("+")[0].split(".") if p.isdigit()) + [0, 0, 0, 0])[:4])
version_file = Path(workpath) / "version_info.txt"
version_file.parent.mkdir(parents=True, exist_ok=True)
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("CompanyName", "Marlim 3"),
      StringStruct("FileDescription", "Marlim 3 UI"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("InternalName", "Marlim3-UI"),
      StringStruct("OriginalFilename", "Marlim3-UI.exe"),
      StringStruct("ProductName", "Marlim 3"),
      StringStruct("ProductVersion", "{version}")])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])])
  ]
)
""", encoding="utf-8")
icon = BUILD_ICONS / ("app-icon.ico" if sys.platform.startswith("win") else "app-icon.icns")

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Marlim3-UI",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(icon) if icon.is_file() and sys.platform != "linux" else None,
    version=str(version_file) if sys.platform.startswith("win") else None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Marlim3-UI")

# Demo models beside the executable (Arquivo › Demos): each demo folder's files, without results.
demos_dest = Path(DISTPATH) / "Marlim3-UI" / "demos"
if demos_dest.exists():
    shutil.rmtree(demos_dest)
demos_dest.mkdir(parents=True)
for demos_src in (d for d in (REPO_ROOT / ENGINE_DIRS[0], ui_demos_dir()) if d.is_dir()):
    for item in demos_src.iterdir():
        if item.is_file():
            shutil.copy2(item, demos_dest / item.name)
        elif item.is_dir():
            (demos_dest / item.name).mkdir()
            for f in item.iterdir():
                if f.is_file():  # sub-folders hold reference results
                    shutil.copy2(f, demos_dest / item.name / f.name)

# The licences of the interface and of what the build contains (Ajuda › Sobre names the folder).
from marlim3_ui.devtools import licenses  # noqa: E402

for line in licenses.collect(Path(DISTPATH) / "Marlim3-UI" / licenses.FOLDER):
    print("licence:", line)

engine = os.environ.get("MARLIM3_ENGINE")
if engine:
    src = Path(engine)
    if not src.is_file():
        raise FileNotFoundError(f"MARLIM3_ENGINE does not point to a file: {src}")
    dest = Path(DISTPATH) / "Marlim3-UI" / "engine"  # beside the executable, not inside _internal
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest / src.name)
