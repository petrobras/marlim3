"""Marlim3 UI adapter for the input converters of the ``marlim3`` Python package.

Run by the *configured* Python (>= 3.12, with ``marlim3`` installed):

    python convert_adapter.py --response <file>   < request.json

The request (stdin) is a finite JSON object; the result is written to the
response file (created exclusively). Package output goes to stderr so stdout
stays clean. All temporary work happens in an owned folder in the current
directory, removed at the end, and the source file is never handed to code
that may rewrite it.
"""

import argparse
import contextlib
import json
import os
import shutil
import sys
import tempfile
import traceback
import uuid
import warnings
from pathlib import Path


def convert(request, work):
    source = Path(request["source"]).resolve(strict=True)
    if not source.is_file():
        raise ValueError("The conversion source is not a file.")
    kind = request.get("kind")
    if kind == "mr2":
        from marlim3._conversores._conversor_mr2._converter import converter_mr2_para_json
        from marlim3._conversores._conversor_mr2._mr2_reader import Mr2Reader

        needs_run = not Mr2Reader(str(source)).possui_resultados
        if needs_run and not request.get("allowMr2Run"):
            raise PermissionError("The MR2 file has no embedded results: running MR2 needs explicit permission.")
        exe = request.get("mr2Executable") or None
        if needs_run and not exe:
            raise ValueError("Configure the legacy MR2 executable before converting this file.")
        copy = work / source.name  # the legacy simulator rewrites its input
        shutil.copy2(source, copy)
        return converter_mr2_para_json(str(copy), pvt_path=request.get("pvt") or None,
                                       mr2_binary_path=exe if needs_run else None, simula_mr2=False)
    if kind == "flowedit":
        from marlim3._conversores._conversor_flowedit.conversor._converter import converter_flowedit_para_json

        model = request.get("fluidModel") or None
        if model not in (None, "blackoil", "tab", "compositional"):
            raise ValueError("The FLOWedit fluid model must be blackoil, tab or compositional.")
        if model in ("tab", "compositional") and not request.get("pvt"):
            raise ValueError("This fluid model needs a PVT/CTM file.")
        return converter_flowedit_para_json(
            str(source), json_template_dict=request.get("template"), fluid_model=model,
            fluid_model_path=request.get("pvt") or None, keep_flowedit_xy=bool(request.get("keepXY", True)),
            write_log=False)
    raise ValueError(f"Unsupported conversion kind: {kind!r}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--response", required=True)
    args = parser.parse_args()
    response = Path(args.response).resolve()
    work = Path.cwd() / f".conversion-work-{uuid.uuid4().hex}"
    try:
        if sys.version_info < (3, 12):  # noqa: UP036 - runs under the converters' Python, which may be older
            raise RuntimeError(f"The converters need Python >= 3.12 (found {sys.version.split()[0]}).")
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("Expected a JSON object request.")
        os.environ["MARLIM3_SKIP_EXECUTABLE_RESOLUTION"] = "1"  # never download/build the engine
        os.environ["MARLIM3_SKIP_BUILD"] = "1"
        work.mkdir()
        tempfile.tempdir = str(work)
        with warnings.catch_warnings(record=True) as captured, contextlib.redirect_stdout(sys.stderr):
            warnings.simplefilter("always")
            document = convert(request, work)
        if not isinstance(document, dict):
            raise TypeError("The converter did not return a JSON object.")
        if request.get("pvt") and isinstance(document.get("configuracaoInicial"), dict) \
                and "pvtsimArq" in document["configuracaoInicial"]:
            document["configuracaoInicial"]["pvtsimArq"] = str(Path(request["pvt"]).resolve(strict=True))
        with response.open("x", encoding="utf-8") as fh:
            json.dump({"document": document, "warnings": [str(w.message) for w in captured]},
                      fh, ensure_ascii=False, allow_nan=False)
        return 0
    except Exception:  # noqa: BLE001 - reported on stderr, exit code 1
        traceback.print_exc(file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
