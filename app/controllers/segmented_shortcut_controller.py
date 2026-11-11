from __future__ import annotations

from time import monotonic

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from app.controllers.freetext_ahk_controller import (
    can_start_freetext_ahk, capture_freetext_target, start_freetext_ahk,
)
from app.services.segmented_shortcuts import (
    clamp_segmented_wait, normalize_segmented_keys, segmented_action_label, segmented_capslock_key,
    valid_segmented_key,
)
from app.widgets.segmented_shortcut_popup import SegmentedShortcutPopup


def start_segmented_shortcut(window) -> None:
    manager = getattr(window, "segmented_shortcut_controller", None)
    if manager is None:
        manager = SegmentedShortcutController(window)
        window.segmented_shortcut_controller = manager
    manager.start()


class SegmentedShortcutController(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.pending = False
        self.target = None
        self.popup = None
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.suppressed_keys = set()
        QApplication.instance().installEventFilter(self)

    def start(self) -> None:
        if not can_start_freetext_ahk(self.window) or QApplication.activeModalWidget() is not None:
            return
        target = capture_freetext_target(self.window)
        if target is None:
            self.window.statusBar().showMessage("分段快捷键：请将鼠标放在 PDF 页面内。", 5000)
            return
        keys = normalize_segmented_keys(getattr(self.window, "segmented_shortcut_keys", {}))
        self.options = {slot: text for slot, text in keys.items() if text and valid_segmented_key(text)}
        if not self.options:
            self.window.statusBar().showMessage("分段快捷键：尚未设置第二段按键。", 5000)
            return
        self.target, self.pending = target, True
        self.suppressed_keys.clear()
        self.tool = target.pane.active_tool
        wait = clamp_segmented_wait(getattr(self.window, "segmented_shortcut_wait_sec", 2))
        self.deadline = monotonic() + wait
        prefix = self.window.shortcuts.get("freetext_segmented_prefix", "")
        if self.popup is None:
            self.popup = SegmentedShortcutPopup(self.window)
        display_options = sorted(self.options.items(), key=lambda item: item[0] != "11")
        self.popup.show_options(prefix, [(text, segmented_action_label(slot)) for slot, text in display_options])
        self.timer.start()
        self.window.update_actions()

    def context_valid(self) -> bool:
        return bool(self.target is not None and self.target.valid(self.window)
                    and self.target.pane.active_tool == self.tool
                    and not self.target.pane.body_text_controller.enabled
                    and not self.window.index_management_controller.applying
                    and not self.window.index_management_controller.preparing
                    and self.window.reindex_thread is None
                    and not self.window.bulk_annotation_controller.busy
                    and not self.window.pdf_file_controller.busy
                    and QApplication.activeModalWidget() is None
                    and self.window.isActiveWindow())

    def tick(self) -> None:
        if not self.pending:
            return
        if not self.context_valid():
            self.cancel("分段快捷键已取消：当前窗口或文档已改变。")
        elif monotonic() >= self.deadline:
            self.cancel("分段快捷键已超时取消。")
        else:
            self.popup.position_at_corner()

    def cancel(self, message: str = "") -> None:
        self.pending = False
        self.target = None
        self.timer.stop()
        if self.popup is not None:
            self.popup.hide()
        self.window.update_actions()
        if message:
            self.window.statusBar().showMessage(message, 5000)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.KeyRelease and event.key() in self.suppressed_keys:
            self.suppressed_keys.discard(event.key())
            return True
        if kind in {QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress} and event.key() in self.suppressed_keys:
            event.accept()
            return True
        if not self.pending:
            if (kind in {QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress}
                    and self.window.isActiveWindow() and QApplication.activeModalWidget() is None
                    and can_start_freetext_ahk(self.window)):
                prefix = self.window.shortcuts.get("freetext_segmented_prefix", "")
                if prefix and self.key_text(event).casefold() == prefix.casefold():
                    # Reserve the prefix before a text editor can claim Ctrl+B, etc.
                    event.accept()
                    if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                        self.start()
                    return True
            return False
        if kind in {QEvent.Type.ApplicationDeactivate, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel}:
            self.cancel("分段快捷键已取消。")
            return False
        if kind == QEvent.Type.WindowDeactivate and watched is self.window:
            self.cancel("分段快捷键已取消。")
            return False
        if kind == QEvent.Type.InputMethod:
            return True
        if kind not in {QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress}:
            return False
        if not self.context_valid() or monotonic() >= self.deadline:
            self.cancel("分段快捷键已取消。")
            return False
        if kind == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if event.isAutoRepeat():
            return True
        key = event.key()
        if key in {Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr}:
            return True
        self.suppressed_keys.add(key)
        if key == Qt.Key.Key_Escape:
            self.cancel("分段快捷键已取消。")
            return True
        text = self.key_text(event)
        slot = next((slot for slot, value in self.options.items() if value.casefold() == text.casefold()), None)
        target = self.target
        self.cancel("分段快捷键未匹配，已取消。" if slot is None else "")
        if slot is not None:
            key = segmented_capslock_key(slot)
            # Let the captured key event finish before creating the text editor.
            QTimer.singleShot(0, self, lambda: self.execute_second(target, key))
        return True

    @staticmethod
    def key_text(event) -> str:
        combination = event.keyCombination()
        # Some IMEs expose a physical letter through nativeVirtualKey only.
        if event.key() == Qt.Key.Key_unknown and 0x41 <= event.nativeVirtualKey() <= 0x5A:
            combination = int(event.modifiers().value) | event.nativeVirtualKey()
        return QKeySequence(combination).toString(QKeySequence.SequenceFormat.PortableText)

    def execute_second(self, target, key: str | None) -> None:
        if target.valid(self.window) and QApplication.activeModalWidget() is None and self.window.isActiveWindow():
            start_freetext_ahk(self.window, target=target, key=key)
