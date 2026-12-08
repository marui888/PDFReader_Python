"""Serialize external requests with dialogs, saves and reader operations."""
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox


class ExternalOpenController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.pending = deque()
        self.draining = False
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.drain)

    def enqueue(self, paths):
        self.activate()
        self.pending.extend(paths)
        if self.pending and not self.timer.isActive():
            self.timer.start()

    def activate(self):
        window = self.window
        service = window.global_hotkey_service
        try:
            if service.api is None:
                from app.services.global_hotkey import WindowsHotkeyApi
                service.api = WindowsHotkeyApi()
            service.activate()  # Restore and activate; never toggle/minimize.
        except Exception as exc:
            if window.isMinimized():
                from PySide6.QtCore import Qt
                window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
            window.show()
            window.raise_()
            window.activateWindow()
            window.log_debug(f"External open activation fallback: {exc}")

    def busy(self):
        window = self.window
        return (QApplication.activeModalWidget() is not None or window.pdf_file_controller.busy
                or window.bulk_annotation_controller.busy or window.index_management_controller.applying
                or window.index_management_controller.preparing or window.reindex_thread is not None)

    def drain(self):
        if self.draining or self.busy():
            return
        if not self.pending:
            self.timer.stop()
            return
        self.draining = True
        try:
            path = Path(self.pending.popleft())
            if path.suffix.casefold() != ".pdf" or not path.is_file():
                self.window.log_debug(f"External open rejected: {path}")
                QMessageBox.warning(self.window, "Open PDF", f"PDF 文件不存在或格式不支持：\n{path}")
                return
            controller = self.window.reading_workspace.active.document_controller
            controller.open_pdf_path(path, controller.recent_page_index(path))
        finally:
            self.draining = False
            if not self.pending:
                self.timer.stop()
