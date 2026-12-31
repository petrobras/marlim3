"""One running application per user: a second launch hands its files over.

The first instance listens on a local socket named per user. A later launch
connects, sends ``{"open": [...], "batch": [...]}`` as one JSON line and
exits; the running instance opens the files as tabs in its active window.

Several files opened together start several programs at the same time: a lock
file decides which one listens, and the others try again until it does. What
arrives before the window is ready waits for it (``InstanceServer.on_request``).
"""

from __future__ import annotations

import getpass
import hashlib
import json
import time
from pathlib import Path
from collections.abc import Callable

from PySide6.QtCore import QDir, QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

TIMEOUT_MS = 1500
TAKEN_MS = 15000  # on Windows a write ends only once the other program reads it: it can be starting, or busy
RETRY_S = 3.0  # the program that holds the lock has this long to listen
RETRY_PAUSE_S = 0.05

Request = Callable[[list[str], list[str]], None]


def server_name(suffix: str = "") -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - no user name in the environment
        user = "user"
    digest = hashlib.sha1(f"{user}{suffix}".encode()).hexdigest()[:12]
    return f"marlim3-ui-{digest}"


def message(open_paths: list[str], batch: list[str]) -> bytes:
    payload = {"open": [str(Path(p).resolve()) for p in open_paths],
               "batch": [str(Path(p).resolve()) for p in batch]}
    return (json.dumps(payload) + "\n").encode("utf-8")


def hand_over(open_paths: list[str], batch: list[str], name: str | None = None) -> bool:
    """Send the request to a running instance. ``True`` when one received it."""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(TIMEOUT_MS):
        return False
    sock.write(message(open_paths, batch))
    ok = sock.waitForBytesWritten(TAKEN_MS)
    sock.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """Listens for later launches and calls ``on_request(open_paths, batch_paths)``: from when it is set, with
    what came before."""

    def __init__(self, on_request: Request | None = None, name: str | None = None, parent: QObject | None = None,
                 lock: QLockFile | None = None):
        super().__init__(parent)
        self._waiting: list[tuple[list[str], list[str]]] = []
        self._on_request = on_request
        self.lock = lock  # held while this program listens
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)

    @property
    def on_request(self) -> Request | None:
        return self._on_request

    @on_request.setter
    def on_request(self, fn: Request | None) -> None:
        self._on_request = fn
        while fn is not None and self._waiting:
            fn(*self._waiting.pop(0))

    def listen(self) -> bool:
        if self.server.listen(self.name):
            return True
        # A crashed instance can leave a stale socket file behind (Unix).
        QLocalServer.removeServer(self.name)
        return self.server.listen(self.name)

    def _accept(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            buffer = bytearray()

            def read(s=sock, buf=buffer) -> None:
                buf.extend(bytes(s.readAll()))
                if b"\n" in buf:
                    line = bytes(buf).split(b"\n", 1)[0]
                    buf.clear()
                    self._handle(line)

            sock.readyRead.connect(read)
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                read()

    def _handle(self, line: bytes) -> None:
        try:
            data = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        open_paths = [p for p in data.get("open", []) if isinstance(p, str)]
        batch = [p for p in data.get("batch", []) if isinstance(p, str)]
        if self._on_request is None:
            self._waiting.append((open_paths, batch))
        else:
            self._on_request(open_paths, batch)

    def close(self) -> None:
        self.server.close()
        if self.lock is not None:
            self.lock.unlock()


def handle_launch(open_paths: list[str], batch: list[str], name: str | None = None
                  ) -> tuple[bool, InstanceServer | None]:
    """At start-up: hand over to a running instance, or become the server.

    Returns ``(handed_over, server)``. The caller sets ``server.on_request`` once its window is ready.
    """
    name = name or server_name()
    lock = QLockFile(QDir.temp().filePath(f"{name}.lock"))
    lock.setStaleLockTime(0)  # however old: it is free only once its program is gone
    limit = time.monotonic() + RETRY_S
    while True:
        if hand_over(open_paths, batch, name):
            return True, None
        if lock.tryLock(0):
            break
        if lock.error() != QLockFile.LockError.LockFailedError or time.monotonic() > limit:
            return False, None  # no lock can be made there, or its program doesn't answer: a standalone instance
        time.sleep(RETRY_PAUSE_S)  # another program is starting: it listens in a moment
    server = InstanceServer(None, name, lock=lock)
    if not server.listen():
        lock.unlock()
        return False, None  # cannot listen: run as a standalone instance
    return False, server
