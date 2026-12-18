"""Design tokens in three layers (no Qt).

1. **Primitives**: the raw colours, grouped in ramps (``NEUTRAL_DARK``, ``BLUE``…).
   Nothing outside this module uses them directly.
2. **Semantic roles** (``Tokens``): what a colour is *for*, per theme: ``bg`` behind
   everything, ``surface`` for panels, ``raised`` for cards, ``sunken`` for fields;
   ``separator`` for decorative lines; ``control_border`` for the edge of a field,
   combo box or checkbox; ``text`` / ``muted`` / ``text_subtle`` / ``disabled``;
   accent, selection and status colours.
3. **Component values** (``Metrics``): control height, table row height, panel header,
   radii and the spacing scale, for the chosen density and font size.

Contrast (WCAG 2.2 AA, checked by ``tests/test_ui_theme.py`` for every pair):
``text``, ``muted`` and ``text_subtle`` reach 4.5:1 on every background;
``control_border``, ``accent`` and the status colours reach 3:1. ``separator`` and
``border_strong`` are decorative and ``disabled`` is only for disabled items, so they
are exempt, as WCAG allows.
"""

from __future__ import annotations

from dataclasses import dataclass

DARK = "dark"
LIGHT = "light"
SYSTEM = "system"  # follow the operating system (dark when it has no preference)
MODES = (SYSTEM, DARK, LIGHT)

COMFORTABLE = "comfortable"
COMPACT = "compact"
DENSITIES = (COMFORTABLE, COMPACT)

SPACE = (4, 8, 12, 16, 24)  # the only margins and gaps the widgets use
RADIUS_S, RADIUS_M, RADIUS_L = 4, 6, 8  # inner items · controls · panels and cards

# ---- 1. primitives -------------------------------------------------------------------------------

NEUTRAL_DARK = {
    "950": "#0f1115", "900": "#121418", "850": "#181b21", "800": "#20242c", "780": "#262b34",
    "750": "#2a2f39", "700": "#3a4150", "550": "#646c7b", "500": "#667081", "400": "#848d9c",
    "350": "#8f98a8", "300": "#9199a8", "50": "#e4e7ed",
}
NEUTRAL_LIGHT = {
    "0": "#ffffff", "50": "#f4f5f7", "100": "#eef0f3", "150": "#e7e9ee", "170": "#e6e8ec",
    "200": "#d8dce3", "250": "#c2c8d2", "400": "#8a92a1", "450": "#7a8496", "550": "#616877",
    "560": "#5f6b7c", "600": "#586173", "900": "#1b2130",
}
BLUE = {"100": "#cfe0ff", "300": "#64b0ff", "350": "#5b9cff", "400": "#4f9dff", "600": "#2563eb",
        "650": "#1f6feb", "700": "#0969da", "800": "#24406e", "950": "#0b1220"}
GREEN = {"400": "#46c07a", "700": "#1a7f37"}
AMBER = {"300": "#f2c14e", "400": "#e5b647", "600": "#b7791f", "700": "#9a6700"}
RED = {"400": "#f2665c", "700": "#cf222e"}


# ---- 2. semantic roles ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Tokens:
    name: str
    bg: str
    surface: str
    raised: str
    sunken: str
    separator: str
    border_strong: str
    control_border: str
    text: str
    muted: str
    text_subtle: str
    disabled: str
    accent: str
    accent_text: str
    selection: str
    production: str
    service: str
    success: str
    warning: str
    error: str
    info: str
    neutral: str
    grid: str
    high_contrast: bool = False  # the set used when the operating system asks for more contrast

    def status(self, role: str) -> str:
        return {
            "success": self.success, "warning": self.warning, "error": self.error,
            "info": self.info, "neutral": self.neutral,
        }.get(role, self.neutral)


_D, _L = NEUTRAL_DARK, NEUTRAL_LIGHT

DARK_TOKENS = Tokens(
    name=DARK,
    bg=_D["900"], surface=_D["850"], raised=_D["800"], sunken=_D["950"],
    separator=_D["750"], border_strong=_D["700"], control_border=_D["500"],
    text=_D["50"], muted=_D["300"], text_subtle=_D["400"], disabled=_D["550"],
    accent=BLUE["350"], accent_text=BLUE["950"], selection=BLUE["800"],
    production=BLUE["400"], service=AMBER["300"],
    success=GREEN["400"], warning=AMBER["400"], error=RED["400"], info=BLUE["300"], neutral=_D["350"],
    grid=_D["780"],
)

LIGHT_TOKENS = Tokens(
    name=LIGHT,
    bg=_L["50"], surface=_L["0"], raised=_L["100"], sunken=_L["150"],
    separator=_L["200"], border_strong=_L["250"], control_border=_L["450"],
    text=_L["900"], muted=_L["600"], text_subtle=_L["550"], disabled=_L["400"],
    accent=BLUE["600"], accent_text=_L["0"], selection=BLUE["100"],
    production=BLUE["650"], service=AMBER["600"],
    success=GREEN["700"], warning=AMBER["700"], error=RED["700"], info=BLUE["700"], neutral=_L["560"],
    grid=_L["170"],
)

# High contrast, when the operating system asks for it: text reaches 7:1 (WCAG AAA) and edges
# 4.5:1 on every background; the same names, so everything that reads the tokens follows.
HIGH_CONTRAST = {  # primitives of the high-contrast sets, named by their hex value
    "000000": "#000000", "003c88": "#003c88", "0040a8": "#0040a8", "0a5a1c": "#0a5a1c", "121212": "#121212",
    "141414": "#141414", "1f4f8f": "#1f4f8f", "262626": "#262626", "333333": "#333333", "4a4a4a": "#4a4a4a",
    "595959": "#595959", "6b6b6b": "#6b6b6b", "6e4500": "#6e4500", "6ee69a": "#6ee69a", "7cc0ff": "#7cc0ff",
    "9a9a9a": "#9a9a9a", "9fd0ff": "#9fd0ff", "a1000b": "#a1000b", "b8d4ff": "#b8d4ff", "c8c8c8": "#c8c8c8",
    "d0d0d0": "#d0d0d0", "d6d6d6": "#d6d6d6", "e6e6e6": "#e6e6e6", "ebebeb": "#ebebeb", "f2f2f2": "#f2f2f2",
    "ff8a80": "#ff8a80", "ffd84d": "#ffd84d", "ffffff": "#ffffff",
}
_H = HIGH_CONTRAST

DARK_HC_TOKENS = Tokens(
    name=DARK,
    bg=_H["000000"], surface=_H["000000"], raised=_H["121212"], sunken=_H["000000"],
    separator=_H["9a9a9a"], border_strong=_H["d0d0d0"], control_border=_H["ffffff"],
    text=_H["ffffff"], muted=_H["f2f2f2"], text_subtle=_H["e6e6e6"], disabled=_H["9a9a9a"],
    accent=_H["7cc0ff"], accent_text=_H["000000"], selection=_H["1f4f8f"],
    production=_H["7cc0ff"], service=_H["ffd84d"],
    success=_H["6ee69a"], warning=_H["ffd84d"], error=_H["ff8a80"], info=_H["9fd0ff"], neutral=_H["d6d6d6"],
    grid=_H["4a4a4a"], high_contrast=True,
)

LIGHT_HC_TOKENS = Tokens(
    name=LIGHT,
    bg=_H["ffffff"], surface=_H["ffffff"], raised=_H["f2f2f2"], sunken=_H["ebebeb"],
    separator=_H["595959"], border_strong=_H["333333"], control_border=_H["000000"],
    text=_H["000000"], muted=_H["141414"], text_subtle=_H["262626"], disabled=_H["6b6b6b"],
    accent=_H["0040a8"], accent_text=_H["ffffff"], selection=_H["b8d4ff"],
    production=_H["0040a8"], service=_H["6e4500"],
    success=_H["0a5a1c"], warning=_H["6e4500"], error=_H["a1000b"], info=_H["003c88"], neutral=_H["333333"],
    grid=_H["c8c8c8"], high_contrast=True,
)

BACKGROUNDS = ("bg", "surface", "raised", "sunken")
TEXT_ROLES = ("text", "muted", "text_subtle")  # at least 4.5:1 on every background
EDGE_ROLES = ("control_border", "accent", "success", "warning", "error", "info")  # at least 3:1


def tokens_for(name: str, high_contrast: bool = False) -> Tokens:
    """The tokens of theme ``name`` (dark for an unknown name), the high-contrast set if asked."""
    if high_contrast:
        return LIGHT_HC_TOKENS if name == LIGHT else DARK_HC_TOKENS
    return LIGHT_TOKENS if name == LIGHT else DARK_TOKENS


# ---- type scale ----------------------------------------------------------------------------------

#: role → (size at a 13 px body, weight). Sizes scale with the interface font: ``body`` is that font.
TYPE_SCALE: dict[str, tuple[int, int]] = {
    "caption": (11, 400),
    "body": (13, 400),
    "strong": (13, 600),  # panel and section titles (sentence case, muted)
    "title": (15, 600),  # dialog summaries
    "heading": (18, 600),  # empty states
    "display": (24, 600),  # the start page
}


def type_points(role: str, body_points: float) -> float:
    """Point size of ``role`` when the body text is ``body_points``."""
    size, _weight = TYPE_SCALE[role]
    return round(body_points * size / TYPE_SCALE["body"][0], 1)


# ---- 3. component values -------------------------------------------------------------------------

@dataclass(frozen=True)
class Metrics:
    """Sizes in pixels for one density and one font: they grow with the interface font."""

    density: str
    line: int  # height of one line of interface text
    control: int  # buttons, fields, combo and spin boxes
    row: int  # rows of tables, trees and lists
    header: int  # panel headers

    def inner(self, padding: int, border: int = 1) -> int:
        """The content height that makes a control ``control`` tall with this padding and border."""
        return max(self.line, self.control - 2 * (padding + border))


def metrics_for(line: int, density: str = COMFORTABLE) -> Metrics:
    """32 px controls and 28 px rows at the default font (19 px lines); 28 and 24 when compact."""
    compact = density == COMPACT
    return Metrics(
        density=COMPACT if compact else COMFORTABLE,
        line=line,
        control=line + (9 if compact else 13),
        row=line + (5 if compact else 9),
        header=line + (9 if compact else 13),
    )


def density_name(value) -> str:
    return COMPACT if value == COMPACT else COMFORTABLE
