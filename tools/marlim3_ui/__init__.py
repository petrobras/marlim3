"""Marlim 3 desktop interface (PySide6).

``core`` is pure Python (no Qt) and holds the documents, schema, domain and
services; ``app`` holds the Qt state without widgets; ``ui`` holds the widgets.
Run with ``python -m marlim3_ui``.

The version is the interface's own, from ``pyproject.toml`` in this folder (the
single source, also used for the Windows version resource, the installer and the
``ui-v*`` release tags); the engine repository's version is ``resources.marlim3_version``.
"""

from .resources import ui_version

__all__ = ["__version__"]
__version__ = ui_version()
