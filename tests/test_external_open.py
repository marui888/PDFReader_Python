"""CLI/protocol/dispatch and local IPC tests using QCoreApplication only."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4
from collections import deque

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from app.services.external_open import InstanceBroker, command_line_paths, decode_request, MAX_MESSAGE
from app.controllers.external_open_controller import ExternalOpenController


class ExternalOpenTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_unicode_spaces_relative_multiple_and_duplicate_paths(self):
        base = Path(__file__).resolve().parent
        result = command_line_paths(["--", "English notes.pdf", "\u4e2d\u6587\u8d44\u6599.PDF", "English notes.pdf"], base)
        self.assertEqual(result, [str(base / "English notes.pdf"), str(base / "\u4e2d\u6587\u8d44\u6599.PDF")])
        self.assertEqual(command_line_paths([]), [])

    def test_protocol_roundtrip_and_invalid_requests(self):
        path = str(Path("\u4e2d\u6587 with spaces.pdf").resolve())
        request = dict(version=1, id="abc", files=[path])
        self.assertEqual(decode_request(json.dumps(request, ensure_ascii=False).encode()), request)
        self.assertEqual(decode_request(json.dumps(dict(version=1, id="abc", files=[]))), dict(version=1, id="abc", files=[]))
        for change in ({"files": ["relative.pdf"]}, {"files": [None]}, {"files": [path] * 129},
                       {"version": True}, {"version": 2}, {"id": ""}, {"files": [path + "\0"]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                decode_request(json.dumps(dict(request, **change)))
        with self.assertRaises(ValueError):
            decode_request(b" " * (MAX_MESSAGE + 1))

    def controller(self):
        reader = NS(open_pdf_path=Mock(), recent_page_index=Mock(return_value=8))
        window = NS(reading_workspace=NS(active=NS(document_controller=reader)), log_debug=Mock())
        controller = NS(window=window, pending=deque(), draining=False, timer=Mock(), busy=lambda: False)
        controller.timer.isActive.return_value = False
        controller.activate = Mock()
        return controller, reader

    def test_queue_restores_even_for_activation_only_and_waits_when_busy(self):
        controller, reader = self.controller()
        ExternalOpenController.enqueue(controller, [])
        controller.activate.assert_called_once()
        controller.timer.start.assert_not_called()
        ExternalOpenController.enqueue(controller, [str(Path(__file__).resolve())])
        controller.busy = lambda: True
        ExternalOpenController.drain(controller)
        self.assertEqual(len(controller.pending), 1)
        reader.open_pdf_path.assert_not_called()

    def test_open_uses_existing_reader_and_last_reading_position(self):
        controller, reader = self.controller()
        path = Path(__file__).resolve().with_suffix(".pdf")
        controller.pending.append(str(path))
        with patch.object(Path, "is_file", return_value=True):
            ExternalOpenController.drain(controller)
        reader.open_pdf_path.assert_called_once_with(path, 8)
        controller.timer.stop.assert_called_once()

    def test_invalid_path_reports_error_without_stopping_remaining_files(self):
        controller, reader = self.controller()
        controller.pending.extend([str(Path("missing.txt").resolve()), str(Path("next.pdf").resolve())])
        with patch("app.controllers.external_open_controller.QMessageBox.warning") as warning:
            ExternalOpenController.drain(controller)
        warning.assert_called_once()
        reader.open_pdf_path.assert_not_called()
        self.assertEqual(len(controller.pending), 1)
        self.assertFalse(controller.draining)

    def test_activation_calls_restore_not_hotkey_toggle(self):
        service = NS(api=object(), activate=Mock(), toggle=Mock())
        window = NS(global_hotkey_service=service)
        ExternalOpenController.activate(NS(window=window))
        service.activate.assert_called_once()
        service.toggle.assert_not_called()

    def test_request_deduplication_and_partial_frames(self):
        identifier = "same-request"
        data = json.dumps(dict(version=1, id=identifier, files=[])).encode() + b"\n"
        socket = Mock()
        controller = NS(connections={socket: bytearray()}, seen=[], open_requested=Mock())
        socket.readAll.return_value = data[:10]
        InstanceBroker.receive(controller, socket)
        controller.open_requested.emit.assert_not_called()
        socket.readAll.return_value = data[10:]
        InstanceBroker.receive(controller, socket)
        controller.open_requested.emit.assert_called_once_with([])
        controller.connections[socket] = bytearray()
        socket.readAll.return_value = data
        InstanceBroker.receive(controller, socket)
        controller.open_requested.emit.assert_called_once()
        self.assertEqual(socket.write.call_count, 2)

    def test_shutdown_only_unlocks_owned_lock(self):
        broker = NS(connections={}, server=Mock(), owns_lock=False, lock=Mock())
        InstanceBroker.shutdown(broker)
        broker.lock.unlock.assert_not_called()
        broker.owns_lock = True
        InstanceBroker.shutdown(broker)
        broker.lock.unlock.assert_called_once()

    def test_real_local_ipc_acknowledgement_and_lock_recovery(self):
        name = "PDFReaderTest." + uuid4().hex
        lock = Path(__file__).parent.resolve() / (name + ".lock")
        broker = InstanceBroker(name=name, lock_path=lock)
        received = []
        loop, timeout = QEventLoop(), QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        broker.open_requested.connect(received.append)
        paths = command_line_paths(["\u4e2d\u6587 notes.pdf", "another.PDF"])

        code = (
            "import sys,json; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
            "from app.services.external_open import InstanceBroker; app=QCoreApplication([]); "
            "b=InstanceBroker(name=sys.argv[1],lock_path=Path(sys.argv[2])); "
            "assert not b.start_or_forward(json.loads(sys.argv[3]),timeout=1000); b.shutdown()"
        )
        process = None
        poll = QTimer()
        poll.timeout.connect(lambda: loop.quit() if process is not None and process.poll() is not None else None)
        try:
            self.assertTrue(broker.start_or_forward([]))
            process = subprocess.Popen([sys.executable, "-B", "-c", code, name, str(lock), json.dumps(paths)],
                                       cwd=Path(__file__).resolve().parent.parent,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            timeout.start(5000)
            poll.start(10)
            loop.exec()
            output, error = process.communicate(timeout=4)
            self.assertEqual(process.returncode, 0, (output, error))
            self.assertEqual(received, [paths])
            broker.shutdown()
            # A normal shutdown releases the same endpoint and lock for restart.
            restarted = InstanceBroker(name=name, lock_path=lock)
            try:
                self.assertTrue(restarted.start_or_forward([]))
            finally:
                restarted.shutdown()
        finally:
            timeout.stop()
            poll.stop()
            if process is not None and process.poll() is None:
                process.kill()
                process.communicate(timeout=4)
            broker.shutdown()
            lock.unlink(missing_ok=True)
