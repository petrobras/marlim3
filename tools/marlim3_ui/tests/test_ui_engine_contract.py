"""The boundary with the engine repository: what the interface reads from it is listed in ``resources.py``.

Run: ``uv run pytest tests/test_ui_engine_contract.py`` (from tools/marlim3_ui).

An upstream rename of a listed file fails here first, and no other module of the interface may reach outside
``tools/marlim3_ui`` on its own.
"""

import ast
import re
from pathlib import Path

from marlim3_ui import resources
from marlim3_ui.resources import (ENGINE_BINARY_DIR, ENGINE_BUILD_ICONS, ENGINE_DIRS, ENGINE_FILES, PACKAGE_DIR,
                                  REPO_ROOT, SCHEMAS_DIR)

ENGINE_PATHS = ("docs/schemas", "tools/marlim3", "_version.py", "marlim3_desktop")
CLIMB = re.compile(r"__file__\)\.resolve\(\)\.parents\[(\d+)\]")


def _package_modules() -> list[Path]:
    return [p for p in PACKAGE_DIR.rglob("*.py")
            if not {"tests", ".venv"} & set(p.relative_to(PACKAGE_DIR).parts)  # .venv: a uv environment
            and p != Path(resources.__file__)]


def _strings_but_docstrings(tree: ast.AST) -> list[str]:
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_every_file_the_interface_reads_from_the_engine_tree_exists():
    missing = [src for src, _dest in ENGINE_FILES if not (REPO_ROOT / src).is_file()]
    missing += [d for d in (*ENGINE_DIRS, SCHEMAS_DIR, ENGINE_BINARY_DIR, ENGINE_BUILD_ICONS)
                if not (REPO_ROOT / d).is_dir()]
    assert not missing, f"renamed or removed in the engine repository: {missing} (update resources.ENGINE_FILES)"
    assert {f"{SCHEMAS_DIR}/{n}" for n in ("branch.pt.json", "branch.en.json", "leituraAP.pt.json")} <= {
        src for src, _dest in ENGINE_FILES}
    assert (REPO_ROOT / ENGINE_BUILD_ICONS / "app-icon.ico").is_file()


def test_only_resources_names_paths_outside_the_interface():
    offenders = []
    for path in _package_modules():
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(PACKAGE_DIR)
        for m in CLIMB.finditer(text):  # Path(__file__).resolve().parents[n] may climb up to the package
            if int(m[1]) >= len(rel.parts):
                offenders.append(f"{rel}: parents[{m[1]}]")
        if ".parent.parent" in text and "__file__" in text:
            offenders.append(f"{rel}: .parent.parent")
        for s in _strings_but_docstrings(ast.parse(text)):
            offenders += [f"{rel}: {s!r}" for e in ENGINE_PATHS if e in s.replace("\\", "/")]
    assert not offenders, offenders


def test_the_build_spec_takes_the_engine_files_from_the_manifest():
    spec = (PACKAGE_DIR / "packaging" / "marlim3-ui.spec").read_text(encoding="utf-8")
    assert "ENGINE_FILES" in spec and "ENGINE_DIRS" in spec and "ENGINE_BUILD_ICONS" in spec
    assert not any(e in spec for e in ("docs/schemas", '"docs"', '"_version.py"', '"translations.json"'))


def test_the_interface_has_its_own_version_and_the_engine_repository_its_own():
    assert re.fullmatch(r"\d+\.\d+\.\d+", resources.ui_version())
    assert resources.marlim3_version() != "0+unknown"
