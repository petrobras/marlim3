"""Simulation runs: single case or batch, one or more engines.

Pipeline: plan (pre-checks, no side effects) → user confirms replacement →
start (queued; one slot per case × engine, bounded by the configured
parallelism) → revalidate, back up previous results, launch in place → outcome.

Protections kept from the full specification:

* the engine is started without a shell, with ``-i -d -o -p`` (+ ``-s INJETOR``);
* the input and its dependencies are hashed at planning time and re-checked
  just before launch; the engine runs on the model where it is (``-i`` the
  model, ``-p`` its folder, working directory the output folder), so it finds
  every side file as from the command line (``arquivoAP`` is read only from
  the input's folder); it writes only to the output folder, and the user's
  model is never modified;
* schema warnings never block the run; invalid JSON, missing dependencies
  and path collisions do;
* a run writes in place: before it, the files the previous run wrote there
  (its manifest's list, else the result patterns) go to the Recycle Bin (or
  are deleted where there is none), after confirmation; other files stay;
* failure evidence in output wins over exit code zero; a confirmed
  cancellation is "cancelled" and partial results are kept;
* non-terminal jobs found at start-up whose engine still runs (its pid and
  start time) keep their destination locked and can be stopped; the others
  end with what their folder says.

The package (``plan``, ``staging``, ``process``, ``history``, ``service``, ``common``) re-exports its
public names here, so ``from marlim3_ui.core.jobs import Job`` keeps working.
"""

from __future__ import annotations

from .common import IS_WINDOWS, STOP_GRACE_SECONDS, RunError, overlaps, path_key, sha256_file, write_json_atomic
from .history import Job, _Tail
from .plan import AP_DEFAULT, DEPENDENCY_KEYS, Dependency, PreparedCase, RunPlan, collect_dependencies, destination, \
    prepare_case, schema_warnings
from .process import EngineCheck, check_engine, check_wsl_engine, terminate, wsl_wrapper
from .service import JobService
from .staging import RESULT_RE, Inventory, inventory, rewrite_references

__all__ = [
    "AP_DEFAULT", "DEPENDENCY_KEYS", "IS_WINDOWS", "RESULT_RE", "STOP_GRACE_SECONDS", "Dependency", "EngineCheck",
    "Inventory", "Job", "JobService", "PreparedCase", "RunError", "RunPlan", "_Tail", "check_engine",
    "check_wsl_engine", "collect_dependencies", "destination", "inventory", "overlaps", "path_key",
    "prepare_case", "rewrite_references", "schema_warnings", "sha256_file", "terminate", "write_json_atomic",
    "wsl_wrapper",
]
