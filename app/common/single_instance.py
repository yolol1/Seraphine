"""Cross-process single-instance guard and activation channel.

The mutex is acquired before the main application creates any window or starts
background services.  A second process can therefore only wake the first one.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import sys
import tempfile
import time


_ERROR_ALREADY_EXISTS = 183
_ACTIVATE_MESSAGE = b"activate"


class InstanceLock:
    """Non-blocking process lock backed by a named mutex on Windows."""

    def __init__(self, app_name: str):
        self.app_name = app_name
        self._kernel32 = None
        self._handle = None
        self._lock_file = None
        self._is_primary = False

    @property
    def is_primary(self) -> bool:
        return self._is_primary

    def acquire(self) -> bool:
        if self._is_primary:
            return True

        if sys.platform == "win32":
            self._is_primary = self._acquire_windows_mutex()
        else:
            self._is_primary = self._acquire_posix_lock()
        return self._is_primary

    def _acquire_windows_mutex(self) -> bool:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int

        mutex_name = f"Local\\{self.app_name}.SingleInstance.v1"
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)

        if error == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False

        self._kernel32 = kernel32
        self._handle = handle
        return True

    def _acquire_posix_lock(self) -> bool:
        import fcntl

        digest = hashlib.sha256(self.app_name.encode("utf-8")).hexdigest()[:16]
        lock_path = os.path.join(
            tempfile.gettempdir(), f"seraphine-{os.getuid()}-{digest}.lock")
        lock_file = open(lock_path, "a+", encoding="utf-8")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock_file.close()
            return False
        self._lock_file = lock_file
        return True

    def close(self) -> None:
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None
            self._kernel32 = None
        if self._lock_file is not None:
            self._lock_file.close()
            self._lock_file = None
        self._is_primary = False

    def __del__(self):
        try:
            self.close()
        except (AttributeError, OSError):
            pass


class SingleInstance:
    """Own the instance mutex and relay activation requests to the primary."""

    def __init__(self, app_name: str):
        self.app_name = app_name
        self.channel_name = f"{app_name}.SingleInstance.v1"
        self._lock = InstanceLock(app_name)
        self._server = None
        self._activation_callback = None

    @property
    def is_primary(self) -> bool:
        return self._lock.acquire()

    def start_server(self, activation_callback) -> bool:
        if not self._lock.is_primary:
            return False

        from PyQt5.QtNetwork import QLocalServer

        # The mutex guarantees no live primary owns this endpoint.  Removing it
        # clears a stale Unix socket left by an interrupted process.
        QLocalServer.removeServer(self.channel_name)
        server = QLocalServer()
        server.newConnection.connect(self._on_new_connection)
        if not server.listen(self.channel_name):
            server.close()
            return False

        self._activation_callback = activation_callback
        self._server = server
        return True

    def notify_existing(self, timeout_ms: int = 8000) -> bool:
        from PyQt5.QtNetwork import QLocalSocket

        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            socket = QLocalSocket()
            socket.connectToServer(self.channel_name)
            if socket.waitForConnected(250):
                socket.write(_ACTIVATE_MESSAGE)
                sent = socket.waitForBytesWritten(1000)
                socket.disconnectFromServer()
                return sent

            socket.abort()
            time.sleep(0.05)
        return False

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            request = b""
            if socket.waitForReadyRead(250):
                request = bytes(socket.readAll()).strip()
            socket.disconnectFromServer()
            socket.deleteLater()
            if request == _ACTIVATE_MESSAGE and self._activation_callback:
                self._activation_callback()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._activation_callback = None
        self._lock.close()
