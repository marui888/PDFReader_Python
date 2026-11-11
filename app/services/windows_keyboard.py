"""Windows input used by the explicit FreeText / AHK experiment only."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("data", INPUTUNION)]


class WindowsKeyboard:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("The AHK experiment requires Windows.")
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        self.api.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.api.SendInput.restype = wintypes.UINT
        self.api.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.api.GetAsyncKeyState.restype = wintypes.SHORT
        self.api.GetKeyState.argtypes = [ctypes.c_int]
        self.api.GetKeyState.restype = wintypes.SHORT
        self.api.GetForegroundWindow.argtypes = []
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.api.GetWindowThreadProcessId.restype = wintypes.DWORD

    def owns_foreground(self) -> bool:
        process = wintypes.DWORD()
        hwnd = self.api.GetForegroundWindow()
        self.api.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
        return bool(hwnd and process.value == os.getpid())

    def keys_down(self) -> bool:
        # Include the initiating shortcut's keys, mouse buttons and CapsLock itself.
        return any(self.api.GetAsyncKeyState(key) & 0x8000 for key in range(1, 255))

    def capslock_on(self) -> bool:
        return bool(self.api.GetKeyState(0x14) & 1)

    def _send(self, keys: list[tuple[int, bool]]) -> None:
        events = (INPUT * len(keys))()
        for event, (key, up) in zip(events, keys):
            event.type = 1  # INPUT_KEYBOARD
            event.data.ki = KEYBDINPUT(key, 0, 2 if up else 0, 0, 0)
        sent = self.api.SendInput(len(events), events, ctypes.sizeof(INPUT))
        if sent != len(events):
            # Release only keys whose key-down was actually inserted by this call.
            held = set()
            for key, up in keys[:sent]:
                held.discard(key) if up else held.add(key)
            if held:
                release = (INPUT * len(held))()
                for event, key in zip(release, held):
                    event.type = 1
                    event.data.ki = KEYBDINPUT(key, 0, 2, 0, 0)
                self.api.SendInput(len(release), release, ctypes.sizeof(INPUT))
            raise RuntimeError(f"SendInput inserted {sent}/{len(events)} events (Windows error {ctypes.get_last_error()}).")

    def send_capslock_one(self) -> None:
        self.send_capslock_digit("1")

    def send_capslock_digit(self, digit: str) -> None:
        if len(digit) != 1 or digit not in "0123456789":
            raise ValueError("The CapsLock shortcut requires one digit.")
        self.send_capslock_key(digit)

    def send_capslock_key(self, key: str) -> None:
        if len(key) != 1 or key not in "0123456789`":
            raise ValueError("The CapsLock shortcut requires a digit or backtick key.")
        virtual_key = 0xC0 if key == "`" else ord(key)  # VK_OEM_3: the backtick key.
        self._send([(0x14, False), (virtual_key, False), (virtual_key, True), (0x14, True)])

    def restore_capslock(self, was_on: bool) -> None:
        if self.capslock_on() != was_on:
            self._send([(0x14, False), (0x14, True)])
