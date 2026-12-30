"""MkDocs hook: publishes the pictures of the desktop interface's guide.

``docs/tools/desktop-app.md`` includes ``tools/marlim3_ui/README.md``, whose pictures are outside ``docs/``. They go to
the same path in the site, where the links that include-markdown rewrites already point.
"""

from pathlib import Path

from mkdocs.structure.files import File

PICTURES = Path("tools/marlim3_ui/docs/screenshots")


def on_files(files, config):
    root = Path(config.config_file_path).parent
    for picture in sorted((root / PICTURES).glob("*.png")):
        files.append(File.generated(config, (PICTURES / picture.name).as_posix(), abs_src_path=str(picture)))
    return files
