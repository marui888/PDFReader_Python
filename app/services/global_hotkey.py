from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication


DEFAULT_ACTIVATE_SHORTCUT = "Ctrl+Alt+E"
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000


def hotkey_parts(text: str, vk_scan=None) -> tuple[int, int] | None:
    if not text.strip():
        return None
    sequence = QKeySequence(text)
    if sequence.count() != 1 or sequence.isEmpty():
        raise ValueError("Global Activate Shortcut requires one key combination.")
    combination = sequence[0]
    key, qt_mods = int(combination.key()), combination.keyboardModifiers().value
    # Qt modifiers -> Windows MOD_ALT / MOD_CONTROL / MOD_SHIFT / MOD_WIN.
    modifiers = sum(flag for mask, flag in (
        (0x08000000, 1), (0x04000000, 2), (0x02000000, 4), (0x10000000, 8)
    ) if qt_mods & mask)
    if qt_mods & ~(0x08000000 | 0x04000000 | 0x02000000 | 0x10000000):
        raise ValueError("This global shortcut modifier is not supported.")
    special = {
        0x01000000: 0x1B, 0x01000001: 0x09, 0x01000003: 0x08,
        0x01000004: 0x0D, 0x01000005: 0x0D, 0x01000006: 0x2D,
        0x01000007: 0x2E, 0x01000010: 0x24, 0x01000011: 0x23,
        0x01000012: 0x25, 0x01000013: 0x26, 0x01000014: 0x27,
        0x01000015: 0x28, 0x01000016: 0x21, 0x01000017: 0x22,
        0x20: 0x20,
    }
    if 0x41 <= key <= 0x5A or 0x30 <= key <= 0x39:
        virtual_key = key
    elif 0x01000030 <= key <= 0x01000047:  # F1 .. F24
        virtual_key = 0x70 + key - 0x01000030
    elif key in special:
        virtual_key = special[key]
    elif 0x21 <= key <= 0xFFFF and vk_scan is not None:
        scan = vk_scan(chr(key))
        if scan == -1:
            raise ValueError("This global shortcut key is unavailable on the current keyboard layout.")
        virtual_key = scan & 0xFF
        modifiers |= ((scan >> 8) & 1) * 4 | ((scan >> 9) & 1) * 2 | ((scan >> 10) & 1)
    else:
        raise ValueError("Unsupported global shortcut key. Use a letter, number, function or navigation key.")
    return modifiers, virtual_key


def shortcut_conflict(text: str, shortcuts: dict[str, str]) -> str | None:
    if not text:
        return None
    global_key = QKeySequence(text)
    for key, value in shortcuts.items():
        if value and (global_key.matches(QKeySequence(value)) != QKeySequence.SequenceMatch.NoMatch
                      or QKeySequence(value).matches(global_key) != QKeySequence.SequenceMatch.NoMatch):
            return key
    return None


class WindowsHotkeyApi:
    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Global Activate Shortcut is supported on Windows only.")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        for name, args, result in (
            ("RegisterHotKey", [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT], wintypes.BOOL),
            ("UnregisterHotKey", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            ("VkKeyScanW", [wintypes.WCHAR], ctypes.c_short),
            ("IsIconic", [wintypes.HWND], wintypes.BOOL),
            ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            ("SetForegroundWindow", [wintypes.HWND], wintypes.BOOL),
            ("GetForegroundWindow", [], wintypes.HWND),
            ("GetWindowThreadProcessId", [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        ):
            method = getattr(self.user32, name)
            method.argtypes, method.restype = args, result

    def register(self, identifier, modifiers, key):
        if not self.user32.RegisterHotKey(None, identifier, modifiers | MOD_NOREPEAT, key):
            raise ctypes.WinError(ctypes.get_last_error())

    def unregister(self, identifier):
        if not self.user32.UnregisterHotKey(None, identifier):
            raise ctypes.WinError(ctypes.get_last_error())

    def restore(self, hwnd):
        if self.user32.IsIconic(hwnd):
            self.user32.ShowWindow(hwnd, 9)  # SW_RESTORE preserves the previous placement.

    def is_foreground_process(self):
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd:
            return False
        process_id = wintypes.DWORD()
        if not self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return False
        return process_id.value == os.getpid()

    def minimize(self, hwnd):
        self.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE also activates the next window.


class GlobalActivateHotkey(QAbstractNativeEventFilter):
    def __init__(self, window, *, api=None, app=None):
        super().__init__()
        self.window = window
        self.app = app or QApplication.instance()
        self.api = api
        self.identifier = None
        self.parts = None
        self.text = ""
        self.installed = False
        self.closed = False
        self.app.aboutToQuit.connect(self.shutdown)

    def apply(self, text):
        if text and QKeySequence(text).isEmpty():
            raise ValueError("Invalid Global Activate Shortcut.")
        text = QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText) if text else ""
        if self.closed:
            raise RuntimeError("The global shortcut service has stopped.")
        if text == self.text:
            return
        if self.api is None:
            self.api = WindowsHotkeyApi()
        parts = hotkey_parts(text, self.api.user32.VkKeyScanW)
        if parts == self.parts:
            self.text = text
            return
        if parts is None:
            if self.identifier is not None:
                self.api.unregister(self.identifier)
            self.identifier, self.parts, self.text = None, None, ""
            return
        if not self.installed:
            self.app.installNativeEventFilter(self)
            self.installed = True
        new_id = 0x5053 if self.identifier == 0x5052 else 0x5052
        # Register first so a conflicting replacement cannot disable the old key.
        self.api.register(new_id, *parts)
        if self.identifier is not None:
            try:
                self.api.unregister(self.identifier)
            except Exception:
                self.api.unregister(new_id)
                raise
        self.identifier, self.parts, self.text = new_id, parts, text

    def toggle(self):
        # Include owned dialogs and floating windows, not only the main HWND.
        if self.api.is_foreground_process():
            self.api.minimize(int(self.window.winId()))
            return
        self.activate()

    def activate(self):
        window = self.window
        if not window.isVisible():
            window.show()
        self.api.restore(int(window.winId()))
        modal = self.app.activeModalWidget()
        target = modal.window() if modal is not None else window
        if not target.isVisible():
            target.show()
        hwnd = int(target.winId())
        self.api.restore(hwnd)
        target.raise_()
        target.activateWindow()
        if not self.api.user32.SetForegroundWindow(hwnd):
            window.log_debug("Global Activate Shortcut: Windows declined foreground activation.")

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        msg = wintypes.MSG.from_address(int(message))
        if msg.message != WM_HOTKEY or self.identifier is None or msg.wParam != self.identifier:
            return False, 0
        received = (msg.lParam & 0xF, (msg.lParam >> 16) & 0xFFFF)
        if received != self.parts:
            return False, 0
        try:
            self.toggle()
        except Exception as exc:
            self.window.log_debug(f"Global Activate Shortcut failed: {exc}")
        return True, 0

    def shutdown(self):
        if self.closed:
            return
        if self.identifier is not None:
            try:
                self.api.unregister(self.identifier)
            except Exception as exc:
                self.window.log_debug(f"Global shortcut release failed: {exc}")
        if self.installed:
            self.app.removeNativeEventFilter(self)
        self.identifier, self.parts = None, None
        self.installed, self.closed = False, True
