"""Marlim2 → Marlim3 and FLOWedit → Marlim3.

The conversion runs in the configured Python (>= 3.12, with the ``marlim3``
package installed separately) through the packaged adapter, in an owned
temporary folder. The result is validated, its file references are made
relative to the destination, and it is published without replacing the
source and without silent overwrites.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .jsondoc import parse
from .study import DEPENDENCY_KEYS

IS_WINDOWS = sys.platform.startswith("win")
MIN_PYTHON = (3, 12)


class ConversionError(RuntimeError):
    pass


class ConversionCancelled(ConversionError):
    pass


@dataclass
class ConversionResult:
    document: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    stderr: str = ""


def _hidden() -> dict[str, Any]:
    if sys.platform == "win32":  # IS_WINDOWS, spelled so type checkers know the Windows-only flags exist
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _group() -> dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def check_python(python: str, timeout: float = 30) -> tuple[int, int]:
    exe = (python or "").strip() or "python"
    try:
        proc = subprocess.run([exe, "-c", "import sys;print(sys.version_info[0], sys.version_info[1])"],
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, **_hidden())
    except (OSError, subprocess.SubprocessError) as e:
        raise ConversionError(f"Python not available ({exe}): {e}") from None
    m = re.match(r"(\d+) (\d+)", proc.stdout.strip())
    if proc.returncode != 0 or not m:
        raise ConversionError(f"Python not available ({exe}): {proc.stderr.strip() or proc.returncode}")
    version = (int(m.group(1)), int(m.group(2)))
    if version < MIN_PYTHON:
        raise ConversionError(f"The converters need Python >= 3.12; {exe} is {version[0]}.{version[1]}.")
    return version


def adapter_path() -> Path:
    from ..resources import RESOURCES

    return RESOURCES / "convert_adapter.py"


def run(request: dict[str, Any], python: str, cancel: threading.Event | None = None,
        timeout: float = 3600) -> ConversionResult:
    check_python(python)
    work = Path(tempfile.mkdtemp(prefix="marlim3-convert-"))
    response = work / "response.json"
    try:
        proc = subprocess.Popen(
            [(python or "python").strip(), str(adapter_path()), "--response", str(response)],
            cwd=str(work), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MARLIM3_SKIP_EXECUTABLE_RESOLUTION="1", MARLIM3_SKIP_BUILD="1",
                     PYTHONIOENCODING="utf-8"),
            **_group())
        out: dict[str, bytes] = {}

        def communicate() -> None:
            o, e = proc.communicate(json.dumps(request).encode("utf-8"))
            out["stdout"], out["stderr"] = o, e

        t = threading.Thread(target=communicate, daemon=True)
        t.start()
        waited = 0.0
        while t.is_alive():
            t.join(0.2)
            waited += 0.2
            if (cancel is not None and cancel.is_set()) or waited > timeout:
                _kill(proc)
                t.join(10)
                if cancel is not None and cancel.is_set():
                    raise ConversionCancelled("cancelled")
                raise ConversionError("The conversion timed out.")
        stderr = out.get("stderr", b"").decode("utf-8", "replace")
        if proc.returncode != 0 or not response.is_file():
            last = stderr.strip().splitlines()[-1] if stderr.strip() else f"exit code {proc.returncode}"
            raise ConversionError(f"{last}\n\n{stderr[-4000:]}" if stderr.strip() else last)
        try:
            payload = json.loads(response.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ConversionError(f"Invalid converter response: {e}") from None
        doc = payload.get("document") if isinstance(payload, dict) else None
        if not isinstance(doc, dict):
            raise ConversionError("The converter did not return a JSON object.")
        warns = [str(w) for w in payload.get("warnings", []) if isinstance(w, (str, int, float))]
        return ConversionResult(doc, warns, stderr)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _kill(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, **_hidden())
        else:
            import signal

            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def rebase(document: dict[str, Any], source_dir: Path, destination: Path) -> list[str]:
    """Relative file references are made relative to the destination folder."""
    notes: list[str] = []
    dest_dir = destination.parent

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if k in DEPENDENCY_KEYS and isinstance(v, str) and v.strip():
                    p = Path(v)
                    absolute = p if p.is_absolute() else (source_dir / p)
                    try:
                        node[k] = os.path.relpath(os.path.normpath(absolute), dest_dir).replace("\\", "/")
                    except ValueError:
                        node[k] = str(absolute)  # another volume: keep it absolute
                    if not absolute.exists():
                        notes.append(f"{k}: {absolute} not found")
                else:
                    visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(document)
    return notes


def document_text(document: dict[str, Any]) -> str:
    text = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if not parse(text).ok:
        raise ConversionError("The converted document is not valid JSON.")
    return text


def publish(text: str, destination: Path, source: Path, overwrite: bool) -> Path:
    destination = Path(destination)
    if os.path.normcase(os.path.abspath(destination)) == os.path.normcase(os.path.abspath(source)):
        raise ConversionError("The destination cannot be the source file.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and not overwrite:
        raise FileExistsError(str(destination))
    if not overwrite:
        with open(destination, "x", encoding="utf-8", newline="\n") as fh:  # never a silent overwrite
            fh.write(text)
        return destination
    destination = Path(os.path.realpath(destination))  # an existing link is written through, not replaced
    tmp = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, destination)
    return destination
