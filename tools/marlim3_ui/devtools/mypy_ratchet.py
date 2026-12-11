"""Type-check ratchet for the parts of the desktop interface that are not yet clean under mypy.

``core/`` and ``app/`` are checked with ``mypy --strict`` and must stay at zero. The widgets (``ui/``,
the gallery, these dev tools) still have errors, mostly mixins that reach into the widget they are mixed
into: this check fails when their count grows, and asks for the baseline to be lowered when it shrinks.

    PYTHONPATH=.. python -m marlim3_ui.devtools.mypy_ratchet   (from tools/marlim3_ui, configuration in its pyproject.toml)
"""

from __future__ import annotations

import re
import subprocess
import sys

BASELINE = 193  # errors of ``mypy -p marlim3_ui`` (default mode); lower it as they are fixed, never raise it
ERROR = re.compile(r"^(?P<path>[^:]+):\d+: error: .*\[(?P<code>[a-z-]+)\]$")


def count(output: str) -> tuple[int, dict[str, int]]:
    """The number of errors in mypy's ``output``, and how many of each error code."""
    codes: dict[str, int] = {}
    for line in output.splitlines():
        m = ERROR.match(line)
        if m:
            codes[m["code"]] = codes.get(m["code"], 0) + 1
    return sum(codes.values()), codes


def main() -> int:
    run = subprocess.run([sys.executable, "-m", "mypy", "-p", "marlim3_ui"], capture_output=True, text=True)
    if run.returncode not in (0, 1) or "errors prevented further checking" in run.stdout:
        print(run.stdout + run.stderr)
        return 2
    total, codes = count(run.stdout)
    summary = ", ".join(f"{c} {n}" for c, n in sorted(codes.items(), key=lambda kv: -kv[1]))
    print(f"mypy: {total} errors (baseline {BASELINE}){': ' + summary if summary else ''}")
    if total > BASELINE:
        print(run.stdout)
        print(f"{total - BASELINE} new type errors: fix them (the list above) rather than raising the baseline.")
        return 1
    if total < BASELINE:
        print(f"{BASELINE - total} fewer than the baseline: lower BASELINE in {__file__} to {total}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
