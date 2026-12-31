"""Exchangeable settings JSON.

Interface preferences (theme, recent files, window state) are not part of
this file; they live in the host's per-user preferences (QSettings).
An invalid settings file is rejected as a whole, never applied partially.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from collections.abc import Iterable
from typing import Any

MAX_ENGINES = 10
_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNC_RE = re.compile(r"^(?:\\\\|//)(?:wsl\.localhost|wsl\$)[\\/]([^\\/]+)((?:[\\/].*)?)$", re.IGNORECASE)
RELEASES_URL = "https://github.com/petrobras/marlim3/releases"


class SettingsError(ValueError):
    pass


@dataclass
class Engine:
    id: str
    name: str
    executable: str
    kind: str = "native"
    enabled: bool = True
    default: bool = False
    distribution: str | None = None

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        if d["distribution"] is None:
            del d["distribution"]
        return d


@dataclass
class Settings:
    language: str = "pt-BR"
    engines: list[Engine] = field(default_factory=list)
    outputDirectory: str = ""
    parallelism: int = 4  # simultaneous runs; about the physical (performance) cores
    python: str = "python"
    mr2Executable: str = ""
    hidePanelOnFocus: bool = True
    confirmReplace: bool = True  # ask before a run removes the previous run's results from its folder
    confirmSave: bool = True  # ask before a run saves the unsaved files it reads; off: they are saved

    def default_engine(self) -> Engine | None:
        enabled = [e for e in self.engines if e.enabled]
        return next((e for e in enabled if e.default), enabled[0] if enabled else None)

    def to_json(self) -> dict[str, Any]:
        s = asdict(self)
        s["engines"] = [e.to_json() for e in self.engines]
        return {"version": 1, "settings": s}


def is_empty_engine(e: Engine) -> bool:
    """A row added but never filled in: no name and no executable."""
    return not e.name.strip() and not e.executable.strip()


def without_empty_engines(s: Settings) -> Settings:
    """``s`` without empty engine rows; the default moves to the first enabled engine if it was one of them."""
    from dataclasses import replace

    engines = [e for e in s.engines if not is_empty_engine(e)]
    if len(engines) == len(s.engines):
        return s
    if engines and not any(e.default and e.enabled for e in engines):
        first = next((e for e in engines if e.enabled), engines[0])
        engines = [replace(e, default=e is first) for e in engines]
    return replace(s, engines=engines)


def make_engine_id(name: str, taken: Iterable[str] = ()) -> str:
    """Stable id from a display name: accents removed, invalid characters replaced, suffix on clash."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9_.-]+", "-", folded).strip("-.").lower()[:32] or "motor"
    used = {t.casefold() for t in taken}
    candidate, n = base, 2
    while candidate.casefold() in used:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def wsl_target(executable: str, distribution: str | None) -> tuple[str | None, str]:
    """(distribution, Linux path) of a WSL engine.

    Accepts an absolute Linux path or a ``\\\\wsl.localhost\\<distro>\\...`` /
    ``\\\\wsl$\\<distro>\\...`` UNC path. A distribution given explicitly
    that contradicts the UNC path is rejected. ``None`` means the default one.
    """
    exe = (executable or "").strip()
    dist = (distribution or "").strip() or None
    m = _UNC_RE.match(exe)
    if m:
        unc_dist, rest = m.group(1), m.group(2).replace("\\", "/") or "/"
        if dist and dist.casefold() != unc_dist.casefold():
            raise SettingsError(
                f"The distribution {dist!r} contradicts the WSL path, which points to {unc_dist!r}.")
        return unc_dist, rest
    if exe.startswith("/"):
        return dist, exe
    raise SettingsError("A WSL engine needs an absolute Linux path (/...) or a \\\\wsl.localhost\\<distro>\\... path.")


def host_to_wsl(path: str, distribution: str | None = None) -> str:
    """Map a host path to the path seen inside WSL (own mapping, no ``wslpath``)."""
    p = str(path)
    m = _UNC_RE.match(p)
    if m:
        if distribution and distribution.casefold() != m.group(1).casefold():
            raise SettingsError(f"{p} belongs to another WSL distribution ({m.group(1)}).")
        return m.group(2).replace("\\", "/") or "/"
    m = re.match(r"^([A-Za-z]):[\\/]?(.*)$", p)
    if m:
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{m.group(1).lower()}/{rest}".rstrip("/") if rest else f"/mnt/{m.group(1).lower()}"
    if p.startswith("/"):
        return p
    raise SettingsError(f"{p} has no WSL equivalent (network shares are not mapped).")


def validate(settings: Settings) -> list[str]:
    """Problems that block applying settings (complements the structural check of ``from_json``)."""
    out: list[str] = []
    if len(settings.engines) > MAX_ENGINES:
        out.append(f"At most {MAX_ENGINES} engines.")
    seen: set[str] = set()
    for i, e in enumerate(settings.engines, 1):
        label = e.name or f"#{i}"
        if not e.name.strip():
            out.append(f"Engine {i}: the name is empty.")
        if not e.executable.strip():
            out.append(f"Engine {label}: the executable is empty.")
        for what, text in (("name", e.name), ("executable", e.executable), ("distribution", e.distribution or "")):
            if _CONTROL_RE.search(text):
                out.append(f"Engine {label}: the {what} contains control characters.")
        if e.id.casefold() in seen:
            out.append(f"Engine {label}: duplicate id {e.id!r}.")
        seen.add(e.id.casefold())
        if e.kind == "wsl" and e.executable.strip():
            try:
                wsl_target(e.executable, e.distribution)
            except SettingsError as err:
                out.append(f"Engine {label}: {err}")
    if sum(1 for e in settings.engines if e.default and e.enabled) > 1:
        out.append("Only one enabled engine can be the default.")
    if settings.parallelism < 1:
        out.append("Parallelism must be an integer >= 1.")
    if _CONTROL_RE.search(settings.outputDirectory + settings.python + settings.mr2Executable):
        out.append("Paths cannot contain control characters.")
    return out


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise SettingsError(message)


def from_json(data: Any) -> Settings:
    _require(isinstance(data, dict), "Settings must be a JSON object")
    _require(data.get("version") == 1, "Unsupported settings version (expected 1)")
    s = data.get("settings")
    _require(isinstance(s, dict), "Missing 'settings' object")
    out = Settings()
    if "language" in s:
        _require(s["language"] in ("pt-BR", "en"), "language must be 'pt-BR' or 'en'")
        out.language = s["language"]
    for key in ("outputDirectory", "python", "mr2Executable"):
        if key in s:
            _require(isinstance(s[key], str), f"{key} must be a string")
            setattr(out, key, s[key])
    if "parallelism" in s:
        p = s["parallelism"]
        _require(isinstance(p, int) and not isinstance(p, bool) and p >= 1, "parallelism must be a positive integer")
        out.parallelism = p
    if "hidePanelOnFocus" in s:
        _require(isinstance(s["hidePanelOnFocus"], bool), "hidePanelOnFocus must be a boolean")
        out.hidePanelOnFocus = s["hidePanelOnFocus"]
    if "confirmReplace" in s:
        _require(isinstance(s["confirmReplace"], bool), "confirmReplace must be a boolean")
        out.confirmReplace = s["confirmReplace"]
    if "confirmSave" in s:
        _require(isinstance(s["confirmSave"], bool), "confirmSave must be a boolean")
        out.confirmSave = s["confirmSave"]
    engines = s.get("engines", [])
    _require(isinstance(engines, list), "engines must be a list")
    _require(len(engines) <= MAX_ENGINES, f"At most {MAX_ENGINES} engines")
    ids: set[str] = set()
    for i, e in enumerate(engines):
        _require(isinstance(e, dict), f"engines[{i}] must be an object")
        eid = e.get("id")
        _require(isinstance(eid, str) and bool(_ID_RE.match(eid)),
                 f"engines[{i}].id must be 1-40 letters, digits, '_', '.' or '-'")
        _require(eid.casefold() not in ids, f"Duplicate engine id {eid!r}")
        ids.add(eid.casefold())
        name = e.get("name", eid)
        exe = e.get("executable", "")
        kind = e.get("kind", "native")
        _require(isinstance(name, str) and name.strip() != "", f"engines[{i}].name must be a non-empty string")
        _require(isinstance(exe, str), f"engines[{i}].executable must be a string")
        _require(kind in ("native", "wsl"), f"engines[{i}].kind must be 'native' or 'wsl'")
        for flag in ("enabled", "default"):
            _require(isinstance(e.get(flag, True), bool), f"engines[{i}].{flag} must be a boolean")
        dist = e.get("distribution")
        _require(dist is None or isinstance(dist, str), f"engines[{i}].distribution must be a string")
        out.engines.append(Engine(eid, name, exe, kind, e.get("enabled", True), e.get("default", False), dist))
    _require(sum(1 for e in out.engines if e.default and e.enabled) <= 1, "Only one enabled engine can be the default")
    for i, e in enumerate(out.engines):
        for what, text in (("name", e.name), ("executable", e.executable), ("distribution", e.distribution or "")):
            _require(not _CONTROL_RE.search(text), f"engines[{i}].{what} contains control characters")
        if e.kind == "wsl" and e.executable.strip():
            wsl_target(e.executable, e.distribution)  # raises SettingsError (A47)
    return out


def load(path: Path) -> Settings:
    """Load settings; a missing file yields defaults, an invalid one raises."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return Settings()
    except (OSError, UnicodeDecodeError) as e:  # unreadable, not UTF-8, a folder: defaults and a banner
        raise SettingsError(f"{path}: {e}") from None
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SettingsError(f"{path}: {e}") from None
    return from_json(data)


def save(settings: Settings, path: Path) -> None:
    path = Path(os.path.realpath(path))  # through a symbolic link, never replacing it
    from_json(settings.to_json())  # never write something we would refuse to read
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(settings.to_json(), fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
