from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication


ALT = Qt.KeyboardModifier.AltModifier
ALT_SHIFT = ALT | Qt.KeyboardModifier.ShiftModifier


class AltShortcutController(QObject):
    """Keep Shift significant for registered Alt+letter application shortcuts."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.actions = []
        QApplication.instance().installEventFilter(self)

    def matching_actions(self, event):
        modifiers = event.modifiers()
        key = event.key()
        if modifiers not in (ALT, ALT_SHIFT) or not Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return None
        candidates = []
        exact = []
        for action in self.actions:
            sequence = action.shortcut()
            if sequence.count() != 1:
                continue
            combination = sequence[0]
            if combination.key() != key or combination.keyboardModifiers() not in (ALT, ALT_SHIFT):
                continue
            candidates.append(action)
            if combination.keyboardModifiers() == modifiers:
                exact.append(action)
        # Reserve even disabled or missing Shift variants to prevent fallback.
        return exact if candidates else None

    def eventFilter(self, watched, event):
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if not self.window.isActiveWindow() or QApplication.activeModalWidget() is not None:
            return False
        segmented = getattr(self.window, "segmented_shortcut_controller", None)
        if segmented is not None and segmented.pending:
            return False
        matches = self.matching_actions(event)
        if matches is None:
            return False
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            enabled = [action for action in matches if action.isEnabled() and action.isVisible()]
            if len(enabled) == 1 and (not event.isAutoRepeat() or enabled[0].autoRepeat()):
                enabled[0].trigger()
        return True
