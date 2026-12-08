from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QVBoxLayout,
)

from app.services.pdf_file_operations import (
    find_markdown_companion, rename_suffixes, set_rename_suffix, validate_pdf_filename,
)


class FileOperationProgressDialog(QDialog):
    """Explicit event pumping avoids QProgressDialog's implicit reentrant processing."""
    def __init__(self, label: str, parent):
        super().__init__(parent)
        self.resize(480, 110)
        layout = QVBoxLayout(self)
        self.label = QLabel(label)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)

    def setLabelText(self, text):
        self.label.setText(text)

    def setValue(self, value):
        self.bar.setValue(value)

    def reject(self):
        # File relocation completes or reports failure before the controller closes this dialog.
        pass


class RenamePdfDialog(QDialog):
    def __init__(self, source: Path, parent):
        super().__init__(parent)
        self.setWindowTitle("Rename PDF")
        self.resize(660, 180)
        layout = QVBoxLayout(self)
        label = QLabel(str(source))
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.name = QLineEdit(source.name)
        layout.addWidget(self.name)
        row = QHBoxLayout()
        self.jid = QCheckBox("Jid")
        self.jom = QCheckBox("_JOM")
        row.addWidget(self.jid)
        row.addWidget(self.jom)
        self.markdown_path = find_markdown_companion(source)
        self.md_file = QCheckBox("MD File")
        self.md_file.setChecked(True)
        self.md_file.setEnabled(self.markdown_path is not None)
        row.addWidget(self.md_file)
        row.addStretch()
        layout.addLayout(row)
        if self.markdown_path is not None:
            self.md_info = QLabel(f"存在同名的 MD 文件：\n{self.markdown_path}")
            self.md_info.setTextFormat(Qt.TextFormat.PlainText)
            self.md_info.setWordWrap(True)
            self.md_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.md_info)
        self.name.textChanged.connect(self.sync_suffixes)
        self.jid.toggled.connect(lambda checked: self.name.setText(set_rename_suffix(self.name.text(), "jid", checked)))
        self.jom.toggled.connect(lambda checked: self.name.setText(set_rename_suffix(self.name.text(), "jom", checked)))
        self.sync_suffixes()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.name.setFocus()
        self.name.setSelection(0, len(source.stem))

    def sync_suffixes(self):
        for checkbox, checked in zip((self.jid, self.jom), rename_suffixes(self.name.text())):
            checkbox.blockSignals(True)
            checkbox.setChecked(checked)
            checkbox.blockSignals(False)

    def accept(self):
        try:
            validate_pdf_filename(self.name.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Rename PDF", str(exc))
            return
        super().accept()


class MovePdfDialog(QDialog):
    def __init__(self, source: Path, entries: list[tuple[Path, str]], parent):
        super().__init__(parent)
        self.setWindowTitle("MoveTo")
        self.resize(680, 360)
        layout = QVBoxLayout(self)
        label = QLabel(source.name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(label)
        self.folders = QListWidget()
        for folder, error in entries:
            item = QListWidgetItem(f"{folder} — {error}" if error else str(folder))
            item.setData(Qt.ItemDataRole.UserRole, str(folder))
            if error:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsSelectable)
            self.folders.addItem(item)
        layout.addWidget(self.folders)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Move")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.folders.itemSelectionChanged.connect(lambda: buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.folders.selectedItems())))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def target_folder(self) -> Path:
        return Path(self.folders.currentItem().data(Qt.ItemDataRole.UserRole))
