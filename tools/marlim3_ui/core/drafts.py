"""Drafts of unsaved models: written now and then while a tab has unsaved edits, removed when it is saved,
discarded or closed, and offered back at the next start when the interface did not end normally."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .jobs.common import path_key
from .jobs.process import process_start, same_process
from .jsondoc import write_atomic

KEEP_DAYS = 90  # a draft whose model doesn't come back is erased after this

logger = logging.getLogger("marlim3_ui.core.drafts")


@dataclass(frozen=True)
class Draft:
    path: Path  # the model the draft belongs to
    text: str
    saved: float  # when the draft was written (seconds since the epoch)
    file: Path  # the draft itself


class Drafts:
    """One session of the interface writes and removes only its own drafts; those other sessions left are read
    with ``left`` and erased with ``discard``."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.session = uuid.uuid4().hex[:8]
        self._started = process_start(os.getpid())

    def _file(self, path: Path) -> Path:
        key = hashlib.sha1(path_key(Path(path)).encode("utf-8")).hexdigest()[:20]
        return self.folder / f"{key}-{self.session}.json"

    def write(self, path: Path, text: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        data = {"path": str(path), "text": text, "saved": time.time(), "session": self.session,
                "pid": os.getpid(), "processStart": self._started}
        write_atomic(self._file(path), json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def remove(self, path: Path) -> None:
        """Erase this session's draft of the model at ``path``."""
        self._unlink(self._file(path))

    def discard(self, draft: Draft) -> None:
        self._unlink(draft.file)

    @staticmethod
    def _unlink(file: Path) -> None:
        try:
            file.unlink()
        except OSError:
            pass

    def entries(self) -> list[Draft]:
        """This session's drafts and those ``left``, oldest first."""
        return self._read(own=True)

    def left(self) -> list[Draft]:
        """The drafts of sessions that ended without removing them, oldest first: those of another window of
        the interface still running are its own."""
        return self._read(own=False)

    def _read(self, own: bool) -> list[Draft]:
        out = []
        try:
            files = sorted(self.folder.glob("*.json"))
        except OSError:
            files = []
        for f in files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                draft = Draft(Path(data["path"]), str(data["text"]), float(data.get("saved", 0)), f)
                pid, started = data.get("pid"), data.get("processStart")
                if data.get("session") == self.session:
                    if not own:
                        continue
                elif isinstance(pid, int) and pid != os.getpid() and same_process(pid, started):
                    continue
            except (OSError, ValueError, KeyError, TypeError) as e:
                logger.warning("draft %s can't be read: %s", f, e)
                continue
            out.append(draft)
        return sorted(out, key=lambda d: d.saved)

    def expired(self, draft: Draft) -> bool:
        return time.time() - draft.saved > KEEP_DAYS * 86400
