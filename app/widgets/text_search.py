from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QLabel,
    QPlainTextEdit, QProgressBar, QSplitter, QTableView, QVBoxLayout, QWidget,
)

from app.services.ui_contrast import annotation_table_contrast_stylesheet
from app.widgets.including_query import IncludingQueryMixin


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


class TextSearchWidget(IncludingQueryMixin, QWidget):
    search_requested = Signal()
    cancel_requested = Signal()
    record_selected = Signal(object)
    results_cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.build_query_controls(layout)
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
        self.table.selectionModel().selectionChanged.connect(self.selection_changed)
        self.table.clicked.connect(self.selection_changed)
        self.apply_ui_contrast(35)
        self.set_busy(False)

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
