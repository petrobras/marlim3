"""No mutable state at module level in ``ui/`` and ``app/``: shared state lives on ``context()``.

Lookup tables (constants that are never changed) are fine; caches are listed in ``CACHES``.
No class in ``ui/`` has more than ``MAX_METHODS`` methods.

Run: ``uv run pytest tests/test_ui_app_state.py``
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
LAYERS = ("ui", "app")
CACHES = {  # module-level dicts that only memoise pure results
    "ui/tree_icons.py:_cache",
    "ui/overview/xy_view.py:_RENDERERS",
    "ui/busy.py:_cache",  # the slug-flow cursor, read once
}
MUTATORS = {"append", "extend", "insert", "remove", "pop", "popitem", "clear", "update", "setdefault",
            "add", "discard", "sort", "reverse"}
CONTAINERS = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
CONTAINER_CALLS = {"list", "dict", "set", "defaultdict", "OrderedDict", "deque", "WeakSet",
                   "WeakKeyDictionary", "WeakValueDictionary"}


def _modules():
    for layer in LAYERS:
        for path in sorted((PACKAGE / layer).rglob("*.py")):
            yield path.relative_to(PACKAGE).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def _is_container(value: ast.expr) -> bool:
    return isinstance(value, CONTAINERS) or (
        isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in CONTAINER_CALLS)


def _mutated(tree: ast.Module, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            for t in targets:
                if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == name:
                    return True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS
                and isinstance(node.func.value, ast.Name) and node.func.value.id == name):
            return True
    return False


def test_no_global_statements():
    found = [f"{rel}:{node.lineno}: global {', '.join(node.names)}"
             for rel, tree in _modules() for node in ast.walk(tree) if isinstance(node, ast.Global)]
    assert not found, "module state belongs on context():\n" + "\n".join(found)


def test_module_level_containers_are_constants_or_caches():
    found = []
    for rel, tree in _modules():
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            if not _is_container(node.value):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and f"{rel}:{t.id}" not in CACHES and _mutated(tree, t.id):
                    found.append(f"{rel}:{node.lineno}: {t.id}")
    assert not found, "mutable module state (move it to context(), or list a pure cache):\n" + "\n".join(found)


def test_the_cache_list_is_current():
    names = {f"{rel}:{t.id}" for rel, tree in _modules() for node in tree.body
             if isinstance(node, (ast.Assign, ast.AnnAssign))
             for t in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(t, ast.Name)}
    assert CACHES <= names


def test_the_app_layer_imports_no_widgets():
    """``app/`` uses Qt but no widgets (3.1): nothing from ``QtWidgets`` or ``ui/``."""
    found = []
    for rel, tree in _modules():
        if not rel.startswith("app/"):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [("." * node.level) + (node.module or "")]
            else:
                continue
            for m in modules:
                if "QtWidgets" in m or m.startswith("..ui") or m.startswith("marlim3_ui.ui"):
                    found.append(f"{rel}:{node.lineno}: {m}")
    assert not found, "\n".join(found)


MAX_METHODS = 25  # a class that needs more is doing two jobs


def test_no_ui_class_has_more_than_25_methods():
    big = []
    for rel, tree in _modules():
        if not rel.startswith("ui/"):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                n = sum(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) for x in node.body)
                if n > MAX_METHODS:
                    big.append(f"{rel}:{node.name} ({n})")
    assert not big, big
