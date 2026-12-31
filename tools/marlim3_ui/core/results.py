"""Result folders: destination rule, DAT discovery and status.

Partial results are never mistaken for success: without a manifest that
confirms completion, DAT files only mean "results exist, completion not
confirmed". Failure evidence in logs wins over a "completed" manifest.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import run_log
from .dat import read_header

MANIFEST_FILE = ".marlim3-manifest.json"
FLOW_PATTERNS = "flowPatterns"  # in the manifest: what chose the flow patterns (``flow_patterns``)
RUN_LOG = "simulacao.log"
LOG_FILES = (RUN_LOG, "stdout.log", "stderr.log")
EVENT_LOGS = ("LogEvento.dat", "EventosExternos.dat")  # the engine's event logs, offered with the .log files
EVENT_LOG = "LogEvento.dat"
_DURATION = re.compile(r"DURACAO\s+([-+]?\d+(?:[.,]\d*)?(?:[eE][-+]?\d+)?)\s*segundos", re.IGNORECASE)
LOG_TAIL_BYTES = 256 * 1024


def event_duration(folder: Path | str) -> float | None:
    """The run's duration in seconds as the engine wrote it in ``LogEvento.dat`` (``DURACAO  12 segundos``)."""
    try:
        with open(Path(folder) / EVENT_LOG, "rb") as f:
            head = f.read(8192).decode("latin-1")
    except OSError:
        return None
    m = _DURATION.search(head)
    if m is None:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


_MAX_SCAN_ENTRIES = 20_000
PARTIAL_EXIT = 5  # the engine's exit code when the run went on without a case or a branch that failed

JOB_STATES = ("queued", "preparing", "running", "stopping", "completed", "failed", "cancelled")
TERMINAL = ("completed", "failed", "cancelled")

DAT_RE = re.compile(r"^(?:Tramo\d+-R-\d+-)?(TENDP|TENDG|PERFISP|PERFISG|resumoPermanente|tabelaGenericaAP|relacaoAP)"
                    r"(?:-.*)?\.dat$", re.IGNORECASE)

FAILURE_RES = (
    re.compile(r"\bFALHA\b", re.IGNORECASE),
    re.compile(r"\bFATAL\b", re.IGNORECASE),
    re.compile(r"[\"']?\b(?:status|state)\b[\"']?\s*[:=]\s*[\"']?\s*(?:failed|failure|falha)\b", re.IGNORECASE),
    re.compile(r"[\"']?\bsuccess\b[\"']?\s*[:=]\s*[\"']?\s*false\b", re.IGNORECASE),
)

# A parametric (AP / VFP) case or a network that did not converge: the run goes on and its other cases are
# valid (Num4Main.cpp: "falha no caso"; networks: "Falha na Convergencia").
CASE_FAILURE_RES = (
    re.compile(r"falha\s+no\s+caso[^\n]*", re.IGNORECASE),
    re.compile(r"Falha na Convergencia[^\n]*"),  # exactly as a network solution prints it (Num4Main.cpp)
)

#: state → (icon, colour role, i18n key). Colour is never the only signal: the icon (a semantic
#: name of ``ui/icons.py``) and the text always go with it.
DISPLAY: dict[str, tuple[str, str, str]] = {
    "queued": ("queued", "warning", "status.queued"),
    "preparing": ("preparing", "info", "status.preparing"),
    "running": ("running", "info", "status.running"),
    "stopping": ("stopping", "warning", "status.stopping"),
    "failed": ("failed", "error", "status.failed"),
    "completed": ("completed", "success", "status.completed"),
    "partial": ("completed", "warning", "status.partial"),  # completed, some cases failed
    "cancelled": ("cancelled", "warning", "status.cancelled"),
    "absent": ("absent", "neutral", "status.absent"),
    "empty": ("empty", "neutral", "status.empty"),
    "results": ("results-only", "warning", "status.results"),
    "pending": ("pending", "neutral", "status.pending"),
    "unreconciled": ("unreconciled", "warning", "status.unreconciled"),
}


def is_terminal(state: str) -> bool:
    return state in TERMINAL


def is_active(state: str) -> bool:
    return state in JOB_STATES and state not in TERMINAL


def classify_dat(name: str) -> tuple[str, str] | None:
    """``(kind, line)`` for a recognised DAT file name, else ``None``."""
    m = DAT_RE.match(name)
    if not m:
        return None
    prefix = m.group(1).upper()
    if prefix.startswith("TEND"):
        return "trend", "production" if prefix.endswith("P") else "service"
    if prefix.startswith("PERFIS"):
        return "profile", "production" if prefix.endswith("P") else "service"
    if prefix in ("TABELAGENERICAAP", "RELACAOAP"):
        return "parametric", "unknown"
    return "summary", "unknown"


def failure_evidence(text: str | None) -> bool:
    return bool(text) and any(r.search(text) for r in FAILURE_RES if text)


def failed_cases(text: str | None) -> int:
    """Cases (parametric) or network solutions that failed while the run went on."""
    return sum(len(r.findall(text)) for r in CASE_FAILURE_RES) if text else 0


def _without_paths(text: str, paths: list[Path]) -> str:
    """``text`` without the names of ``paths``, which may say "falha" themselves (``bomba com falha.mr3``). The
    engine writes them its own way: other slashes, another drive (WSL), or from its folder."""
    names = []
    for p in {*paths, *(p.parent for p in paths)}:  # the other files of the model's folder too
        parts = [x for x in re.split(r"[\\/]+", str(p)) if x and not x.endswith(":")]
        if parts:
            names.append(r"[\\/]+" + r"[\\/]+".join(map(re.escape, parts)))
            if "." in parts[-1]:
                names.append(re.escape(parts[-1]))
                stem = parts[-1].rpartition(".")[0]  # the folder of its results; "falha" alone may be a message
                names.append(re.escape(stem) + ("" if len(re.findall(r"\w+", stem)) > 1 else r"(?=[\\/])"))
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(name, "", text, flags=re.IGNORECASE)
    return text


def judge(folder: Path, texts: list[str], paths: list[Path],
          names: tuple[str, ...] = LOG_FILES) -> tuple[bool, int] | None:
    """``(failed, failed_cases)`` of the run that wrote in ``folder``, from its logs (the files ``names``) and
    ``texts``, what it printed; None when they are all empty. The engine exits 0 even after a fatal error, so the
    logs decide: ``simulacao.log`` says so itself, the others are searched for a failure without the names of
    ``paths`` (the model, the folder). A case that failed (``falha no caso``) fails that case only, not the run."""
    texts = [t for t in texts if t]
    verdict = None
    count = partial = 0
    for name in names:
        try:
            if not (folder / name).is_file():
                continue
            tail = read_tail(folder / name)
        except OSError:
            continue
        log = run_log.read(folder / name) if name == RUN_LOG else None
        if log is not None:
            verdict = log.failed
            partial = int(log.partial)
            count += failed_cases(tail)
        elif tail:
            texts.append(tail)
    if verdict is None and not any(t.strip() for t in texts):
        return None
    count += sum(failed_cases(t) for t in texts)
    for r in CASE_FAILURE_RES:
        texts = [r.sub("", t) for t in texts]
    failed = any(failure_evidence(_without_paths(t, paths)) for t in texts)
    if verdict and not count:  # it says "falha" for the whole run when only a case failed
        failed = True
    return failed, max(count, partial)


def output_base(input_file: Path, setting: str | None) -> Path:
    """The folder of the case, never one that another model writes in: ``<case>`` beside the model; with a
    relative path configured, ``<path>/<case>`` from the model's folder; with an absolute one, the model's folder
    name comes between them (``D:/results/wells/case``), as many folders hold a ``model.mr3``."""
    input_file = Path(input_file).resolve()
    folder, case = input_file.parent, input_file.stem
    p = Path((setting or "").strip()).expanduser()
    if p.is_absolute():
        return p.resolve() / folder.name / case  # no name for the model of a drive's root: ``<path>/<case>``
    return (folder / p).resolve() / case


def read_tail(path: Path, limit: int = LOG_TAIL_BYTES) -> str:
    with open(path, "rb") as fh:
        try:
            fh.seek(-limit, os.SEEK_END)
        except OSError:
            fh.seek(0)
        data = fh.read()
    return data.decode("utf-8", errors="replace")


@dataclass
class FolderInspection:
    folder: Path
    exists: bool = False
    dat_files: list[Path] = field(default_factory=list)
    manifest: dict[str, Any] | None = None
    log_failure: bool = False
    failed_cases: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def dat_folders(self) -> list[Path]:
        """Real folders that hold recognised DAT files (each one is a case)."""
        seen: dict[Path, None] = {}
        for f in self.dat_files:
            seen.setdefault(f.parent, None)
        return list(seen)


def find_dat_files(root: Path) -> tuple[list[Path], list[str]]:
    """Recursive discovery through real directories (links are not followed)."""
    found: list[Path] = []
    errors: list[str] = []
    stack = [root]
    budget = _MAX_SCAN_ENTRIES
    while stack and budget > 0:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            errors.append(f"{d}: {e.strerror or e}")
            continue
        subdirs = []
        for entry in entries:
            budget -= 1
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    subdirs.append(Path(entry.path))
                elif entry.is_file() and classify_dat(entry.name):
                    found.append(Path(entry.path))
            except OSError:
                continue
        stack.extend(reversed(subdirs))
    return found, errors


def inspect_folder(folder: Path) -> FolderInspection:
    result = FolderInspection(Path(folder))
    try:
        if not result.folder.is_dir():
            return result
    except OSError as e:
        result.errors.append(str(e))
        return result
    result.exists = True
    result.dat_files, result.errors = find_dat_files(result.folder)
    manifest_path = result.folder / MANIFEST_FILE
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            result.manifest = data if isinstance(data, dict) else None
            if result.manifest is None:
                result.errors.append(f"{manifest_path}: not an object")
        except (OSError, ValueError) as e:
            result.errors.append(f"{manifest_path}: {e}")
            result.manifest = {"state": "failed", "error": "unreadable manifest"}
    model = (result.manifest or {}).get("input")
    paths = [result.folder, *([Path(model)] if isinstance(model, str) and model else [])]
    result.log_failure, result.failed_cases = judge(result.folder, [], paths) or (False, 0)
    return result


def derive_status(inspection: FolderInspection, active_state: str | None = None) -> str:
    """Status of a case/engine destination. An active job wins over history."""
    if active_state and is_active(active_state):
        return active_state
    if not inspection.exists:
        return "absent"
    m = inspection.manifest
    if m is not None:
        state = m.get("state")
        if state == "cancelled":
            return "cancelled"
        exit_code = m.get("exitCode")
        nonzero = isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code not in (0, PARTIAL_EXIT)
        if state in ("failed", "failure") or nonzero or m.get("signal"):
            return "failed"
        if inspection.log_failure:
            return "failed"
        if state == "completed":
            cases = m.get("failedCases")
            return "partial" if (isinstance(cases, int) and cases > 0) or inspection.failed_cases else "completed"
    elif inspection.log_failure:
        return "failed"
    return "results" if inspection.dat_files else "empty"


def manifest_template(job: dict[str, Any]) -> dict[str, Any]:
    keys = ("version", "jobId", "input", "inputHash", "engine", "args", "cwd", "dependencies",
            "pathRewrites", "schemaWarnings", "startedAt", "finishedAt", "state", "exitCode",
            "signal", "error", "outputs", "failedCases", FLOW_PATTERNS)
    lists = {"args", "dependencies", "pathRewrites", "schemaWarnings", "outputs"}
    out: dict[str, Any] = {"format": 1}
    for k in keys:
        v = job.get(k)
        if k in lists:
            out[k] = list(v) if isinstance(v, (list, tuple)) else []
        else:
            out[k] = v
    return out


def input_model(folder: Path) -> Path | None:
    """The model (.mr3/.json) whose run wrote ``folder``: the run's manifest, else ``<folder>.mr3`` beside
    it, else the input file named in a DAT header. None when none of them exists."""
    folder = Path(folder)
    try:
        manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = None
    source = manifest.get("input") if isinstance(manifest, dict) else None
    if isinstance(source, str) and Path(source).is_file():
        return Path(source)
    for suffix in (".mr3", ".json"):
        beside = folder.parent / (folder.name + suffix)
        if beside.is_file():
            return beside
    for f in sorted(folder.glob("*.dat"))[:20]:
        named = read_header(f).metadata.input_path if classify_dat(f.name) else None
        if named and Path(named).is_file():
            return Path(named)
    return None
