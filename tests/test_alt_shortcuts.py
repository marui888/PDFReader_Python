"""Exercise exact modifier dispatch without starting the application or GUI."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence

from app.controllers.alt_shortcut_controller import AltShortcutController, ALT, ALT_SHIFT


def action(shortcut, enabled=True):
    return NS(shortcut=lambda: QKeySequence(shortcut), isEnabled=lambda: enabled,
              isVisible=lambda: True, autoRepeat=lambda: True, trigger=Mock())


class AltShortcutTests(TestCase):
    def setUp(self):
        self.freetext = action("Alt+F")
        self.green = action("Alt+Shift+F")
        self.controller = NS(actions=[self.freetext, self.green],
                             window=NS(isActiveWindow=lambda: True))
        self.controller.matching_actions = lambda e: AltShortcutController.matching_actions(self.controller, e)

    def send(self, modifiers, kind=QEvent.Type.KeyPress, key=Qt.Key.Key_F):
        event = QKeyEvent(kind, key, modifiers)
        with patch("app.controllers.alt_shortcut_controller.QApplication.activeModalWidget", return_value=None):
            return AltShortcutController.eventFilter(self.controller, None, event)

    def test_shift_f_only_triggers_green(self):
        self.assertTrue(self.send(ALT_SHIFT))
        self.green.trigger.assert_called_once()
        self.freetext.trigger.assert_not_called()

    def test_alt_f_only_triggers_freetext(self):
        self.assertTrue(self.send(ALT))
        self.freetext.trigger.assert_called_once()
        self.green.trigger.assert_not_called()

    def test_override_reserves_event_but_does_not_trigger(self):
        self.assertTrue(self.send(ALT_SHIFT, QEvent.Type.ShortcutOverride))
        self.freetext.trigger.assert_not_called()
        self.green.trigger.assert_not_called()

    def test_disabled_shift_variant_never_falls_back(self):
        self.green.isEnabled = lambda: False
        self.assertTrue(self.send(ALT_SHIFT))
        self.freetext.trigger.assert_not_called()
        self.green.trigger.assert_not_called()

    def test_unassigned_shift_variant_never_falls_back(self):
        self.controller.actions = [self.freetext]
        self.assertTrue(self.send(ALT_SHIFT))
        self.freetext.trigger.assert_not_called()

    def test_unrelated_keys_and_modifiers_pass_through(self):
        self.assertFalse(self.send(ALT | Qt.KeyboardModifier.ControlModifier))
        self.assertFalse(self.send(Qt.KeyboardModifier.ShiftModifier))
        self.assertFalse(self.send(ALT, key=Qt.Key.Key_Z))

    def test_pending_segmented_shortcuts_and_inactive_window_pass_through(self):
        self.controller.window.segmented_shortcut_controller = NS(pending=True)
        self.assertFalse(self.send(ALT_SHIFT))
        self.controller.window.segmented_shortcut_controller.pending = False
        self.controller.window.isActiveWindow = lambda: False
        self.assertFalse(self.send(ALT_SHIFT))

    def test_modal_window_is_not_intercepted(self):
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F, ALT_SHIFT)
        with patch("app.controllers.alt_shortcut_controller.QApplication.activeModalWidget", return_value=object()):
            self.assertFalse(AltShortcutController.eventFilter(self.controller, None, event))

    def test_all_eight_colors_distinguish_shift_from_plain_alt(self):
        for letter in "ASDFQWER":
            with self.subTest(letter=letter):
                plain, color = action("Alt+" + letter), action("Alt+Shift+" + letter)
                self.controller.actions = [plain, color]
                self.assertTrue(self.send(ALT_SHIFT, key=ord(letter)))
                color.trigger.assert_called_once()
                plain.trigger.assert_not_called()
