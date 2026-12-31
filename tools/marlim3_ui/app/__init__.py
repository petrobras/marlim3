"""Application layer: uses Qt but no widgets.

``context`` (the composition root), ``preferences``, ``tasks``, ``workspace`` and
``commands`` live here. ``core`` stays pure Python; ``ui`` holds the widgets and talks to
``core`` services through this layer. ``tests/test_ui_layers.py`` checks the import rules.
"""
