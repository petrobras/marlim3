"""Units: families of compatible units and the conversion between them.

``display = a * value + b`` (``b`` only for absolute temperatures). Pressures are absolute (no gauge units).
Coefficients per degree (conductivity, heat transfer, specific heat, expansion) are temperature *differences*: a factor,
never an offset. Which unit the interface shows for each quantity is ``core.unit_system``.
"""

from __future__ import annotations

import math

# family -> {unit: (a, b)} converting the unit to the family's base: base = a * value + b
FAMILIES: dict[str, dict[str, tuple[float, float]]] = {
    "length": {"m": (1, 0), "km": (1000, 0), "cm": (0.01, 0), "mm": (0.001, 0), "ft": (0.3048, 0),
               "in": (0.0254, 0), "mi": (1609.344, 0)},
    "pressure": {"Pa": (1, 0), "kPa": (1e3, 0), "MPa": (1e6, 0), "bar": (1e5, 0), "kgf/cm2": (98066.5, 0),
                 "psi": (6894.757293, 0), "atm": (101325, 0)},
    "temperature": {"K": (1, 0), "C": (1, 273.15), "F": (5 / 9, 273.15 - 32 * 5 / 9)},
    "time": {"s": (1, 0), "min": (60, 0), "h": (3600, 0), "d": (86400, 0)},
    "velocity": {"m/s": (1, 0), "km/h": (1 / 3.6, 0), "ft/s": (0.3048, 0)},
    "conductivity": {"W/(m.K)": (1, 0), "Btu/(h.ft.F)": (1.730734666, 0)},
    "heattransfer": {"W/(m2.K)": (1, 0), "Btu/(h.ft2.F)": (5.678263341, 0)},
    "specificheat": {"J/(kg.K)": (1, 0), "kJ/(kg.K)": (1e3, 0), "Btu/(lb.F)": (4186.8, 0)},
    "expansion": {"1/K": (1, 0), "1/F": (1.8, 0)},
    "compressibility": {"1/Pa": (1, 0), "1/kPa": (1e-3, 0), "1/bar": (1e-5, 0), "1/(kgf/cm2)": (1 / 98066.5, 0),
                        "1/psi": (1 / 6894.757293, 0)},
    "productivity": {"(Sm3/d)/(kgf/cm2)": (1 / 98066.5, 0), "(Sm3/d)/bar": (1e-5, 0),
                     "(STB/d)/psi": (0.158987294928 / 6894.757293, 0)},
    "frequency": {"Hz": (1, 0), "rpm": (1 / 60, 0)},
    "angle": {"rad": (1, 0), "degree": (math.pi / 180, 0)},
    "surfacetension": {"N/m": (1, 0), "mN/m": (1e-3, 0), "dyn/cm": (1e-3, 0)},
    "permeability": {"mD": (1, 0), "darcy": (1e3, 0)},
    "gor": {"Sm3/Sm3": (1, 0), "scf/STB": (0.0283168466 / 0.158987294928, 0)},
    "fraction": {"m3/m3": (1, 0), "%": (0.01, 0)},
    "volume": {"m3": (1, 0), "L": (1e-3, 0), "cm3": (1e-6, 0), "in3": (1.6387064e-5, 0), "ft3": (0.028316846592, 0),
               "bbl": (0.158987294928, 0)},
    "massflow": {"kg/s": (1, 0), "kg/h": (1 / 3600, 0), "kg/d": (1 / 86400, 0), "t/d": (1000 / 86400, 0),
                 "lb/s": (0.45359237, 0)},
    "volflow": {"m3/s": (1, 0), "m3/h": (1 / 3600, 0), "m3/d": (1 / 86400, 0), "bbl/d": (0.158987294928 / 86400, 0),
                "L/s": (0.001, 0), "gal/min": (0.003785411784 / 60, 0)},
    "stdflow": {"Sm3/d": (1, 0), "Sm3/h": (24, 0), "MMSm3/d": (1e6, 0), "kSm3/d": (1e3, 0),
                "scf/d": (0.0283168466, 0), "Mscf/d": (28.3168466, 0), "MMscf/d": (28316.8466, 0),
                "STB/d": (0.158987294928, 0), "bbl/d (std)": (0.158987294928, 0)},
    "density": {"kg/m3": (1, 0), "g/cm3": (1000, 0), "lb/ft3": (16.01846337, 0)},
    "viscosity": {"Pa.s": (1, 0), "cP": (0.001, 0), "mPa.s": (0.001, 0)},
    "gradient": {"Pa/m": (1, 0), "kPa/m": (1e3, 0), "bar/m": (1e5, 0), "kgf/cm2/m": (98066.5, 0),
                 "kgf/cm2/km": (98.0665, 0),
                 "psi/ft": (6894.757293 / 0.3048, 0)},
    "power": {"W": (1, 0), "kW": (1e3, 0), "MW": (1e6, 0), "hp": (745.699872, 0)},
    "mass": {"kg": (1, 0), "t": (1000, 0), "lb": (0.45359237, 0)},
}

# spellings found in result files, models and the engine's schemas -> canonical unit
ALIASES = {
    "kgf/cm²": "kgf/cm2", "kgf/cm^2": "kgf/cm2", "°c": "C", "oc": "C", "degc": "C", "ºc": "C", "°f": "F",
    "of": "F", "degf": "F", "ºf": "F", "sm3/d": "Sm3/d", "sm³/d": "Sm3/d", "m³/d": "m3/d", "m³/s": "m3/s",
    "kg/m³": "kg/m3", "pa·s": "Pa.s", "pa s": "Pa.s", "cp": "cP", "seg": "s", "sec": "s", "lbm/ft3": "lb/ft3",
    "dias": "d", "dia": "d", "day": "d", "days": "d", "bpd": "bbl/d", "stb/d": "STB/d", "°": "degree", "deg": "degree",
    "w/m.k": "W/(m.K)", "w/(m.degc)": "W/(m.K)", "w/(m.°c)": "W/(m.K)", "w/(m-k)": "W/(m.K)", "j/kg.k": "J/(kg.K)",
    "j/[kg c]": "J/(kg.K)",
    "j/(kg/k)": "J/(kg.K)", "j/(kg.degc)": "J/(kg.K)", "j/(kg.°c)": "J/(kg.K)", "[kgf/cm2]^(-1)": "1/(kgf/cm2)",
    "1/°c": "1/K", "1/°f": "1/F", "(sm3/d)/bar": "(Sm3/d)/bar", "m^3/m^3": "m3/m3", "m³/m³": "m3/m3",
    "fração volumétrica": "m3/m3", "fraction": "m3/m3", "-": None,
}
_CANON = {u.casefold(): u for fam in FAMILIES.values() for u in fam}
# how a unit reads in the interface (the table's spelling otherwise)
LABELS = {"C": "°C", "F": "°F", "degree": "°", "m3/m3": "m³/m³", "Btu/(h.ft.F)": "Btu/(h.ft.°F)",
          "W/(m2.K)": "W/(m².K)", "Btu/(h.ft2.F)": "Btu/(h.ft².°F)",
          "Btu/(lb.F)": "Btu/(lb.°F)", "1/F": "1/°F"}


def canonical(unit: str | None) -> str | None:
    """The table's spelling of ``unit``; None when it is not convertible (or empty, or ``-``)."""
    if not unit:
        return None
    for u in (unit.strip(), unit.strip().strip("[]()").strip()):  # "(sm3/d)/(kgf/cm2)" whole first
        key = u.casefold()
        if key in _CANON:
            return _CANON[key]
        if key in ALIASES:
            return ALIASES[key]
    return None


def label(unit: str | None) -> str:
    """How ``unit`` reads on screen (°C for C); an unknown unit as written."""
    if not unit:
        return ""
    c = canonical(unit)
    return LABELS.get(c, c) if c else unit.strip()


def family(unit: str | None) -> str | None:
    c = canonical(unit)
    return next((f for f, members in FAMILIES.items() if c in members), None) if c else None


def choices(unit: str | None) -> list[str]:
    """Units an axis in ``unit`` can switch to (its family), or [] when unknown."""
    f = family(unit)
    return list(FAMILIES[f]) if f else []


def transform(src: str | None, dst: str | None, difference: bool = False) -> tuple[float, float]:
    """``(a, b)`` with ``value_in_dst = a * value_in_src + b``; identity when not convertible.

    ``difference``: the value is a difference (a temperature step): a factor only, never the offset."""
    f = family(src)
    if f is None or dst is None or family(dst) != f:
        return 1.0, 0.0
    cs, cd = canonical(src), canonical(dst)
    if cs is None or cd is None:
        return 1.0, 0.0
    a1, b1 = FAMILIES[f][cs]
    a2, b2 = FAMILIES[f][cd]
    return a1 / a2, 0.0 if difference else (b1 - b2) / a2


def convert(value: float, src: str, dst: str, difference: bool = False) -> float:
    a, b = transform(src, dst, difference)
    return a * value + b
