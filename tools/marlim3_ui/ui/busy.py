"""``busy``: the slug-flow cursor (and, given a message, a notice) while the interface is blocked on a
known slow update: a new theme, font size or density restyles every widget at once, which Qt does on
the interface thread and cannot interrupt.

On Windows the cursor is ``resources/cursors/slugflow.ani`` loaded by the system, which animates it
by itself even while the interface does not answer. Elsewhere Qt cannot animate a cursor while
blocked, so it shows the first frame still.
"""

from __future__ import annotations

import struct
import sys
from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import QBuffer, QByteArray, QEventLoop, Qt
from PySide6.QtGui import QCursor, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ..resources import cursor_path
from .components.toast import Toast

CURSOR_FILE = "slugflow.ani"
CURSOR_SIZE = 32  # logical pixels
_cache: dict[str, object] = {}


def ani_frames(data: bytes) -> list[bytes]:
    """The frames of an animated cursor (RIFF ``ACON``), each the bytes of a ``.cur`` file."""
    if data[:4] != b"RIFF" or data[8:12] != b"ACON":
        return []
    frames, i = [], 12
    while i + 8 <= len(data):
        chunk, size = data[i:i + 4], struct.unpack("<I", data[i + 4:i + 8])[0]
        if chunk == b"LIST":
            i += 12  # its items follow as chunks
            continue
        if chunk == b"icon":
            frames.append(data[i + 8:i + 8 + size])
        i += 8 + size + (size & 1)
    return frames


def cur_image(cur: bytes, size: int) -> tuple[QImage, int, int] | None:
    """The image of a ``.cur`` file closest to ``size`` pixels (the smallest not smaller, else the
    largest), with its hot spot."""
    if len(cur) < 6 or cur[2] != 2:
        return None
    count = struct.unpack("<H", cur[4:6])[0]
    entries = []
    for k in range(count):
        e = cur[6 + 16 * k:22 + 16 * k]
        if len(e) < 16:
            break
        width, height = e[0] or 256, e[1] or 256
        hot_x, hot_y = struct.unpack("<HH", e[4:8])
        entries.append((width, height, hot_x, hot_y, k))
    if not entries:
        return None
    ico = bytearray(cur)
    ico[2] = 1  # the same directory as an icon's: Qt's ICO reader reads it
    buf = QBuffer()
    buf.setData(QByteArray(bytes(ico)))
    buf.open(QBuffer.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf, b"ico")
    fits = [e for e in entries if e[0] >= size]
    width, _h, hot_x, hot_y, k = min(fits) if fits else max(entries)
    if not reader.jumpToImage(k):
        return None
    image = reader.read()
    return (image, hot_x, hot_y) if not image.isNull() and image.width() == width else None


def still_cursor() -> QCursor:
    """The first frame of the slug-flow cursor (the wait cursor if the file cannot be read)."""
    cursor = _cache.get("still")
    if isinstance(cursor, QCursor):
        return cursor
    cursor = QCursor(Qt.CursorShape.WaitCursor)
    path = cursor_path(CURSOR_FILE)
    app = QApplication.instance()
    ratio = app.devicePixelRatio() if isinstance(app, QApplication) else 1.0
    frames = ani_frames(path.read_bytes()) if path else []
    found = cur_image(frames[0], round(CURSOR_SIZE * ratio)) if frames else None
    if found:
        image, hot_x, hot_y = found
        pixmap = QPixmap.fromImage(image)
        scale = image.width() / CURSOR_SIZE
        pixmap.setDevicePixelRatio(scale)
        cursor = QCursor(pixmap, round(hot_x / scale), round(hot_y / scale))
    _cache["still"] = cursor
    return cursor


def _native_cursor() -> int:
    """The system's animated cursor from the ``.ani`` file (Windows only; 0 elsewhere or on failure)."""
    if sys.platform != "win32":
        return 0
    if "native" not in _cache:
        handle = 0
        path = cursor_path(CURSOR_FILE)
        if path:
            try:
                import ctypes

                user32 = ctypes.windll.user32
                user32.LoadCursorFromFileW.restype = ctypes.c_void_p
                handle = user32.LoadCursorFromFileW(str(path)) or 0
            except (AttributeError, OSError):
                handle = 0
        _cache["native"] = handle
    handle = _cache["native"]
    return handle if isinstance(handle, int) else 0


def _set_native(handle: int) -> None:
    if sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    user32.SetCursor.argtypes = [ctypes.c_void_p]
    user32.SetCursor(ctypes.c_void_p(handle))


@contextmanager
def busy(window: QWidget | None = None, message: str = "") -> Iterator[None]:
    """The slug-flow cursor over the application for the duration of the block; with ``window`` and
    ``message``, also a notice on ``window`` that stays until the block ends."""
    toast = None
    if window is not None and message:
        toast = Toast.for_window(window)
        toast.show_message(message, "info", duration=60_000)
    QApplication.setOverrideCursor(still_cursor())
    QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)  # paint them first
    handle = _native_cursor()
    if handle:
        _set_native(handle)  # set last, after Qt set its own: the system animates it from here
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()
        if toast is not None:
            toast.hide()
