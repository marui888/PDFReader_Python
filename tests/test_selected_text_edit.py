from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

from PySide6.QtGui import QTextCursor, QTextDocument

from app.widgets.selected_text_edit import replace_selected_line_breaks, add_line_break_replacement_action


class SelectedTextEditTests(TestCase):
    def test_real_selection_and_single_undo(self):
        original = "before A\nB\n\nC after"
        doc = QTextDocument()
        doc.setPlainText(original)
        doc.clearUndoRedoStacks()
        cursor = QTextCursor(doc)
        cursor.setPosition(7)
        cursor.setPosition(len(original) - 6, QTextCursor.MoveMode.KeepAnchor)
        editor = NS(textCursor=lambda: cursor, setTextCursor=Mock(), isReadOnly=lambda: False)
        self.assertTrue(replace_selected_line_breaks(editor))
        self.assertEqual(doc.toPlainText(), "before A B  C after")
        editor.setTextCursor.assert_called_once()
        doc.undo()
        self.assertEqual(doc.toPlainText(), original)
        self.assertFalse(doc.isUndoAvailable())

    def test_all_newline_encodings_and_noneditable_cases(self):
        cursor = Mock()
        cursor.hasSelection.return_value = True
        cursor.selectedText.return_value = "A\r\nB\rC\nD\u2028E\u2029F  G"
        editor = NS(textCursor=lambda: cursor, setTextCursor=Mock())
        self.assertTrue(replace_selected_line_breaks(editor))
        cursor.insertText.assert_called_once_with("A B C D E F  G")
        cursor.beginEditBlock.assert_called_once()
        cursor.endEditBlock.assert_called_once()
        cursor.reset_mock()
        cursor.hasSelection.return_value = False
        self.assertFalse(replace_selected_line_breaks(editor))
        cursor.insertText.assert_not_called()
        editor.isReadOnly = lambda: True
        self.assertFalse(replace_selected_line_breaks(editor))
        cursor.insertText.assert_not_called()

    def test_menu_action_enablement_and_noop(self):
        cursor = Mock()
        cursor.hasSelection.return_value = True
        cursor.selectedText.return_value = "unchanged text"
        editor = NS(textCursor=lambda: cursor, setTextCursor=Mock(), isReadOnly=lambda: False)
        menu = Mock()
        action = add_line_break_replacement_action(menu, editor)
        action.setEnabled.assert_called_once_with(True)
        self.assertFalse(replace_selected_line_breaks(editor))
        cursor.beginEditBlock.assert_not_called()
        cursor.hasSelection.return_value = False
        add_line_break_replacement_action(menu, editor)
        action.setEnabled.assert_called_with(False)
