"""Which of the two drawings the 3D view uses: OpenGL (``renderer``) or, where there is none, QPainter (``sketch``).

A faulty graphics driver can close the whole program, so the OpenGL drawing is on trial until its first picture is
done, and the preference says so meanwhile. A program that finds it still on trial takes the simple drawing.
"""

from __future__ import annotations

import logging
from typing import Protocol

from PySide6.QtGui import QImage

from ...app import preferences as pref
from ...app.preferences import Preferences
from ...core import fittings as ft
from ...core import flow_scene as fs
from ..design.flow import FlowColors, SceneColors
from .camera import Camera
from .scenery import Scenery, Shown
from .sketch import Sketch

log = logging.getLogger(__name__)

OPENGL, TRYING, SIMPLE = pref.DRAWINGS
#: why the simple drawing is used: the user asked for it, OpenGL closed the program, there is no OpenGL 3.3
CHOSEN, CLOSED, MISSING = "chosen", "closed", "missing"


class Unavailable(RuntimeError):
    """There is no OpenGL 3.3 here, or it stopped working."""


class Drawer(Protocol):
    device: str

    def set_colors(self, flow: FlowColors, scene: SceneColors) -> None: ...

    def set_scene(self, scenery: Scenery, drawing: fs.Drawing, stage: fs.Stage) -> None: ...

    def set_stations(self, found: fs.Stations) -> None: ...

    def set_work(self, work: ft.Work) -> None: ...

    def set_shown(self, shown: Shown) -> None: ...

    def image(self, camera: Camera, width: int, height: int, shift: float, dot: float = 1.0,
              gas: float = 0.0) -> QImage: ...

    def release(self) -> None: ...


def open_drawer(prefs: Preferences) -> tuple[Drawer, str]:
    """The drawing to use here and, when it is the simple one, why. ``worked`` ends its trial."""
    wanted = prefs.get(pref.RESULTS_3D_DRAWING)
    if wanted == SIMPLE:
        return Sketch(), CHOSEN
    if wanted == TRYING:
        prefs.set(pref.RESULTS_3D_DRAWING, SIMPLE)
        log.warning("3D view: the program closed while it tried OpenGL; the simple drawing is used from now on")
        return Sketch(), CLOSED
    prefs.set(pref.RESULTS_3D_DRAWING, TRYING)
    prefs.sync()  # on disk before the driver has a chance to fail
    try:
        from .renderer import Renderer

        return Renderer(), ""
    except (Unavailable, ImportError) as e:
        prefs.set(pref.RESULTS_3D_DRAWING, OPENGL)  # nothing broke: a driver installed later is found
        log.info("3D view: simple drawing (%s)", e)
        return Sketch(), MISSING


def worked(prefs: Preferences) -> None:
    """The first picture is done."""
    if prefs.get(pref.RESULTS_3D_DRAWING) == TRYING:
        prefs.set(pref.RESULTS_3D_DRAWING, OPENGL)
