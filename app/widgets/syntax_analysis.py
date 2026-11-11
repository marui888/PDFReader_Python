from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTableView, QTabWidget,
    QVBoxLayout, QWidget,
)

from app.services.syntax_analysis import EXAMPLES, STRUCTURES
from app.services.syntax_debug import labels_text, sentence_details
from app.services.ui_contrast import annotation_table_contrast_stylesheet
from app.widgets.all_annotations import FacetButton
from app.widgets.text_search import TextSearchWidget


class RecordsModel(QAbstractTableModel):
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns, self.records = columns, []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][0]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return str(self.columns[index.column()][1](self.records[index.row()]))

    def append(self, records):
        if records:
            start = len(self.records)
            self.beginInsertRows(QModelIndex(), start, start + len(records) - 1)
            self.records.extend(records)
            self.endInsertRows()

    def clear(self):
        self.beginResetModel()
        self.records = []
        self.endResetModel()


def table_for(model, *, table_class=QTableView):
    table = table_class()
    table.setModel(model)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setWordWrap(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def readonly():
    edit = QPlainTextEdit()
    edit.setReadOnly(True)
    return edit


class SyntaxResultsModel(RecordsModel):
    checks_changed = Signal()

    def __init__(self, parent=None):
        super().__init__([
            ("Export", lambda _r: ""), ("Page", lambda r: r["page_index"] + 1),
            ("Structure", labels_text), ("Sentence", lambda r: r["text"]),
        ], parent)
        self.checked_rows = set()

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            return Qt.CheckState.Checked if index.row() in self.checked_rows else Qt.CheckState.Unchecked
        return super().data(index, role)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if (not index.isValid() or index.column() != 0 or role != Qt.ItemDataRole.CheckStateRole
                or not 0 <= index.row() < len(self.records)):
            return False
        if value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            self.checked_rows.add(index.row())
        elif value in (Qt.CheckState.Unchecked, Qt.CheckState.Unchecked.value):
            self.checked_rows.discard(index.row())
        else:
            return False
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        self.checks_changed.emit()
        return True

    def checked_records(self):
        return [dict(self.records[row], debug_result_row=row + 1) for row in sorted(self.checked_rows)]

    def clear(self):
        self.checked_rows.clear()
        super().clear()
        self.checks_changed.emit()


class SyntaxResultsTable(QTableView):
    """A checkbox press never changes the current row or emits a locate click."""
    mouse_selecting = False

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.column() == 0 and event.button() == Qt.MouseButton.LeftButton:
            value = self.model().data(index, Qt.ItemDataRole.CheckStateRole)
            self.model().setData(index, Qt.CheckState.Unchecked if value == Qt.CheckState.Checked
                                 else Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
            event.accept()
            return
        self.mouse_selecting = True
        try:
            super().mousePressEvent(event)
        finally:
            self.mouse_selecting = False

    def mouseReleaseEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.column() == 0:
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and index.column() == 0:
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class SyntaxPage(QWidget):
    search_requested = Signal()
    cancel_requested = Signal()
    record_selected = Signal(object)
    export_requested = Signal()
    results_cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel("Scope"))
        self.scope = QComboBox()
        self.scope.addItem("Current Page", "current_page")
        self.scope.addItem("Document", "document")
        self.scope.setCurrentIndex(1)
        scope_row.addWidget(self.scope, 1)
        titles = list(STRUCTURES.values())
        self.structures_button = FacetButton("Structures", sort_key=titles.index)
        self.structures_button.refresh(titles)
        self.structures_button.setToolTip("Select structures (OR), then click Search to apply.")
        scope_row.addWidget(self.structures_button)
        scope_row.addStretch(1)
        layout.addLayout(scope_row)
        self.find_button, self.cancel_button = QPushButton("Search"), QPushButton("Cancel")
        self.reset_button = QPushButton("Reset")
        self.export_button = QPushButton("Export Debug Info")
        self.busy = False
        row = QHBoxLayout()
        for button in (self.find_button, self.cancel_button, self.reset_button, self.export_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel("Open a PDF, then click Search. Selected structures use OR.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.model = SyntaxResultsModel(self)
        self.table = table_for(self.model, table_class=SyntaxResultsTable)
        self.table.setColumnWidth(0, 55)
        self.table.setColumnWidth(1, 48)
        self.table.setColumnWidth(2, 145)
        self.general_info, self.annotation_info = readonly(), readonly()
        self.info_tabs = QTabWidget()
        self.info_tabs.addTab(self.general_info, "General Info")
        self.info_tabs.addTab(self.annotation_info, "Sentence Info")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.info_tabs)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        self.find_button.clicked.connect(self.search_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        self.reset_button.clicked.connect(self.reset)
        self.export_button.clicked.connect(self.export_requested)
        self.model.checks_changed.connect(self.update_export_button)
        self.table.selectionModel().currentRowChanged.connect(self.selected)
        self.table.clicked.connect(self.clicked)
        self.set_busy(False)

    def structures(self):
        button = self.structures_button
        # FacetButton defers None for the live All Annotations filter. Syntax
        # must treat its visible None state as an empty next-search selection.
        if button.pending_none:
            return []
        return [key for key, title in STRUCTURES.items() if button.selected is None or title in button.selected]

    def reset(self):
        self.structures_button.choose_all()
        self.scope.setCurrentIndex(1)
        self.clear_results()

    def selected(self, current, _previous):
        if not self.table.mouse_selecting:
            self.clicked(current)

    def clicked(self, index):
        if index.isValid() and index.column() != 0:
            record = self.model.records[index.row()]
            self.annotation_info.setPlainText(sentence_details(record))
            self.record_selected.emit(record)

    def clear_results(self):
        self.model.clear()
        self.annotation_info.clear()
        self.results_cleared.emit()

    def update_export_button(self):
        self.export_button.setEnabled(not self.busy and bool(self.model.checked_rows))

    def set_busy(self, busy):
        self.busy = busy
        self.update_export_button()
        self.find_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        self.reset_button.setEnabled(not busy)
        self.scope.setEnabled(not busy)
        self.structures_button.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)


class SyntaxTestPage(QWidget):
    analyze_requested = Signal()
    examples_requested = Signal()
    cancel_requested = Signal()
    selection_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.examples = QComboBox()
        self.examples.addItem("Choose an example", None)
        for index, (name, _text, _expected) in enumerate(EXAMPLES):
            self.examples.addItem(name, index)
        self.selection_button = QPushButton("PDF Selected Text")
        row.addWidget(self.examples, 1)
        row.addWidget(self.selection_button)
        layout.addLayout(row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Enter English text to inspect sentence, token and rule analysis.")
        self.analyze_button, self.cancel_button = QPushButton("Analyze"), QPushButton("Cancel")
        self.run_button, self.clear_button = QPushButton("Run Examples"), QPushButton("Clear")
        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        for button in (self.analyze_button, self.cancel_button, self.run_button, self.clear_button):
            row.addWidget(button)
        controls_layout.addLayout(row)
        self.status = QLabel("Uses the same model and rules as Syntax. No PDF is needed.")
        self.status.setWordWrap(True)
        controls_layout.addWidget(self.status)
        self.output_tabs = QTabWidget()
        self.sentences, self.matches = readonly(), readonly()
        self.output_tabs.addTab(self.sentences, "Sentences")
        self.token_model = RecordsModel([(title, lambda r, k=key: r.get(k, "")) for title, key in (
            ("Sentence", "sentence"), ("Text", "text"), ("Lemma", "lemma"), ("POS", "pos"),
            ("Tag", "tag"), ("Morphology", "morph"), ("Dependency", "dep"), ("Head", "head"),
        )], self)
        self.token_table = table_for(self.token_model)
        self.output_tabs.addTab(self.token_table, "Tokens")
        self.output_tabs.addTab(self.matches, "Matches")
        self.case_model = RecordsModel([
            ("Test", lambda r: r["name"]), ("Expected", lambda r: ", ".join(r["expected"]) or "None"),
            ("Actual", lambda r: ", ".join(r["actual"]) or "None"),
            ("Result", lambda r: "PASS" if r["passed"] else "FAIL"),
        ], self)
        self.case_table = table_for(self.case_model)
        self.output_tabs.addTab(self.case_table, "Test Results")
        lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.addWidget(controls)
        lower_layout.addWidget(self.output_tabs, 1)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.input)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        self.examples.currentIndexChanged.connect(self.choose_example)
        self.analyze_button.clicked.connect(self.analyze_requested)
        self.run_button.clicked.connect(self.examples_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        self.selection_button.clicked.connect(self.selection_requested)
        self.clear_button.clicked.connect(self.clear)
        self.set_busy(False)

    def choose_example(self):
        index = self.examples.currentData()
        if index is not None:
            self.input.setPlainText(EXAMPLES[index][1])

    def clear_output(self):
        self.sentences.clear()
        self.matches.clear()
        self.token_model.clear()
        self.case_model.clear()

    def clear(self):
        self.input.clear()
        self.clear_output()

    def show_result(self, result):
        self.clear_output()
        sentences = result["sentences"]
        self.sentences.setPlainText("\n\n".join(f"{i}. {r['text']}" for i, r in enumerate(sentences, 1)))
        self.matches.setPlainText("\n\n---\n\n".join(sentence_details(r) for r in sentences))
        self.token_model.append([dict(token, sentence=i) for i, r in enumerate(sentences, 1) for token in r["tokens"]])
        self.case_model.append(result.get("cases", []))
        info = f"{result['model']} {result['model_version']} | spaCy {result['spacy_version']} | rules {result['rule_version']}"
        cases = result.get("cases", [])
        self.status.setText(info + (f" | {sum(c['passed'] for c in cases)} / {len(cases)} tests passed"
                                   if cases else f" | {len(sentences)} sentences"))

    def set_busy(self, busy):
        for widget in (self.input, self.examples, self.selection_button, self.analyze_button, self.run_button, self.clear_button):
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)


class TextAnalysisWidget(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(40)
        self.text = TextSearchWidget(self)
        self.syntax, self.test = SyntaxPage(self), SyntaxTestPage(self)
        self.addTab(self.text, "Text")
        self.addTab(self.syntax, "Syntax")
        self.addTab(self.test, "Test")
        self.setTabToolTip(0, "Search PDF body text by text block")
        self.setCurrentWidget(self.syntax)

    def apply_ui_contrast(self, contrast):
        self.text.apply_ui_contrast(contrast)
        for table in (self.syntax.table, self.test.token_table, self.test.case_table):
            table.setStyleSheet(annotation_table_contrast_stylesheet(contrast))
