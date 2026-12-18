"""Shared by the job modules: path keys and overlap, hashes, atomic JSON writes, ``RunError``."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..jsondoc import match_mode

STOP_GRACE_SECONDS = 5.0
IS_WINDOWS = sys.platform.startswith("win")


class RunError(Exception):
    pass


def _now() -> str:
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def path_key(p: Path) -> str:
    s = os.path.normpath(os.path.abspath(p))
    return s.lower() if IS_WINDOWS else s


def overlaps(a: Path, b: Path) -> bool:
    x, y = path_key(a).rstrip(os.sep), path_key(b).rstrip(os.sep)
    return x == y or x.startswith(y + os.sep) or y.startswith(x + os.sep)


def write_json_atomic(path: Path, value: Any) -> None:
    path = Path(os.path.realpath(path))  # through a symbolic link, never replacing it
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        match_mode(tmp, path)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
