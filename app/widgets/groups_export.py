"""Options shown before selecting the Groups export destination."""
from pathlib import PureWindowsPath

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMessageBox, QVBoxLayout


class GroupsExportDialog(QDialog):
    def __init__(self, filename, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export Groups")
        self.resize(550, 180)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.format = QComboBox()
        for value in ("md", "json", "txt"):
            self.format.addItem(value, value)
        self.content = QComboBox()
        self.content.addItem("All", "all")
        self.content.addItem("Only Highlight", "highlight")
        self.filename = QLineEdit(filename + ".md")
        form.addRow("Format", self.format)
        form.addRow("Content", self.content)
        form.addRow("File name", self.filename)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.format.currentIndexChanged.connect(self.change_suffix)

    def change_suffix(self):
        name = self.filename.text()
        path = PureWindowsPath(name)
        stem = name[:-len(path.suffix)] if path.suffix.lower() in {".md", ".json", ".txt"} else name
        self.filename.setText(stem + "." + self.format.currentData())

    def accept(self):
        name = self.filename.text().strip()
        if not name or name in {".", ".."} or any(c in name for c in '<>:"/\\|?*') or name.endswith((" ", ".")):
            QMessageBox.warning(self, "Export Groups", "Please enter a valid file name without a directory path.")
            return
        self.filename.setText(name)
        self.change_suffix()
        super().accept()

    @classmethod
    def choose(cls, parent, filename):
        dialog = cls(filename, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dict(format=dialog.format.currentData(), content=dialog.content.currentData(), filename=dialog.filename.text())
