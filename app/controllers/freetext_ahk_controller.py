from __future__ import annotations

import sys
from dataclasses import dataclass
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from app.services.windows_keyboard import WindowsKeyboard


@dataclass(frozen=True)
class FreeTextTarget:
    pane: object
    document: object
    session: object
    mode: str
    page_index: int
    point: tuple[float, float]

    def valid(self, window) -> bool:
        pane = self.pane
        return bool(
            window.reading_workspace.active is pane and pane.doc is self.document
            and pane.session is self.session and not self.document.is_closed
            and pane.view_mode == self.mode
            and (self.mode == "continuous" or pane.page_index == self.page_index)
        )

    def scene_pos(self):
        if self.mode == "continuous":
            return self.pane.canvas_controller.continuous_scene_point_for_pdf_point(self.page_index, self.point)
        return self.pane.canvas_controller.scene_point(self.point)


def capture_freetext_target(window) -> FreeTextTarget | None:
    pane = window.reading_workspace.active
    local = pane.view.viewport().mapFromGlobal(QCursor.pos())
    if not pane.view.viewport().rect().contains(local):
        return None
    pos = pane.view.mapToScene(local)
    if pane.view_mode == "continuous":
        page = pane.annotation_controller.continuous_page_index_at_scene_pos(pos)
        if page is None:
            return None
        point = pane.annotation_controller.continuous_pdf_point_from_scene_point(page, pos)
    else:
        if not pane.page_item.sceneBoundingRect().contains(pos):
            return None
        page, point = pane.page_index, pane.canvas_controller.pdf_point_from_scene_point(pos)
    return FreeTextTarget(pane, pane.doc, pane.session, pane.view_mode, page, point)


def can_start_freetext_ahk(window) -> bool:
    pane = window.reading_workspace.active
    trial = getattr(window, "freetext_ahk_trial", None)
    segmented = getattr(window, "segmented_shortcut_controller", None)
    return bool(
        sys.platform == "win32" and pane.doc is not None and not pane.doc.is_closed
        and not pane.body_text_controller.enabled
        and not window.index_management_controller.applying
        and not window.index_management_controller.preparing
        and window.reindex_thread is None and not window.bulk_annotation_controller.busy
        and not window.pdf_file_controller.busy and not (trial and trial.pending)
        and not (segmented and segmented.pending)
    )


def start_freetext_ahk(window, *, key: str | None = "1", target: FreeTextTarget | None = None) -> None:
    trial = getattr(window, "freetext_ahk_trial", None)
    if trial is None:
        trial = FreeTextAhkController(window)
        window.freetext_ahk_trial = trial
    trial.start(key=key, target=target)


class FreeTextAhkController(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.pending = False
        self.phase = "wait"
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.tick)

    def start(self, *, key: str | None = "1", target: FreeTextTarget | None = None) -> None:
        window = self.window
        if not can_start_freetext_ahk(window):
            return
        target = target or capture_freetext_target(window)
        if target is None or not target.valid(window):
            window.statusBar().showMessage("FreeText + AHK: the mouse is outside a PDF page.", 5000)
            return
        pane = target.pane
        controller = pane.annotation_controller
        original_doc, original_session = pane.doc, pane.session
        if not controller.confirm_pending_props_text():
            return
        if pane.inline_freetext_editor.is_active():
            pane.inline_freetext_editor.accept_current()
        if (not target.valid(window) or pane.doc is not original_doc
                or pane.session is not original_session or not can_start_freetext_ahk(window)):
            return
        try:
            self.keyboard = WindowsKeyboard() if key is not None else None
            self.key = key
            pos = target.scene_pos()
            controller.set_active_tool("freetext")
            pane.view.setFocus(Qt.FocusReason.ShortcutFocusReason)
            if pane.view_mode == "continuous":
                controller.begin_continuous_freetext_creation_at_scene_pos(pos, force_inline=True)
            else:
                controller.begin_single_freetext_creation_at_scene_pos(pos, force_inline=True)
            manager = pane.inline_freetext_editor
            self.editor = manager.graphics_editor if manager.graphics_editor is not None else manager.editor
            if self.editor is None:
                raise RuntimeError("The FreeText input editor was not opened.")
            self.editor.setFocus(Qt.FocusReason.ShortcutFocusReason)
            if key is None:
                self.finish("FreeText: new input editor opened; waiting for text.")
                return
            self.pane, self.document, self.session = pane, pane.doc, pane.session
            self.pending, self.phase = True, "wait"
            self.send_error = None
            self.deadline, self.released_at = monotonic() + 3, None
            self.timer.start()
            window.update_actions()
            window.statusBar().showMessage(f"FreeText + AHK: release the shortcut keys; waiting to send CapsLock+{key}.")
        except Exception as exc:
            self.finish(f"FreeText + AHK failed: {exc}")

    def context_valid(self) -> bool:
        pane = self.pane
        manager = pane.inline_freetext_editor
        current_editor = manager.graphics_editor if manager.graphics_editor is not None else manager.editor
        return bool(
            self.window.reading_workspace.active is pane and pane.session is self.session
            and pane.doc is self.document and not self.document.is_closed
            and pane.active_tool == "freetext" and current_editor is self.editor
            and self.editor.hasFocus() and QApplication.activeModalWidget() is None
            and self.keyboard.owns_foreground()
        )

    def tick(self) -> None:
        try:
            now = monotonic()
            if self.phase == "restore":
                if now < self.restore_at:
                    return
                if not self.keyboard.owns_foreground():
                    self.finish("FreeText + AHK: CapsLock state check cancelled because focus left the APP.")
                    return
                if self.keyboard.keys_down():
                    if now > self.deadline:
                        self.finish("FreeText + AHK: CapsLock state check timed out while keys were pressed.")
                    return
                self.keyboard.restore_capslock(self.caps_was_on)
                self.finish(
                    f"FreeText + AHK send failed: {self.send_error}" if self.send_error else
                    f"FreeText + AHK: CapsLock+{self.key} sent; check whether AHK inserted its text."
                )
                return
            if not self.context_valid():
                self.finish("FreeText + AHK cancelled: the input editor or active window changed.")
                return
            if now > self.deadline:
                self.finish("FreeText + AHK cancelled: shortcut keys were not released in time.")
                return
            if self.keyboard.keys_down():
                self.released_at = None
                return
            if self.released_at is None:
                self.released_at = now
                return
            if now - self.released_at < 0.08:
                return
            self.caps_was_on = self.keyboard.capslock_on()
            # Schedule state restoration even if Windows only inserts part of the sequence.
            self.phase, self.restore_at, self.deadline = "restore", now + 0.15, now + 3
            try:
                self.keyboard.send_capslock_key(self.key)
            except Exception as exc:
                self.send_error = str(exc)
                self.window.log_debug(f"FreeText + AHK send failed: {exc}")
        except Exception as exc:
            self.finish(f"FreeText + AHK failed: {exc}")

    def finish(self, message: str) -> None:
        self.timer.stop()
        self.pending = False
        self.editor = self.pane = self.document = self.session = None
        self.window.log_debug(message)
        self.window.statusBar().showMessage(message, 10000)
        self.window.update_actions()
