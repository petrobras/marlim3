"""One running application per user: a second launch hands its files over.

The first instance listens on a local socket named per user. A later launch
connects, sends ``{"open": [...], "batch": [...]}`` as one JSON line and
exits; the running instance opens the files as tabs in its active window.
"""

from __future__ import annotations

import getpass
import hashlib
import json
from pathlib import Path
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

TIMEOUT_MS = 1500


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
    ok = sock.waitForBytesWritten(TIMEOUT_MS)
    sock.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """Listens for later launches and calls ``on_request(open_paths, batch_paths)``."""

    def __init__(self, on_request: Callable[[list[str], list[str]], None], name: str | None = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self.on_request = on_request
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)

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
        self.on_request(open_paths, batch)

    def close(self) -> None:
        self.server.close()


def handle_launch(open_paths: list[str], batch: list[str], name: str | None = None
                  ) -> tuple[bool, InstanceServer | None]:
    """At start-up: hand over to a running instance, or become the server.

    Returns ``(handed_over, server)``. The caller wires ``server.on_request``.
    """
    if hand_over(open_paths, batch, name):
        return True, None
    server = InstanceServer(lambda _o, _b: None, name)
    if not server.listen():
        return False, None  # cannot listen: run as a standalone instance
    return False, server
