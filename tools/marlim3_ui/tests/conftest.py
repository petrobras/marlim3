"""Shared test set-up.

The window fixtures end with ``deleteLater()``, which Qt only honours when the event loop returns to the
level the call was made at; pytest never runs that loop, so every window of every test stayed alive and the
next ones (each theme change, each chart's menus) walked them all. Deleting them after each test keeps the
run linear.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _delete_later_widgets():
    yield
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
    except ImportError:  # the core tests run without Qt
        return
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
