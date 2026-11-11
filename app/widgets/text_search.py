from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTableView, QVBoxLayout, QWidget,
)

from app.services.ui_contrast import annotation_table_contrast_stylesheet
from app.widgets.recent_term_input import RecentTermLineEdit


class TextSearchResults(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.records = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ("Content", "Page", "Matches")[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.records[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return (row["snippet"], row["page_index"] + 1, row["match_count"])[index.column()]
        return None

    def clear(self):
        self.beginResetModel()
        self.records = []
        self.endResetModel()

    def append(self, records):
        if records:
            start = len(self.records)
            self.beginInsertRows(QModelIndex(), start, start + len(records) - 1)
            self.records.extend(records)
            self.endInsertRows()


class TextSearchResultsTable(QTableView):
    mouse_selecting = False

    def mousePressEvent(self, event):
        self.mouse_selecting = True
        try:
            super().mousePressEvent(event)
        finally:
            self.mouse_selecting = False


class TextSearchWidget(QWidget):
    search_requested = Signal()
    cancel_requested = Signal()
    record_selected = Signal(object)
    results_cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.include_mode_combo = QComboBox()
        self.include_mode_combo.addItem("AND", "and")
        self.include_mode_combo.addItem("OR", "or")
        self.include_inputs = [RecentTermLineEdit(self) for _ in range(4)]
        self.whole_checks = [QCheckBox("W") for _ in range(4)]
        self.regex_checks = [QCheckBox("R") for _ in range(4)]
        self.clear_button, self.save_button, self.load_button = QPushButton("Clear"), QPushButton("Save"), QPushButton("Load")
        self.scope = QComboBox()
        self.scope.addItem("Page", "current_page")
        self.scope.addItem("Document", "current_document")
        self.scope.setCurrentIndex(1)
        self.find_button, self.cancel_button = QPushButton("Find"), QPushButton("Cancel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.addWidget(QLabel("Including:"))
        header.addWidget(self.include_mode_combo)
        for button in (self.clear_button, self.save_button, self.load_button):
            header.addWidget(button)
        layout.addLayout(header)
        for start in (0, 2):
            row = QHBoxLayout()
            for index in (start, start + 1):
                self.include_inputs[index].setPlaceholderText(f"term{index + 1}")
                self.whole_checks[index].setToolTip("whole word")
                self.regex_checks[index].setToolTip("regular expression")
                row.addWidget(self.include_inputs[index], 1)
                row.addWidget(self.whole_checks[index])
                row.addWidget(self.regex_checks[index])
                self.regex_checks[index].toggled.connect(lambda checked, i=index: self.regex_toggled(i, checked))
                self.include_inputs[index].returnPressed.connect(self.search_requested)
            layout.addLayout(row)
        controls = QHBoxLayout()
        for widget in (self.scope, self.find_button, self.cancel_button):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.progress = QProgressBar()
        self.status = QLabel("Search body text in the active PDF. One result per matching text block.")
        self.status.setWordWrap(True)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        self.model = TextSearchResults(self)
        self.table = TextSearchResultsTable()
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        self.table.setColumnWidth(0, 250)
        self.table.setColumnWidth(1, 55)
        self.table.setColumnWidth(2, 65)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Selected text block")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.preview)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)
        self.find_button.clicked.connect(self.search_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        self.clear_button.clicked.connect(self.clear_terms)
        self.save_button.clicked.connect(self.save_query)
        self.load_button.clicked.connect(self.load_query)
        self.table.selectionModel().selectionChanged.connect(self.selection_changed)
        self.table.clicked.connect(self.selection_changed)
        self.apply_ui_contrast(35)
        self.set_busy(False)

    def regex_toggled(self, index, checked):
        if checked:
            self.whole_checks[index].setChecked(False)
        self.whole_checks[index].setEnabled(not checked)

    def conditions(self):
        return [dict(text=edit.text().strip(), whole_word=whole.isChecked() and not regex.isChecked(), regex=regex.isChecked())
                for edit, whole, regex in zip(self.include_inputs, self.whole_checks, self.regex_checks) if edit.text().strip()]

    def clear_terms(self):
        for edit, whole, regex in zip(self.include_inputs, self.whole_checks, self.regex_checks):
            edit.clear()
            whole.setChecked(False)
            regex.setChecked(False)

    def query_state(self):
        return dict(kind="pdf_text_search", version=1, include_mode=self.include_mode_combo.currentData(),
                    include_terms=[edit.text() for edit in self.include_inputs],
                    include_whole_words=[check.isChecked() for check in self.whole_checks],
                    include_regexes=[check.isChecked() for check in self.regex_checks], scope=self.scope.currentData())

    def apply_query_state(self, state):
        if not isinstance(state, dict):
            raise ValueError("The query file must contain an object.")
        fields = ("include_terms", "include_whole_words", "include_regexes")
        if any(not isinstance(state.get(key, []), list) for key in fields):
            raise ValueError("Invalid Including conditions in the query file.")
        for controls, key in ((self.include_inputs, fields[0]), (self.whole_checks, fields[1]), (self.regex_checks, fields[2])):
            for index, control in enumerate(controls):
                value = state.get(key, [])[index] if index < len(state.get(key, [])) else "" if key == fields[0] else False
                if key == fields[0]:
                    control.setText(str(value))
                else:
                    control.setChecked(bool(value))
        self.include_mode_combo.setCurrentIndex(1 if state.get("include_mode") == "or" else 0)
        self.scope.setCurrentIndex(0 if state.get("scope") == "current_page" else 1)
        for index, check in enumerate(self.regex_checks):
            self.regex_toggled(index, check.isChecked())

    def save_query(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Text Search Query", "TextSearch.PdfTextSearch.json", "JSON Files (*.json)")
        if path:
            try:
                target = Path(path)
                if target.suffix.lower() != ".json":
                    target = target.with_name(target.name + ".json")
                target.write_text(json.dumps(self.query_state(), ensure_ascii=False, indent=2), encoding="utf-8")
                self.status.setText(f"Saved query: {target.name}")
            except Exception as exc:
                QMessageBox.critical(self, "Save Text Search Query", str(exc))

    def load_query(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load Text Search Query", "", "JSON Files (*.json)")
        if path:
            try:
                self.apply_query_state(json.loads(Path(path).read_text(encoding="utf-8")))
                self.status.setText(f"Loaded query: {Path(path).name}")
            except Exception as exc:
                QMessageBox.critical(self, "Load Text Search Query", str(exc))

    def set_busy(self, busy):
        self.find_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)

    def selection_changed(self, *args):
        rows = self.table.selectionModel().selectedRows()
        record = self.model.records[rows[0].row()] if rows else None
        self.preview.setPlainText(record["display_text"] if record else "")
        if record is not None and not self.table.mouse_selecting:
            self.record_selected.emit(record)

    def clear_results(self):
        self.model.clear()
        self.preview.clear()
        self.results_cleared.emit()

    def apply_ui_contrast(self, contrast):
        self.table.setStyleSheet(annotation_table_contrast_stylesheet(contrast))
