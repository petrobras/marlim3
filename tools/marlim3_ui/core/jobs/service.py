"""The job service: history, destination locks, the queue (bounded parallelism) and the running processes."""

from __future__ import annotations

from typing import IO

import codecs
import contextlib
import datetime as _dt
import json
import shutil
import logging
import os
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, TYPE_CHECKING

from ..i18n import tr
from ..case_model import flow_patterns
from ..results import (
    FLOW_PATTERNS, MANIFEST_FILE, PARTIAL_EXIT, RUN_LOG, TERMINAL, judge, manifest_template, output_base,
)
from ..settings import Engine, host_to_wsl, wsl_target
from .common import IS_WINDOWS, RunError, _now, overlaps, path_key, write_json_atomic
from .history import Job, _Tail
from .plan import RunPlan, destination, prepare_case
from .process import (EngineCheck, _group_kwargs, _wsl_base, check_engine, kill_pid, process_start, same_process,
                      stop_wsl, terminate, wsl_wrapper)
from .staging import clear_previous, inventory, listing, revalidate

if TYPE_CHECKING:
    from ..schema import SchemaIndex

logger = logging.getLogger("marlim3_ui.core.jobs")
HISTORY_RUNS = 500  # finished runs kept in the history; the results stay in their folders
LOG_HEAD_BYTES = 64 * 1024 * 1024  # stdout.log / stderr.log keep their first 64 MB, then only the tail


class JobService:
    """Owns job history, destination locks and the running processes."""

    def __init__(self, storage: Path, on_change: Callable[[Job], None] | None = None,
                 on_output: Callable[[Job, str, str], None] | None = None,
                 discard: Callable[[Path], bool] | None = None,
                 on_history: Callable[[str], None] | None = None):
        self.storage = Path(storage)
        self.discard = discard  # sends a previous run's file to the Recycle Bin (True), else it is deleted
        self.on_change = on_change or (lambda job: None)
        self.on_output = on_output or (lambda job, channel, text: None)
        self.on_history = on_history or (lambda error: None)  # the history can't be written ("" once it can again)
        self._unsaved: set[str] = set()  # jobs whose last state isn't in the history yet
        self.jobs: dict[str, Job] = {}
        self.parallelism = 1
        self._queue: list[tuple[str, RunPlan]] = []
        self._active: set[str] = set()
        self._wsl: dict[str, tuple[list[str], str, str]] = {}  # job id -> (wsl base, control, token)
        self._procs: dict[str, subprocess.Popen[Any]] = {}
        self._cancel: set[str] = set()
        self._tails: dict[str, dict[str, _Tail]] = {}
        self._lock = threading.RLock()
        self._stoppers: list[threading.Thread] = []  # threads stopping processes (joined on exit)
        self._sink_errors: dict[str, str] = {}  # job id -> why its log could not be written (disk full…)
        self._unconfirmed: set[str] = set()  # WSL jobs whose stop the wrapper could not confirm
        self._load_history()

    # ---- history

    def _job_dir(self, job_id: str) -> Path:
        return self.storage / "jobs" / job_id

    def _persist(self, job: Job) -> None:
        """Record ``job`` in the history. A history that can't be written (a full disk) never changes a run, its
        slot or its destination: it is said once, and what is missing is written with the next change."""
        with self._lock:
            missing = bool(self._unsaved)
            error = ""
            self._unsaved.add(job.id)
            for job_id in list(self._unsaved):
                known = self.jobs.get(job_id, job if job_id == job.id else None)
                try:
                    if known is not None:
                        write_json_atomic(self._job_dir(job_id) / "job.json", known.to_json())
                    self._unsaved.discard(job_id)
                except OSError as e:
                    error = str(e)
        if bool(error) != missing:
            if error:
                logger.warning("the run history can't be written: %s", error)
            try:
                self.on_history(error)
            except Exception:  # noqa: BLE001 - as in _changed
                logger.exception("history listener failed")

    def _changed(self, job: Job) -> None:
        """Tell the interface; its error must not stop the job's thread."""
        try:
            self.on_change(job)
        except Exception:  # noqa: BLE001 - see above
            logger.exception("job %s: change listener failed", job.id)

    def _load_history(self) -> None:
        root = self.storage / "jobs"
        if not root.is_dir():
            return
        folders = sorted(root.iterdir(), reverse=True)  # by their ids, the start of each run
        for d in folders:
            f = d / "job.json"
            try:
                job = Job.from_json(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError):
                continue
            if job.state not in TERMINAL:
                self._reconcile(job)
            if job.state in TERMINAL and not job.unreconciled and len(self.jobs) >= HISTORY_RUNS:
                with contextlib.suppress(OSError):  # only the record: the folder goes if it held nothing else
                    f.unlink()
                    d.rmdir()
                continue
            self.jobs[job.id] = job
        self.jobs = dict(reversed(self.jobs.items()))

    def _reconcile(self, job: Job) -> None:
        """A job an earlier session left unfinished (the interface closed or crashed; the engine goes on).
        Still running (its pid, started when the job's process did): its destination stays locked and Parar
        stops that process only. Gone: the job ends with what its folder says."""
        if job.state in ("running", "stopping") and job.pid and same_process(job.pid, job.processStart):
            job.unreconciled = True
            job.error = tr("status.earlierSession")
        elif job.state in ("queued", "preparing"):
            job.state, job.unreconciled, job.finishedAt = "cancelled", False, job.finishedAt or _now()
        else:
            folder = Path(job.output)
            failed, cases = judge(folder, [], [folder, Path(job.input)]) or (True, 0)  # nothing tells it completed
            job.state = "failed" if failed else "completed"
            job.failedCases = cases
            job.unreconciled = False
            job.error = tr("status.endedWhileClosed")
            job.finishedAt = job.finishedAt or _now()
        self._persist(job)

    def latest_for(self, input_file: Path, engine_id: str | None) -> Job | None:
        key = path_key(Path(input_file))
        found = [j for j in self._snapshot() if path_key(Path(j.input)) == key
                 and (engine_id is None or j.engine.get("id") == engine_id)]
        return max(found, key=lambda j: (j.startedAt or "", j.id)) if found else None

    def unreconciled(self) -> list[Job]:
        return [j for j in self._snapshot() if j.unreconciled]

    def _await_exit(self, job: Job, proc: subprocess.Popen[Any]) -> None:
        """A process that outlived a failed run: when it ends, the job fails and its destination is freed."""
        proc.wait()
        with self._lock:
            if self._procs.get(job.id) is proc:
                del self._procs[job.id]
        if job.state not in TERMINAL:
            self._update(job, state="failed", unreconciled=False, finishedAt=_now())
        self._schedule()

    def recover(self, job_id: str) -> None:
        """User confirmed the old process ended: release the destination.

        Does not kill anything and does not touch results.
        """
        with self._lock:
            job = self.jobs[job_id]
            job.unreconciled = False
            job.state = "failed" if job.state not in TERMINAL else job.state
            job.error = job.error or tr("status.unreconciled")
            self._persist(job)
        logger.info("job %s: recovered by the user (%s)", job_id, job.state)
        self._changed(job)

    def clear_finished(self) -> int:
        """Hide terminal jobs from the list; active and unreconciled jobs stay. Nothing is deleted."""
        n = 0
        with self._lock:
            for job in self.jobs.values():
                if job.state in TERMINAL and not job.unreconciled and not job.hidden:
                    job.hidden = True
                    n += 1
                    self._persist(job)
        return n

    def leftover_backups(self) -> list[Path]:
        """``previous-results`` folders earlier versions kept in the data folder (results are now replaced in
        place); the interface offers to remove them."""
        root = self.storage / "jobs"
        return sorted(p for p in root.glob("*/previous-results") if p.is_dir()) if root.is_dir() else []

    def remove_leftover_backups(self) -> int:
        found = self.leftover_backups()
        for p in found:
            shutil.rmtree(p, ignore_errors=True)
        return len(found)

    def forget_finished(self) -> int:
        """Erase finished runs from the history (their record and logs in the history folder). Active and
        unreconciled runs stay; the results in the output folders are never touched."""
        with self._lock:
            gone = [j for j in self.jobs.values() if j.state in TERMINAL and not j.unreconciled]
            for job in gone:
                del self.jobs[job.id]
        for job in gone:
            shutil.rmtree(self._job_dir(job.id), ignore_errors=True)
        return len(gone)

    def hide(self, job_id: str) -> bool:
        """Hide one finished job from the list (history kept). Active and unreconciled jobs stay."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job.state not in TERMINAL or job.unreconciled or job.hidden:
                return False
            job.hidden = True
            self._persist(job)
        return True

    def visible(self) -> list[Job]:
        return sorted((j for j in self._snapshot() if not j.hidden),
                      key=lambda j: (j.startedAt or "", j.id), reverse=True)

    def active_for(self, input_file: Path, engine_id: str | None = None) -> list[Job]:
        key = path_key(Path(input_file))
        return [j for j in self._snapshot() if j.state not in TERMINAL and path_key(Path(j.input)) == key
                and (engine_id is None or j.engine.get("id") == engine_id)]

    def active_inputs(self) -> set[str]:
        """``path_key`` of every input that has a job still queued or running."""
        return {path_key(Path(j.input)) for j in self._snapshot() if j.state not in TERMINAL}

    def tail(self, job_id: str, channel: str) -> str:
        t = self._tails.get(job_id, {}).get(channel)
        return t.get() if t else ""

    def snapshot(self) -> list[Job]:
        """The jobs, copied under the lock; safe to call from the GUI thread."""
        return self._snapshot()

    def _snapshot(self) -> list[Job]:
        """The jobs, copied under the lock (worker threads add and update them)."""
        with self._lock:
            return list(self.jobs.values())

    def _busy(self, output: Path) -> Job | None:
        with self._lock:  # plan() runs in a worker thread while start() adds jobs on the GUI thread
            jobs = list(self.jobs.values())
        for j in jobs:
            if (j.state not in TERMINAL or j.unreconciled) and overlaps(Path(j.output), output):
                return j
        return None

    # ---- plan

    def plan(self, input_file: Path, engine: Engine | None, output_setting: str, schema: SchemaIndex | None = None,
             engine_count: int = 1, check: EngineCheck | None = None, data: bytes | None = None) -> RunPlan:
        """What running ``input_file`` would do, and what keeps it from starting (``errors``); nothing is
        changed. ``data`` stands for the file's content (``prepare_case``)."""
        input_file = Path(input_file).resolve()
        check = check or check_engine(engine)
        output = (destination(input_file, engine.id, engine_count, output_setting) if engine
                  else output_base(input_file, output_setting))
        plan = RunPlan(None, engine, output, engine_version=check.version, input=input_file)
        if not check.ok:
            plan.errors.append(check.message)
        case, errors = prepare_case(input_file, schema, data)
        plan.errors.extend(errors)
        plan.case = case
        if case:
            plan.warnings = list(case.schema_warnings)
        busy = self._busy(output)
        if busy:
            plan.errors.append(tr("run.err.destBusy", path=output))
        # Collisions: output vs input, dependencies, engine, private storage.
        others: list[Path] = [input_file]
        if case:
            others += [d.source for d in case.dependencies]
        if engine and engine.executable and engine.kind == "native":
            others.append(Path(engine.executable))
        for other in others:
            if overlaps(output, other):
                plan.errors.append(tr("run.err.collision", output=output, other=other))
        if overlaps(output, self.storage):
            plan.errors.append(tr("run.err.collision", output=output, other=self.storage))
        inv = inventory(output)
        plan.errors.extend(inv.errors)
        plan.existing = inv
        other_model = self._other_model(output, input_file, output_setting)
        if other_model is not None:
            plan.errors.append(tr("run.err.destOther", path=output, model=other_model))
        return plan

    @staticmethod
    def _other_model(output: Path, input_file: Path, setting: str) -> Path | None:
        """The other model whose results ``output`` holds: in one folder for every model (an absolute setting),
        two may have the same name and the same folder name. A model that was moved is not another one."""
        if not Path((setting or "").strip()).expanduser().is_absolute():
            return None  # beside the model: a copied project brings the original's manifest along
        try:
            named = json.loads((output / MANIFEST_FILE).read_text(encoding="utf-8")).get("input")
            other = Path(named)
            return other if path_key(other) != path_key(input_file) and other.is_file() else None
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    # ---- start

    def start(self, plan: RunPlan, replace_confirmed: bool) -> Job:
        if not plan.ok or plan.case is None or plan.engine is None or plan.output is None:
            raise RunError("; ".join(plan.errors) or "Invalid plan")
        if plan.needs_confirmation and not replace_confirmed:
            raise RunError("Replacement of existing results was not confirmed.")
        case, engine, output = plan.case, plan.engine, plan.output
        with self._lock:
            if self._busy(output):
                raise RunError(tr("run.err.destBusy", path=output))
            job = Job(
                id=_dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8],
                input=str(case.input), output=str(output),
                engine={"id": engine.id, "name": engine.name, "kind": engine.kind, "executable": engine.executable,
                        "distribution": engine.distribution, "version": plan.engine_version},
                state="queued", startedAt=_now(), schemaWarnings=list(case.schema_warnings),
                logDirectory=str(output),
            )
            self.jobs[job.id] = job
            self._tails[job.id] = {"stdout": _Tail(), "stderr": _Tail()}
            self._persist(job)
            self._queue.append((job.id, plan))
        logger.info("job %s queued: %s with %s -> %s", job.id, job.input, engine.name, job.output)
        self._changed(job)
        self._schedule()
        return job

    def set_parallelism(self, count: int) -> None:
        """More slots start queued jobs at once, not when a running one ends."""
        with self._lock:
            self.parallelism = count
        self._schedule()

    def _schedule(self) -> None:
        """Start queued jobs while fewer than ``parallelism`` case × engine slots are busy."""
        started: list[tuple[Job, RunPlan]] = []
        with self._lock:
            while self._queue and len(self._active) < max(1, int(self.parallelism)):
                job_id, plan = self._queue.pop(0)
                job = self.jobs[job_id]
                if job.state != "queued":
                    continue
                self._active.add(job_id)
                job.state = "preparing"
                self._persist(job)
                started.append((job, plan))
        for job, plan in started:
            self._changed(job)
            threading.Thread(target=self._supervise, args=(job, plan), name=f"job-{job.id}", daemon=True).start()

    def _supervise(self, job: Job, plan: RunPlan) -> None:
        try:
            self._run(job, plan)
        finally:
            with self._lock:
                # The slot is freed whenever the supervisor ends. A process whose stop was not confirmed
                # keeps only its destination locked (unreconciled), never the queue.
                self._active.discard(job.id)
            self._schedule()

    def stop(self, job_id: str) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job.state in TERMINAL:
                return
            self._cancel.add(job_id)
            queued = job.state == "queued"
            if queued:
                self._queue = [(i, p) for i, p in self._queue if i != job_id]
                job.state, job.finishedAt = "cancelled", _now()
            else:
                job.state = "stopping"
            proc = self._procs.get(job_id)
            earlier = proc is None and not queued and job.id not in self._active  # no supervisor: an earlier session's
            self._persist(job)
        logger.info("job %s: stop requested (%s)", job_id, job.state)
        self._changed(job)
        if earlier:
            t = threading.Thread(target=self._stop_earlier, args=(job,), daemon=True)
            with self._lock:
                self._stoppers.append(t)
            t.start()
            return
        if proc is not None:
            t = threading.Thread(target=self._terminate_job, args=(job_id, proc), daemon=True)
            with self._lock:
                self._stoppers.append(t)
            t.start()

    def _stop_earlier(self, job: Job) -> None:
        """Parar on a job an earlier session left: signal only its process (still the one it started), then
        end the job and free its destination."""
        if job.pid and same_process(job.pid, job.processStart):
            wsl = _wsl_from_args(job.args)
            if wsl is not None:
                try:
                    subprocess.run(wsl[0] + ["bash", wsl_wrapper(wsl[0]), "--stop", wsl[1], wsl[2]],
                                   capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
                except (OSError, subprocess.SubprocessError):
                    pass
            kill_pid(job.pid)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and same_process(job.pid, job.processStart):
                time.sleep(0.2)
            if same_process(job.pid, job.processStart):
                self._update(job, state="stopping", unreconciled=True, error=tr("run.err.stopUnconfirmed"))
                return
        self._update(job, state="cancelled", unreconciled=False, finishedAt=_now())
        self._schedule()

    def stop_all(self, wait: float | None = None) -> None:
        """Stop every running job; with ``wait`` (seconds), block until their processes are stopped.

        On exit the interpreter kills daemon threads: waiting here lets the
        SIGTERM / taskkill / WSL --stop (and the SIGKILL after the grace) be sent.
        """
        with self._lock:
            running = [j.id for j in self.jobs.values() if j.state not in TERMINAL]
        for job_id in running:
            self.stop(job_id)
        if wait is None:
            return
        deadline = time.monotonic() + wait
        with self._lock:
            stoppers = list(self._stoppers)
        for t in stoppers:
            t.join(max(0.0, deadline - time.monotonic()))

    def _terminate_job(self, job_id: str, proc: subprocess.Popen[Any]) -> None:
        wsl = self._wsl.get(job_id)
        if wsl is None:
            terminate(proc)
        elif not stop_wsl(*wsl, proc):
            with self._lock:
                self._unconfirmed.add(job_id)  # the Linux engine may outlive wsl.exe: said, not "cancelled"

    # ---- worker

    def _update(self, job: Job, **changes: Any) -> None:
        if "state" in changes and changes["state"] != job.state:
            details = ", ".join(f"{k}={changes[k]}" for k in ("pid", "exitCode", "signal", "error") if changes.get(k))
            logger.info("job %s: %s -> %s%s", job.id, job.state, changes["state"], f" ({details})" if details else "")
        with self._lock:
            for k, v in changes.items():
                setattr(job, k, v)
            self._persist(job)
        self._changed(job)

    def _pump(self, job: Job, stream: IO[bytes], channel: str, sink: IO[bytes]) -> None:
        """Copy the engine's output to its log and the in-memory tail. The pipe is always drained: a log
        that cannot be written (a full disk) or a listener that fails must never leave the engine blocked
        on its next write, and the run "running" forever."""
        tail = self._tails[job.id][channel]
        # Incremental: a character split between two reads is decoded whole (no "Simula��o").
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        written, writing = 0, True
        for raw in iter(lambda: stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536), b""):
            if writing:
                try:
                    if written + len(raw) > LOG_HEAD_BYTES:  # a huge log: its head here, its tail at the end
                        sink.write(f"\n[… {channel}: more than {LOG_HEAD_BYTES // 2**20} MB; the end follows …]\n"
                                   .encode())
                        writing = False
                    else:
                        sink.write(raw)
                        sink.flush()
                        written += len(raw)
                except OSError as e:
                    writing = False
                    with self._lock:
                        self._sink_errors.setdefault(job.id, str(e))
            text = decoder.decode(raw)
            if text:
                tail.add(text)
                self._tell(job, channel, text)
        rest = decoder.decode(b"", final=True)
        if rest:
            tail.add(rest)
            self._tell(job, channel, rest)
        if written >= LOG_HEAD_BYTES or (not writing and job.id not in self._sink_errors):
            try:
                sink.write(tail.get().encode("utf-8", "replace"))
                sink.flush()
            except OSError:
                pass

    def _tell(self, job: Job, channel: str, text: str) -> None:
        try:
            self.on_output(job, channel, text)
        except Exception:  # noqa: BLE001 - a listener's error must not stop the draining
            logger.exception("job %s: output listener failed", job.id)

    def _run(self, job: Job, plan: RunPlan) -> None:
        case, engine, output = plan.case, plan.engine, plan.output
        texts: list[str] = []
        try:
            revalidate(plan)
            if case is None or engine is None or output is None:  # revalidate() rejects incomplete plans
                raise RunError("Invalid plan")
            # Run where the model is, as from the command line: the engine resolves its side files
            # (PVT tables, arquivoAP, snapshots …) from the input's folder, some of them (arquivoAP)
            # only from there. The files were checked unchanged just above; the engine writes to -d.
            staged, deps_dir = case.input, case.input.parent
            # Last point where a cancel needs no clean-up. After the clearing, a
            # cancel is applied to the process right after it is spawned.
            with self._lock:
                if job.id in self._cancel:
                    raise _Cancelled()
            output.mkdir(parents=True, exist_ok=True)
            if plan.existing and plan.existing.files:  # in place: only what the previous run wrote goes
                clear_previous(output, plan.existing.names, self.discard)
            before = listing(output)
            if engine.kind == "wsl":
                dist, linux_exe = wsl_target(engine.executable, engine.distribution)

                def conv(p: Path) -> str:
                    return host_to_wsl(str(p), dist)
                engine_args = [linux_exe, "-i", conv(staged), "-d", conv(output) + "/",
                               "-o", conv(output / "simulacao.log"), "-p", conv(deps_dir) + "/"]
            else:
                engine_args = [engine.executable, "-i", str(staged), "-d", str(output) + os.sep,
                               "-o", str(output / "simulacao.log"), "-p", str(deps_dir) + os.sep]
            if case.system:
                engine_args += ["-s", case.system]
            args = engine_args
            if engine.kind == "wsl":
                base = _wsl_base(dist)
                token = uuid.uuid4().hex
                control = self._job_dir(job.id) / "wsl-control"
                self._wsl[job.id] = (base, conv(control), token)
                args = base + ["bash", wsl_wrapper(base), "--run", conv(output), conv(control), token] + engine_args
            job.args = args
            manifest = manifest_template({
                "version": plan.engine_version, "jobId": job.id, "input": str(case.input),
                "inputHash": case.input_hash, "engine": job.engine, "args": args, "cwd": str(output),
                "dependencies": [{"pointer": d.pointer, "source": str(d.source), "digest": d.digest}
                                 for d in case.dependencies],
                "schemaWarnings": case.schema_warnings,
                "startedAt": job.startedAt, "state": "running", FLOW_PATTERNS: flow_patterns(case.text),
            })
            write_json_atomic(output / MANIFEST_FILE, manifest)
            with open(output / "stdout.log", "wb") as out_f, open(output / "stderr.log", "wb") as err_f:
                try:
                    proc = subprocess.Popen(
                        args, cwd=str(output), stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_group_kwargs(),
                    )
                except OSError as e:
                    raise RunError(tr("run.err.process", error=e)) from None
                with self._lock:
                    self._procs[job.id] = proc
                    cancelled_early = job.id in self._cancel
                self._update(job, state="stopping" if cancelled_early else "running", pid=proc.pid, args=args,
                             processStart=process_start(proc.pid))
                if cancelled_early:
                    threading.Thread(target=self._terminate_job, args=(job.id, proc), daemon=True).start()
                pumps = [
                    threading.Thread(target=self._pump, args=(job, proc.stdout, "stdout", out_f), daemon=True),
                    threading.Thread(target=self._pump, args=(job, proc.stderr, "stderr", err_f), daemon=True),
                ]
                for t in pumps:
                    t.start()
                code = proc.wait()
                for t in pumps:
                    t.join(timeout=2)
                if any(t.is_alive() for t in pumps):
                    # a child the engine left holds the pipes open: its group goes too, then the pumps end
                    # (the log files close only after them)
                    _kill_leftovers(proc)
                    for t in pumps:
                        t.join(timeout=30)
            with self._lock:
                self._procs.pop(job.id, None)
                cancelled = job.id in self._cancel
            sig = None
            if not IS_WINDOWS and code < 0:
                try:
                    sig = signal.Signals(-code).name
                except ValueError:
                    sig = str(-code)
            texts = [self.tail(job.id, "stdout"), self.tail(job.id, "stderr")]
            failed, cases = judge(output, texts, [output, case.input], (RUN_LOG,)) or (False, 0)
            with self._lock:
                sink_error = self._sink_errors.pop(job.id, None)
            if cancelled:
                with self._lock:
                    unconfirmed = job.id in self._unconfirmed
                    self._unconfirmed.discard(job.id)
                state, error = "cancelled", tr("run.err.stopUnconfirmed") if unconfirmed else None
            elif sig:
                state, error = "failed", tr("run.err.signal", signal=sig)
            elif code not in (0, PARTIAL_EXIT) or code and not cases:
                state, error = "failed", tr("run.err.exit", code=code)
            elif sink_error:
                state, error = "failed", tr("run.err.output", error=sink_error)
            elif failed:
                state, error = "failed", tr("run.err.evidence")
            else:
                state, error = "completed", None
            finished = _now()
            after = listing(output)
            outputs = sorted({n for n, v in after.items() if before.get(n) != v} | {"stdout.log", "stderr.log"})
            manifest.update(state=state, exitCode=code if code >= 0 else None, signal=sig, error=error,
                            finishedAt=finished, outputs=outputs, failedCases=cases)
            write_json_atomic(output / MANIFEST_FILE, manifest)
            self._update(job, state=state, error=error, exitCode=code if code >= 0 else None,
                         signal=sig, finishedAt=finished, failedCases=cases if state == "completed" else 0)
        except _Cancelled:
            self._update(job, state="cancelled", finishedAt=_now())
        except Exception as e:  # noqa: BLE001 - any failure must end the job, never leave it "running"
            if not isinstance(e, (RunError, OSError)):
                logger.exception("job %s: unexpected error", job.id)
            with self._lock:
                orphan = self._procs.pop(job.id, None)
            if orphan is not None and orphan.poll() is None:
                # The process outlived its supervisor: stop it before releasing the destination.
                self._terminate_job(job.id, orphan)
                if orphan.poll() is None:
                    with self._lock:
                        self._procs[job.id] = orphan  # a later Parar can still reach it
                    self._update(job, state="stopping", unreconciled=True, error=tr("run.err.stopUnconfirmed"))
                    threading.Thread(target=self._await_exit, args=(job, orphan), daemon=True).start()
                    return
            error = str(e) if isinstance(e, (RunError, OSError)) else f"{type(e).__name__}: {e}"
            self._update(job, state="failed", error=error, finishedAt=_now())


def _kill_leftovers(proc: subprocess.Popen[Any]) -> None:
    """Processes of an ended engine's group (or tree) that still hold its output pipes."""
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def _wsl_from_args(args: list[str]) -> tuple[list[str], str, str] | None:
    """``(wsl base, control, token)`` of a WSL run, read back from its recorded command line."""
    if "--run" not in args or "bash" not in args:
        return None
    i = args.index("--run")
    if i + 3 >= len(args):
        return None
    return args[:args.index("bash")], args[i + 2], args[i + 3]


class _Cancelled(Exception):
    pass
