"""Single-instance local IPC. The listener owns no PDF or reader references."""
from __future__ import annotations

import ctypes
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QLockFile, QObject, QStandardPaths, QThread, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

MAX_MESSAGE = 1024 * 1024
MAX_FILES = 128


def command_line_paths(arguments, cwd=None):
    base = Path(cwd or Path.cwd())
    paths, seen = [], set()
    for argument in arguments:
        if argument == "--":
            continue
        path = Path(argument).expanduser()
        if not path.is_absolute():
            path = base / path
        path = path.resolve()
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            paths.append(str(path))
    return paths


def decode_request(data):
    if len(data) > MAX_MESSAGE:
        raise ValueError("Too many external file arguments.")
    request = json.loads(data)
    if (not isinstance(request, dict) or type(request.get("version")) is not int or request["version"] != 1
            or not isinstance(request.get("id"), str) or not 1 <= len(request["id"]) <= 64
            or not isinstance(request.get("files"), list) or len(request["files"]) > MAX_FILES
            or any(not isinstance(path, str) or not path or len(path) > 32768 or "\0" in path
                   or not Path(path).is_absolute() for path in request["files"])):
        raise ValueError("Invalid external open request.")
    return request


def allow_foreground(pid):
    if sys.platform == "win32":
        try:
            # The Explorer-launched process grants activation to the existing app.
            ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
        except (OSError, ValueError, AttributeError):
            pass


def read_line(socket, timeout):
    deadline = monotonic() + timeout / 1000
    while not socket.canReadLine():
        remaining = int((deadline - monotonic()) * 1000)
        if remaining <= 0 or (not socket.waitForReadyRead(remaining) and not socket.canReadLine()):
            raise RuntimeError("The running PDF Note Reader did not respond.")
        if socket.bytesAvailable() > MAX_MESSAGE:
            raise ValueError("Oversized local IPC reply.")
    return json.loads(bytes(socket.readLine()))


class InstanceBroker(QObject):
    open_requested = Signal(object)

    def __init__(self, parent=None, *, name=None, lock_path=None):
        super().__init__(parent)
        identity = (getpass.getuser() + "|" + str(Path.home())).encode("utf-8")
        self.name = name or "JOM.PDFNoteReader." + hashlib.sha256(identity).hexdigest()[:24]
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation))
        self.lock = QLockFile(str(lock_path or folder / (self.name + ".lock")))
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept_connections)
        self.owns_lock = False
        self.connections = {}
        self.seen = []

    def start_or_forward(self, paths, *, timeout=12000):
        """Return True for the primary, False only after acknowledged delivery."""
        payload = json.dumps(dict(version=1, id=uuid4().hex, files=paths), ensure_ascii=False).encode("utf-8")
        decode_request(payload)
        if self.forward(payload, 150):
            return False
        if self.lock.tryLock(0):
            self.owns_lock = True
            QLocalServer.removeServer(self.name)
            if not self.server.listen(self.name):
                self.shutdown()
                raise RuntimeError("Cannot start the PDF open listener: " + self.server.errorString())
            return True
        deadline = monotonic() + timeout / 1000
        while monotonic() < deadline:
            if self.forward(payload, 200):
                return False
            # Only the secondary process waits; the reader's UI never waits here.
            QThread.msleep(50)
        raise RuntimeError("PDF Note Reader is starting or busy and did not accept the request. Please retry shortly.")

    def forward(self, payload, connect_timeout):
        socket = QLocalSocket()
        try:
            socket.connectToServer(self.name)
            if not socket.waitForConnected(connect_timeout):
                return False
            hello = read_line(socket, 12000)
            if type(hello.get("pid")) is not int or hello["pid"] <= 0:
                raise ValueError("Invalid local IPC greeting.")
            allow_foreground(hello["pid"])
            if socket.write(payload + b"\n") != len(payload) + 1:
                raise RuntimeError("Unable to send PDF paths to the running application.")
            if socket.bytesToWrite() and not socket.waitForBytesWritten(3000):
                raise RuntimeError("Unable to send PDF paths to the running application.")
            reply = read_line(socket, 12000)
            if reply.get("accepted") != json.loads(payload)["id"]:
                raise RuntimeError("The running PDF Note Reader rejected the open request.")
            return True
        finally:
            socket.abort()

    def accept_connections(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            self.connections[socket] = bytearray()
            socket.readyRead.connect(lambda s=socket: self.receive(s))
            socket.disconnected.connect(lambda s=socket: self.disconnected(s))
            QTimer.singleShot(5000, socket, socket.abort)
            socket.write(json.dumps({"pid": os.getpid()}).encode("ascii") + b"\n")
            socket.flush()

    def receive(self, socket):
        buffer = self.connections.get(socket)
        if buffer is None:
            return
        buffer.extend(bytes(socket.readAll()))
        if len(buffer) > MAX_MESSAGE + 1:
            socket.abort()
            return
        if b"\n" not in buffer:
            return
        try:
            request = decode_request(bytes(buffer).split(b"\n", 1)[0])
        except (ValueError, TypeError, UnicodeError):
            socket.abort()
            return
        identifier = request["id"]
        duplicate = identifier in self.seen
        if not duplicate:
            self.seen = (self.seen + [identifier])[-512:]
        socket.write(json.dumps({"accepted": identifier}).encode("ascii") + b"\n")
        socket.flush()
        socket.disconnectFromServer()
        if not duplicate:
            self.open_requested.emit(request["files"])

    def disconnected(self, socket):
        self.connections.pop(socket, None)
        socket.deleteLater()

    def shutdown(self):
        for socket in list(self.connections):
            socket.abort()
        self.server.close()
        if self.owns_lock:
            self.lock.unlock()
            self.owns_lock = False
