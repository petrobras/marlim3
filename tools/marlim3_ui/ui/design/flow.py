"""Colours of the flow (no Qt): the liquid, the gas and the pipe, the same in the legend of the charts and in the
3D view, and those of the ground, the sea and the platform around the pipe in the 3D view.

The liquid is the brown of crude oil and the gas is nearly white, so the two stay apart in both themes and for
every colour-vision deficiency (at least 3:1, checked by ``tests/test_ui_flow_patterns.py``). A pattern is told by
its shape and its name, never by a colour of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from .tokens import DARK, LIGHT


@dataclass(frozen=True)
class FlowColors:
    liquid: str
    gas: str
    wall: str  # the pipe


FLOW: dict[str, FlowColors] = {
    DARK: FlowColors("#b8621f", "#f6efe4", "#9199a8"),
    LIGHT: FlowColors("#ad5a18", "#fdf7ec", "#616877"),
}


def flow_colors(theme: str) -> FlowColors:
    """The colours of ``theme`` (dark for an unknown name)."""
    return FLOW.get(theme, FLOW[DARK])


@dataclass(frozen=True)
class SceneColors:
    """What surrounds the pipe in the 3D view. Only the backdrop and the labels follow the theme: the rest is lit
    by the scene itself."""

    sky_top: str
    sky_bottom: str
    label: str  # the plate of a label and its text
    label_text: str
    water_top: str = "#66aecb"
    water_middle: str = "#24699a"
    water_deep: str = "#141a30"
    wave_light: str = "#a9cbdb"
    wave_dark: str = "#4c6f88"
    sand: str = "#c9c09c"
    sand_dark: str = "#8f8a72"
    #: each rock of ``core.lithology``: its colour and the one of its grains, joints, veins or laminae
    rocks: tuple[tuple[str, str], ...] = (("#c98f45", "#6f4520"), ("#bdb79d", "#77725f"), ("#ece7ee", "#c3aecb"),
                                          ("#5d646b", "#30353c"))
    rock: str = "#8d7b5f"
    casing_light: str = "#93b4bf"
    casing_dark: str = "#14343b"
    cement: str = "#77797b"  # around the casing
    joint: str = "#a3c0c9"
    ring: str = "#a7a59b"
    collar: str = "#8fa6b8"  # where the diameter of the pipe changes
    glow: str = "#c4dcf2"  # the outline of the pipe
    hull: str = "#7e2a1e"
    hull_side: str = "#3b3f46"
    deck: str = "#6d5a48"
    modules: tuple[str, ...] = ("#e9e6da", "#d9a441", "#8f9aa3", "#c9672f")
    frame: str = "#e8b923"
    mooring: str = "#1d232c"
    # the equipment: a valve is green, red or, partly open, the orange of the Marlim 3 logo
    open: str = "#00d455"
    closed: str = "#ff1f3d"
    partial: str = "#faa200"
    lift: str = "#1fb0e6"  # the gas of the gas lift, an open gas-lift valve and what is running: the logo's blue
    lift_edge: str = "#0d1f2e"
    lift_shut: str = "#4a5361"  # a closed gas-lift valve
    port: str = "#f2fbff"
    annulus: str = "#c9d2d4"  # where it is drawn wider, for a gas-lift valve to fit in
    steel: str = "#a3b2bf"
    off: str = "#59626e"  # what is stopped
    unknown: str = "#98a0ab"
    heat: str = "#e2502b"
    pig: str = "#ff3fb4"  # one that travels: no fluid, valve or rock has this colour


SCENE: dict[str, SceneColors] = {
    DARK: SceneColors("#23252f", "#0c1a30", "#14181f", "#f2f4f7"),
    LIGHT: SceneColors("#d5e0eb", "#f5f7fa", "#1d232c", "#f7f8fa"),
}


def scene_colors(theme: str) -> SceneColors:
    """The colours around the pipe in ``theme`` (dark for an unknown name)."""
    return SCENE.get(theme, SCENE[DARK])


#: the map of a shutdown, by the states of ``core.cooldown``, in any theme: out of the hydrate envelope with less liquid
#: than the limit and with more, then in it with less all the way downstream, with more downstream and with more in the
#: section. Petrobras colours (green, lime, yellow, orange), and a red, which they do not have
COOLDOWN = ("#008043", "#95a101", "#eccd01", "#ce7000", "#d3202e")
