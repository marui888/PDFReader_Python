"""Shared Including query controls; result views and execution stay independent."""
import json
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton
from app.widgets.recent_term_input import RecentTermLineEdit
from app.widgets.term_options import term_checkbox, update_regex_options


class IncludingQueryMixin:
    query_kind = "pdf_text_search"
    query_title = "Text Search Query"
    query_filename = "TextSearch.PdfTextSearch.json"

    def build_query_controls(self, layout):
        self.include_mode_combo = QComboBox()
        self.include_mode_combo.addItem("AND", "and")
        self.include_mode_combo.addItem("OR", "or")
        self.include_inputs = [RecentTermLineEdit(self) for _ in range(4)]
        self.whole_checks = [term_checkbox("Whole word") for _ in range(4)]
        self.regex_checks = [term_checkbox("Regular expression") for _ in range(4)]
        self.case_checks = [term_checkbox("Case sensitive") for _ in range(4)]
        self.clear_button, self.save_button, self.load_button = QPushButton("Clear"), QPushButton("Save"), QPushButton("Load")
        self.save_button.setToolTip("Save query conditions")
        self.load_button.setToolTip("Load query conditions; click Find to apply")
        self.scope = QComboBox()
        self.scope.addItem("Page", "current_page")
        self.scope.addItem("Document", "current_document")
        self.scope.setCurrentIndex(1)
        self.find_button, self.cancel_button = QPushButton("Find"), QPushButton("Cancel")
        header = QHBoxLayout()
        header.addWidget(QLabel("Including:"))
        header.addWidget(self.include_mode_combo)
        for button in (self.clear_button, self.save_button, self.load_button):
            header.addWidget(button)
        layout.addLayout(header)
        for start in (0, 2):
            row = QHBoxLayout()
            row.setSpacing(2)
            for index in (start, start + 1):
                self.include_inputs[index].setPlaceholderText(f"term{index + 1}")
                self.whole_checks[index].setToolTip("whole word")
                self.regex_checks[index].setToolTip("regular expression")
                row.addWidget(self.include_inputs[index], 1)
                row.addWidget(self.whole_checks[index])
                row.addWidget(self.regex_checks[index])
                row.addWidget(self.case_checks[index])
                self.regex_checks[index].toggled.connect(lambda checked, i=index: self.regex_toggled(i, checked))
                self.include_inputs[index].returnPressed.connect(self.search_requested)
            layout.addLayout(row)
        controls = QHBoxLayout()
        for widget in (self.scope, self.find_button, self.cancel_button):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.query_controls_row = controls
        self.find_button.clicked.connect(self.search_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        self.clear_button.clicked.connect(self.clear_terms)
        self.save_button.clicked.connect(self.save_query)
        self.load_button.clicked.connect(self.load_query)

    def regex_toggled(self, index, checked):
        update_regex_options(self.whole_checks[index], self.case_checks[index], checked)

    def conditions(self):
        return [dict(text=edit.text().strip(), whole_word=whole.isChecked() and not regex.isChecked(), regex=regex.isChecked(),
                     case_sensitive=case.isChecked() and not regex.isChecked())
                for edit, whole, regex, case in zip(self.include_inputs, self.whole_checks, self.regex_checks, self.case_checks) if edit.text().strip()]

    def clear_terms(self):
        for edit, whole, regex in zip(self.include_inputs, self.whole_checks, self.regex_checks):
            edit.clear()
            whole.setChecked(False)
            regex.setChecked(False)
        for case in self.case_checks:
            case.setChecked(False)

    def query_state(self):
        return dict(kind=self.query_kind, version=1, include_mode=self.include_mode_combo.currentData(),
                    include_terms=[edit.text() for edit in self.include_inputs],
                    include_whole_words=[check.isChecked() for check in self.whole_checks],
                    include_case_sensitive=[check.isChecked() for check in self.case_checks],
                    include_regexes=[check.isChecked() for check in self.regex_checks], scope=self.scope.currentData())

    def apply_query_state(self, state):
        if not isinstance(state, dict):
            raise ValueError("The query file must contain an object.")
        fields = ("include_terms", "include_whole_words", "include_regexes", "include_case_sensitive")
        if any(not isinstance(state.get(key, []), list) for key in fields):
            raise ValueError("Invalid Including conditions in the query file.")
        for controls, key in ((self.include_inputs, fields[0]), (self.whole_checks, fields[1]), (self.regex_checks, fields[2]),
                              (self.case_checks, fields[3])):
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
        path, _ = QFileDialog.getSaveFileName(self, f"Save {self.query_title}", self.query_filename, "JSON Files (*.json)")
        if path:
            try:
                target = Path(path)
                if target.suffix.lower() != ".json":
                    target = target.with_name(target.name + ".json")
                target.write_text(json.dumps(self.query_state(), ensure_ascii=False, indent=2), encoding="utf-8")
                self.status.setText(f"Saved query: {target.name}")
            except Exception as exc:
                QMessageBox.critical(self, f"Save {self.query_title}", str(exc))

    def load_query(self):
        path, _ = QFileDialog.getOpenFileName(self, f"Load {self.query_title}", "", "JSON Files (*.json)")
        if path:
            try:
                self.apply_query_state(json.loads(Path(path).read_text(encoding="utf-8")))
                self.status.setText(f"Loaded query: {Path(path).name}")
            except Exception as exc:
                QMessageBox.critical(self, f"Load {self.query_title}", str(exc))

