"""Typed preferences: every key the interface stores, with its type, default and allowed values.

No module outside this one spells a preference key. ``Preferences`` wraps ``QSettings``
(the registry on Windows, an ini file elsewhere) and converts values on the way out, so
``"true"`` from an ini file and ``True`` from the registry both read as ``True``.

User data does not live here: the batch list is ``batch.json`` and the unapplied
Preferências form is ``settings.draft.json``, both in the data folder beside the job
history (``Services``). ``migrate`` moves them out of the preferences of older versions.

The preferences carry a version (``meta/version``). Each step in ``MIGRATIONS`` upgrades
from one version to the next and runs once, in order, at start-up.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QSettings

from ..core.i18n import LANGUAGES

log = logging.getLogger(__name__)

THEMES = ("system", "dark", "light")
DENSITIES = ("comfortable", "compact")
RESULT_DISPLAYS = ("same", "stacked")
MAX_RECENT = 10


@dataclass(frozen=True)
class Key:
    """One stored value. ``kind`` is ``bool``, ``int``, ``float``, ``str``, ``list`` or ``bytes``
    (an ini file gives list items back as strings: callers that store numbers convert them)."""

    name: str
    kind: type
    default: Any = None
    choices: tuple[Any, ...] | None = None
    doc: str = ""


@dataclass(frozen=True)
class Family:
    """Keys made from a template, one per pane or view: ``Family("layout/{}/sizes", list).of("tramo")``."""

    template: str
    kind: type
    default: Any = None
    doc: str = ""

    def of(self, *names: str) -> Key:
        if len(names) != self.template.count("{}") or not all(names):
            raise ValueError(f"bad names for {self.template}: {names!r}")
        return Key(self.template.format(*names), self.kind, self.default, None, self.doc)


VERSION = Key("meta/version", int, 0, doc="version of the stored preferences (see MIGRATIONS)")
THEME = Key("ui/theme", str, "system", THEMES, "Exibir › Tema")
FONT_SIZE = Key("ui/fontSize", float, 0.0, doc="interface font in points; 0 is the system default")
DENSITY = Key("ui/density", str, "comfortable", DENSITIES)
LANGUAGE = Key("ui/language", str, "pt-BR", LANGUAGES)
RESTORE_SESSION = Key("ui/restoreSession", bool, True, doc="reopen the tabs of the last session")
RECENT_FILES = Key("files/recent", list, (), doc=f"most recent first, at most {MAX_RECENT}")
PINNED_FILES = Key("files/pinned", list, (), doc="recent files pinned to the top of the start page")
SESSION_FILES = Key("files/session", list, (), doc="tabs open when the app last closed")
WINDOW_GEOMETRY = Key("window/geometry", bytes, None)
BOTTOM_VISIBLE = Key("layout/bottom", bool, False, doc="the bottom panel (Problemas, Saída)")
BOTTOM_SPLITTER = Key("layout/bottomSplitter", list, None)
RESULTS_MARKERS = Key("results/markers", bool, False)
RESULTS_FIXED_RANGE = Key("results/profiles/fixedRange", bool, True,
                          doc="Perfis: Y axes held at the minimum and maximum of the whole simulation")
RESULTS_WHOLE_TIME = Key("results/trends/wholeTime", bool, True,
                         doc="Tendências: a run that went on from a saved state starts at the instant of that state")
RESULTS_AUTO_REFRESH = Key("results/autoRefresh", bool, True,
                           doc="Resultados: read the case again while its result files change (a run writing them)")
RESULTS_RECENT = Key("results/recentFolders", list, (),
                     doc=f"result folders added, most recent first, at most {MAX_RECENT}")
RESULTS_DISPLAY = Key("results/display", str, "same", RESULT_DISPLAYS)
UNIT_SYSTEM = Key("units/system", str, "engine", ("engine", "si", "field"),
                  doc="units shown: as the engine has them, SI (metric) or field units (core.unit_system)")
UNIT_OVERRIDES = Key("units/overrides", list, (), doc="units chosen per quantity, as quantity=unit")
RESULTS_PT_FIXED_RANGE = Key("results/pt/fixedRange", bool, True,
                             doc="Perfis pT: the pressure axis held at the minimum and maximum of the whole simulation")
RESULTS_PT_HYDRATE = Key("results/pt/hydrate", str, "", doc="Perfis pT: the hydrate curve drawn (a library file)")
RESULTS_SUBCOOLING_FLOOR = Key("results/subcoolingFloor", float, -50.0,
                               doc="the lowest hydrate subcooling of Tendências and Perfis, °C")
RESULTS_WAX_TEMPERATURE = Key("results/waxTemperature", float, 30.0,
                              doc="the wax appearance temperature of the margin of Tendências and Perfis, °C")
RESULTS_EROSIONAL_C = Key("results/erosionalC", float, 100.0, doc="the constant C of the erosional velocity, API RP 14E")
RESULTS_COOLDOWN_HOLDUP = Key("results/cooldown/holdup", float, 0.1,
                              doc="Resfriamento: the liquid holdup from which a section can form hydrates")
RESULTS_COOLDOWN_MARGIN = Key("results/cooldown/margin", float, 0.0,
                              doc="Resfriamento: °C kept from the hydrate envelope")
RESULTS_PT_CONSTANT = Key("results/pt/constant", bool, False, doc="Perfis pT: a constant temperature line drawn")
RESULTS_PT_CONSTANT_T = Key("results/pt/constantTemperature", float, 30.0, doc="Perfis pT: its temperature, °C")
RESULTS_PT_CONSTANT_NAME = Key("results/pt/constantName", str, "",
                               doc="Perfis pT: its name; empty: WAT in English, TCD in Portuguese")
#: the 3D view's drawing: OpenGL, OpenGL whose first picture is not done yet, QPainter (``ui.scene3d.drawer``)
DRAWINGS = ("opengl", "trying", "simple")
RESULTS_3D_DRAWING = Key("results/3d/drawing", str, "opengl", DRAWINGS, doc="3D: how it is drawn")
RESULTS_3D_UNIT = Key("results/3d/unit", bool, False, doc="3D: the production unit drawn")
RESULTS_3D_WATER = Key("results/3d/water", bool, True, doc="3D: the sea drawn")
RESULTS_3D_FORMATION = Key("results/3d/formation", bool, True, doc="3D: the ground and its rocks drawn")
RESULTS_3D_EQUIPMENT = Key("results/3d/equipment", bool, True, doc="3D: the active equipment drawn")
RESULTS_3D_LABELS = Key("results/3d/labels", bool, True, doc="3D: pressures and temperatures beside the line")
RESULTS_3D_MOVEMENT = Key("results/3d/movement", bool, True, doc="3D: the flow drawn moving")
RESULTS_3D_SPEED = Key("results/3d/speed", int, 0,
                       doc="3D: seconds of the simulation per second of playback; 0: chosen for the run")
RESULTS_TIME_UNIT = Key("results/timeUnit", str, "",
                        doc="Resultados: the unit of the instants (s, min, h, d); empty: that of the unit system")
CHART_PALETTE = Key("charts/palette", str, "marlim", doc="Gráficos: the palette of the series (``ui.design.charts``)")
CHART_COLORS = Key("charts/colors", list, (), doc="Gráficos: the user's own colours, #rrggbb")
CHART_LINE = Key("charts/lineWidth", float, 2.0, doc="Gráficos: the width of the curves, in pixels")
CHART_GRID = Key("charts/grid", bool, True, doc="Gráficos: the grid shown")
HIGH_CONTRAST = Key("ui/highContrast", bool, False, doc="high-contrast colours even when the system does not ask")
LIBRARY_FOLDER = Key("library/folder", str, "", doc="Biblioteca folder; empty: Documents/Marlim3/Biblioteca")
LIBRARY_MODELS = Key("library/modelsFolder", str, "", doc="where Biblioteca last looked for models to apply to")
UPDATE_CHECK = Key("updates/check", bool, False, doc="look for a newer release on GitHub at startup (off by default)")

PANEL_VISIBLE = Family("layout/{}", bool, True, "a document panel shown (View menu)")
PANE_SIZES = Family("layout/{}/sizes", list, None, "sizes of a splitter's panes")
PANE_COLLAPSED = Family("layout/{}/collapsed", list, (), "keys of a splitter's collapsed panes")
TABLE_FIT = Family("tables/{}/fit", bool, None, "a table's columns fitted to its width (None: its default)")
TABLE_WRAP = Family("tables/{}/wrap", bool, None, "a table's header text wrapped (None: its default)")
TABLE_HIDDEN = Family("tables/{}/hidden", list, None, "ids of a table's hidden columns (None: its default)")
TABLE_HIDDEN_IN = Family("tables/{}/{}/hidden", list, None, "hidden columns of a table, per context")
AXIS_UNIT = Family("plots/{}/{}/{}", str, "", "unit shown on a chart axis: chart, axis role, source unit")

KEYS: tuple[Key, ...] = (VERSION, THEME, FONT_SIZE, DENSITY, LANGUAGE, RESTORE_SESSION, RECENT_FILES,
                         PINNED_FILES, SESSION_FILES, WINDOW_GEOMETRY, BOTTOM_VISIBLE, BOTTOM_SPLITTER, RESULTS_MARKERS,
                         RESULTS_FIXED_RANGE, RESULTS_AUTO_REFRESH, RESULTS_WHOLE_TIME,
                         RESULTS_RECENT,
                         RESULTS_DISPLAY, UNIT_SYSTEM, UNIT_OVERRIDES,
                         RESULTS_PT_FIXED_RANGE, RESULTS_PT_HYDRATE, RESULTS_SUBCOOLING_FLOOR,
                         RESULTS_WAX_TEMPERATURE, RESULTS_EROSIONAL_C,
                         RESULTS_COOLDOWN_HOLDUP, RESULTS_COOLDOWN_MARGIN, RESULTS_PT_CONSTANT, RESULTS_PT_CONSTANT_T,
                         RESULTS_PT_CONSTANT_NAME, RESULTS_3D_DRAWING, RESULTS_3D_UNIT, RESULTS_3D_WATER,
                         RESULTS_3D_FORMATION, RESULTS_3D_EQUIPMENT, RESULTS_3D_LABELS, RESULTS_3D_MOVEMENT,
                         RESULTS_3D_SPEED, RESULTS_TIME_UNIT,
                         CHART_PALETTE, CHART_COLORS, CHART_LINE, CHART_GRID,
                         UPDATE_CHECK, HIGH_CONTRAST)
FAMILIES: tuple[Family, ...] = (PANEL_VISIBLE, PANE_SIZES, PANE_COLLAPSED, TABLE_FIT, TABLE_WRAP, TABLE_HIDDEN,
                                TABLE_HIDDEN_IN, AXIS_UNIT)

# Keys of older versions, read only by migrations.
_OLD_BATCH = "batch/files"
_OLD_DRAFT = "settings/draft"


def _convert(key: Key, raw: Any) -> Any:
    """``raw`` from QSettings as ``key.kind``; ``key.default`` when it cannot be read."""
    if raw is None:
        return list(key.default) if isinstance(key.default, tuple) else key.default
    kind = key.kind
    value: Any
    try:
        if kind is bool:
            value = raw.strip().lower() in ("true", "1", "yes") if isinstance(raw, str) else bool(raw)
        elif kind is int:
            value = int(raw)
        elif kind is float:
            value = float(raw or 0)
        elif kind is str:
            value = str(raw)
        elif kind is list:  # an ini file stores a one-item list as a plain string, an empty one as ""
            value = ([raw] if raw else []) if isinstance(raw, str) else list(raw)
        elif kind is bytes:
            value = raw if isinstance(raw, QByteArray) else QByteArray(bytes(raw))
        else:
            raise TypeError(kind)
    except (TypeError, ValueError):
        log.warning("preference %s has an unreadable value %r; the default is used", key.name, raw)
        return list(key.default) if isinstance(key.default, tuple) else key.default
    if key.choices is not None and value not in key.choices:
        return key.default
    return value


class Preferences:
    """The interface's stored choices. ``get(THEME)``, ``set(THEME, "light")``, ``remove(…)``."""

    def __init__(self, settings: QSettings | None = None):
        self.settings = settings if settings is not None else QSettings()

    @classmethod
    def of(cls, value: Preferences | QSettings | None) -> Preferences:
        """``value`` as preferences (a ``QSettings`` is wrapped; ``None`` gives the application's)."""
        return value if isinstance(value, Preferences) else cls(value)

    def get(self, key: Key) -> Any:
        return _convert(key, self.settings.value(key.name))

    def set(self, key: Key, value: Any) -> None:
        if key.choices is not None and value not in key.choices:
            raise ValueError(f"{key.name}: {value!r} is not one of {key.choices}")
        if key.kind is list and value is not None:
            value = list(value)
        self.settings.setValue(key.name, value)

    def remove(self, key: Key) -> None:
        self.settings.remove(key.name)

    def contains(self, key: Key) -> bool:
        return self.settings.contains(key.name)

    def sync(self) -> None:
        self.settings.sync()


# ---- migrations ----------------------------------------------------------------------------------

def _v1_user_data_to_files(prefs: Preferences, data_dir: Path) -> None:
    """Version 1: the batch list and the settings draft leave the preferences for files."""
    s = prefs.settings
    batch = s.value(_OLD_BATCH)
    if batch is not None:
        files = _convert(Key(_OLD_BATCH, list, ()), batch)
        if files and not (data_dir / BATCH_FILE).exists():
            write_json(data_dir / BATCH_FILE, files)
        s.remove(_OLD_BATCH)
    draft = s.value(_OLD_DRAFT)
    if draft is not None:
        if isinstance(draft, str) and draft and not (data_dir / DRAFT_FILE).exists():
            try:
                write_json(data_dir / DRAFT_FILE, json.loads(draft))
            except ValueError:
                log.warning("the saved settings draft is not valid JSON and was dropped")
        s.remove(_OLD_DRAFT)


#: (version reached, step); applied in order to preferences older than that version
MIGRATIONS: tuple[tuple[int, Callable[[Preferences, Path], None]], ...] = ((1, _v1_user_data_to_files),)
CURRENT_VERSION = MIGRATIONS[-1][0]

BATCH_FILE = "batch.json"
DRAFT_FILE = "settings.draft.json"


def write_json(path: Path, data: Any) -> None:
    """Write ``data`` as UTF-8 JSON through a temporary file, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        log.warning("%s could not be read (%s); it is ignored", path, e)
        return default


def migrate(prefs: Preferences, data_dir: Path) -> int:
    """Bring ``prefs`` (and the user data it used to hold) up to ``CURRENT_VERSION``; returns the old version."""
    old = prefs.get(VERSION)
    for version, step in MIGRATIONS:
        if old < version:
            step(prefs, data_dir)
            log.info("preferences migrated to version %s", version)
    if old < CURRENT_VERSION:
        prefs.set(VERSION, CURRENT_VERSION)
    return int(old)
