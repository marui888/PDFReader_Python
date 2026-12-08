"""Selected-text newline replacement shared by FreeText editing surfaces."""
import re

from PySide6.QtWidgets import QPlainTextEdit


def replace_selected_line_breaks(editor) -> bool:
    if getattr(editor, "isReadOnly", lambda: False)():
        return False
    cursor = editor.textCursor()
    if not cursor.hasSelection():
        return False
    text = cursor.selectedText()
    # QTextCursor represents paragraph/line boundaries using U+2029/U+2028.
    replacement = re.sub(r"\r\n|[\r\n\u2028\u2029]", " ", text)
    if replacement == text:
        return False
    cursor.beginEditBlock()
    try:
        cursor.insertText(replacement)
    finally:
        cursor.endEditBlock()
    editor.setTextCursor(cursor)
    return True


def add_line_break_replacement_action(menu, editor):
    menu.addSeparator()
    action = menu.addAction("将选中内容的换行替换为空格")
    action.setEnabled(editor.textCursor().hasSelection() and not getattr(editor, "isReadOnly", lambda: False)())
    action.triggered.connect(lambda checked=False: replace_selected_line_breaks(editor))
    return action


class SelectedTextEdit(QPlainTextEdit):
    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        add_line_break_replacement_action(menu, self)
        try:
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()
        event.accept()
