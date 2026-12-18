"""Drafts of unsaved models: written now and then while a tab has unsaved edits, removed when it is saved,
discarded or closed, and offered back at the next start when the interface did not end normally."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from .jobs.common import path_key
from .jsondoc import write_atomic


@dataclass(frozen=True)
class Draft:
    path: Path  # the model the draft belongs to
    text: str
    saved: float  # when the draft was written (seconds since the epoch)


class Drafts:
    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def _file(self, path: Path) -> Path:
        return self.folder / (hashlib.sha1(path_key(Path(path)).encode("utf-8")).hexdigest()[:20] + ".json")

    def write(self, path: Path, text: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        data = {"path": str(path), "text": text, "saved": time.time()}
        write_atomic(self._file(path), json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def remove(self, path: Path) -> None:
        try:
            self._file(path).unlink()
        except OSError:
            pass

    def entries(self) -> list[Draft]:
        out = []
        for f in sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                out.append(Draft(Path(data["path"]), str(data["text"]), float(data.get("saved", 0))))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return out
