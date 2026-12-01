"""Per-user single-instance guard for the GUI on Linux, Windows and macOS.

QLockFile owns the lifetime of the app. A local Qt socket merely signals the
existing window to be raised; failures in this optional IPC never let a second
GUI instance start. CLI model download/probe operations intentionally bypass it.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QLockFile
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .engine import data_directory

logger = logging.getLogger(__name__)


class SingleInstance:
    def __init__(self, directory: Path | None = None):
        self.directory = Path(directory) if directory is not None else data_directory()
        self.lock_path = self.directory / "voxlock-desktop.lock"
        # Absolute per-user path makes both packages and editable checkout share
        # the same lock/socket. Hash avoids platform-invalid socket characters.
        token = hashlib.sha256(
            os.path.normcase(os.path.abspath(str(self.lock_path))).encode("utf-8")
        ).hexdigest()[:24]
        self.socket_name = f"voxlock-desktop-{token}"
        self._lock = QLockFile(str(self.lock_path))
        self._lock.setStaleLockTime(0)  # GUI may run for days; never expire live locks.
        self._server: QLocalServer | None = None
        self._owned = False

    def acquire(self) -> bool:
        """True only for the first GUI process; no forced live-lock removal."""
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.directory, 0o700)
        if self._owned:
            raise RuntimeError("Single-instance lock is already owned by this process")
        if self._lock.tryLock(0):
            self._owned = True
            return True
        if self._lock.error() != QLockFile.LockError.LockFailedError:
            raise RuntimeError(
                f"Unable to create the VoxLock single-instance lock at {self.lock_path}: "
                f"{self._lock.error()}"
            )
        return False

    def listen(self, on_activate: Callable[[], None]) -> None:
        """Only the process holding the lock may own the activation socket."""
        if not self._owned:
            raise RuntimeError("Cannot listen without the instance lock")
        if self._server is not None:
            raise RuntimeError("Already listening for activation requests")
        server = QLocalServer()
        # With the lock held, no other authorized VoxLock process can be
        # listening on this name. Remove a stale crashed-process socket on Unix.
        QLocalServer.removeServer(self.socket_name)
        if not server.listen(self.socket_name):
            logger.warning(
                "Single-instance activation channel unavailable: %s", server.errorString()
            )
            server.deleteLater()
            return

        def handle_connection() -> None:
            while server.hasPendingConnections():
                connection = server.nextPendingConnection()
                if connection is None:
                    continue
                connection.disconnectFromServer()
                connection.deleteLater()
                on_activate()

        server.newConnection.connect(handle_connection)
        self._server = server

    def activate_existing(self) -> bool:
        """Ask the current GUI to unhide and raise its existing window."""
        connection = QLocalSocket()
        try:
            connection.connectToServer(self.socket_name)
            if not connection.waitForConnected(700):
                logger.warning(
                    "Another VoxLock instance is active but cannot be raised: %s",
                    connection.errorString(),
                )
                return False
            connection.disconnectFromServer()
            return True
        finally:
            connection.close()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None
        if self._owned:
            self._lock.unlock()
            self._owned = False
