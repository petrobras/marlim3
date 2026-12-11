"""Message catalogue shared by core and UI (PT-BR default, EN).

The texts live in ``resources/i18n/<language>.json``, one flat ``key → text`` object per
language, sorted by key. Model keys, units and file content are never translated: only
interface text lives here. Keys missing from a language fall back to PT-BR, then to the key.
``{name}`` placeholders are filled by ``tr(key, name=…)``.

The interface listens for language changes as Qt events (``QEvent.LanguageChange``, see
``ui/retranslate.py``); this module only keeps the catalogues and the current language.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

LANGUAGES = ("pt-BR", "en")
DEFAULT = "pt-BR"
CATALOGUE_DIR = Path(__file__).resolve().parents[1] / "resources" / "i18n"

_state = {"language": DEFAULT}  # the one setting of this module (core has no application object)


@cache
def catalogue(language_code: str) -> dict[str, str]:
    """The texts of ``language_code`` (read once; treat as read-only)."""
    if language_code not in LANGUAGES:
        raise KeyError(language_code)
    path = CATALOGUE_DIR / f"{language_code}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise ValueError(f"{path}: expected an object of strings")
    return data


def set_language(language_code: str) -> None:
    _state["language"] = language_code if language_code in LANGUAGES else DEFAULT


def language() -> str:
    return _state["language"]


def tr(msg_id: str, /, **params: object) -> str:
    text = catalogue(language()).get(msg_id) or catalogue(DEFAULT).get(msg_id) or msg_id
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def keys(language_code: str) -> set[str]:
    return set(catalogue(language_code))
