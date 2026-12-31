"""Frozen entry point (PyInstaller needs a script, not ``-m``)."""

import io
import sys

# A windowed Windows build has no console: argparse and stray prints must not crash.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, io.StringIO())

from marlim3_ui.__main__ import main  # noqa: E402

sys.exit(main())
