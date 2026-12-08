from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from app.controllers.text_search_controller import TextSearchController
from app.services.all_annotations_worker import file_version
from app.services.pdf_text_extract import selected_text_from_rects
from app.services.syntax_worker import SyntaxService
from app.services.syntax_debug import write_debug_report
from app.services.retained_search_results import history


class SyntaxAnalysisController(TextSearchController):
    """Reuse text-result navigation, with a persistent analysis service."""

    def __init__(self, window):
        super().__init__(window)
        self.result_key = "syntax"
        self.panel = None
        self.service = SyntaxService(self)
        self.service.message_received.connect(self.handle_event)
        self.job_id = None
        self.job_kind = None
        self.job_page = None
        self.accept_results = False
        self.export_context = {}
        self.last_location_key = None

    def bind(self, panel):
        self.panel, self.view = panel, panel.syntax
        self.view.search_requested.connect(self.find)
        self.view.cancel_requested.connect(self.cancel)
        self.view.record_selected.connect(self.select_record)
        self.view.export_requested.connect(self.export_debug_info)
        self.view.results_cleared.connect(self.clear_debug_state)
        self.view.reset_button.clicked.connect(lambda: history(self.window).forget("syntax", self.owner))
        panel.test.analyze_requested.connect(self.analyze_test)
        panel.test.examples_requested.connect(self.run_examples)
        panel.test.cancel_requested.connect(self.cancel)
        panel.test.selection_requested.connect(self.use_selected_text)
        self.refresh_context()

    def refresh_context(self):
        if self.view is None:
            return
        owner = self.active_document()
        native_id = id(owner.doc) if owner is not None else None
        if owner is not self.owner or native_id != self.native_id:
            if self.job_kind == "pdf":
                self.cancel()
            self.stop_markers()
            changed_owner = owner is not self.owner
            self.owner, self.native_id = owner, native_id
            entry = history(self.window).get("syntax", owner)
            if changed_owner or entry is None:
                self.view.clear_results()
                if entry is not None:
                    self.view.model.append(entry.records)
                    self.export_context = getattr(entry, "export_context", {})
            history(self.window).hide(self.view)
            history(self.window).show("syntax", owner)
            try:
                self.version = file_version(owner.path) if owner else None
            except OSError:
                self.version = None
            self.view.status.setText("Click Search to analyze the active PDF." if owner else "No PDF open.")
            self.update_general()
        self.view.find_button.setEnabled(owner is not None and self.job_id is None)

    def update_general(self, result=None):
        if self.view is None:
            return
        text = f"File: {self.owner.path.name}\nPath: {self.owner.path}" if self.owner else "No PDF open."
        text += "\nEnglish only; annotations excluded. Sentences do not span pages."
        text += "\nReading order and sentence boundaries depend on PDF extraction and the model."
        if result:
            text += (f"\nScope: {self.job_scope}\nPages: {result['pages']}\nText pages: {result['text_pages']}"
                     f"\nAnalyzed sentences: {result['sentences']}\nMatching sentences: {result['matches']}"
                     f"\nMatching structures: {result['constructions']}"
                     f"\nModel: {result['model']} {result['model_version']}"
                     f"\nspaCy: {result['spacy_version']}\nRules: {result['rule_version']}")
        self.view.general_info.setPlainText(text)

    def operations_blocked(self):
        window = self.window
        return (window.index_management_controller.applying or window.index_management_controller.preparing
                or window.reindex_thread is not None or window.bulk_annotation_controller.busy
                or window.pdf_file_controller.busy)

    def find(self, query=None):
        self.refresh_context()
        if self.owner is None or self.job_id is not None:
            return
        document = self.owner
        pane = self.window.reading_workspace.active
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        if pane.inline_freetext_editor.is_active():
            pane.inline_freetext_editor.accept_current()
        if document is not self.active_document():
            return
        structures = query["structures"] if query is not None else self.view.structures()
        try:
            if not structures:
                raise ValueError("Select at least one structure.")
            if self.operations_blocked():
                raise ValueError("Wait for the current PDF operation to finish.")
            if any(getattr(document.doc, name, False) for name in (
                "_pdfreader_body_text_deleted", "_pdfreader_vector_deleted", "_pdfreader_text_search_body_changed"
            )):
                raise ValueError("Body content has unsaved changes. Save the PDF before analyzing.")
            if self.version is None or file_version(document.path) != self.version:
                raise ValueError("PDF changed on disk. Reopen it before analyzing.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, "Syntax", str(exc))
            return
        pages = [pane.page_index] if self.view.scope.currentData() == "current_page" else None
        if query is not None:
            pages = query["pages"]
        self.pending_query = dict(structures=list(structures), pages=pages)
        self.pending_records = []
        self.job_scope = f"Page {pane.page_index + 1}" if pages is not None else "Document"
        if not history(self.window).has("syntax", document):
            self.view.clear_results()
        self.stop_markers()
        self.update_general()
        self.job_owner, self.job_native_id = document, id(document.doc)
        self.pending_export_context = dict(
            pdf_name=document.path.name, pdf_path=str(document.path), file_version=list(self.version),
            searched_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            scope=self.job_scope, page_indices=pages, selected_structures=list(structures),
        )
        self.start_job(dict(kind="pdf", path=str(document.path), version=self.version, pages=pages, structures=structures))

    def start_job(self, request):
        self.job_kind = request["kind"]
        self.job_page = self.view if self.job_kind == "pdf" else self.panel.test
        self.accept_results = True
        self.view.set_busy(True)
        self.panel.test.set_busy(True)
        # Both pages share one service; only the active job has a Cancel button.
        self.view.cancel_button.setEnabled(self.job_kind == "pdf")
        self.panel.test.cancel_button.setEnabled(self.job_kind != "pdf")
        self.job_page.status.setText("Preparing analysis...")
        try:
            self.job_id = self.service.submit(request)
        except Exception as exc:
            self.job_page.status.setText(str(exc))
            self.finish_job()

    def analyze_test(self):
        if self.job_id is not None:
            return
        text = self.panel.test.input.toPlainText()
        if not text.strip():
            self.panel.test.status.setText("Enter English text first.")
            return
        if len(text) > 200000:
            self.panel.test.status.setText("Test input is limited to 200,000 characters; use Syntax for a PDF.")
            return
        self.panel.test.clear_output()
        self.start_job(dict(kind="text", text=text))

    def run_examples(self):
        if self.job_id is None:
            self.panel.test.clear_output()
            self.start_job(dict(kind="examples"))

    def use_selected_text(self):
        pane = self.window.reading_workspace.active
        if pane.doc is None or not pane.text_selection_rects:
            self.panel.test.status.setText("Select PDF body text first.")
            return
        page_index = pane.text_selection_page_index if pane.text_selection_page_index is not None else pane.page_index
        try:
            text = selected_text_from_rects(pane.doc[page_index], pane.text_selection_rects)
            self.panel.test.input.setPlainText(text)
            self.panel.test.status.setText("Selected body text copied to Test. Click Analyze.")
        except Exception as exc:
            self.panel.test.status.setText("Unable to read selected text: " + str(exc))

    def valid_job(self):
        if not self.accept_results or self.job_id is None:
            return False
        if self.job_kind != "pdf":
            return True
        return (self.job_owner is self.owner and self.owner is self.active_document() and self.owner is not None
                and self.owner.doc is not None and not self.owner.doc.is_closed
                and id(self.owner.doc) == self.job_native_id)

    def handle_event(self, job, kind, data):
        if job != self.job_id:
            return
        if kind == "finished":
            self.finish_job()
            return
        if not self.valid_job():
            return
        if kind == "batch":
            self.pending_records.extend(data)
        elif kind == "status":
            self.job_page.status.setText(data)
        elif kind == "progress":
            page, total, count = data
            if self.job_kind == "pdf":
                self.view.progress.setRange(0, total)
                self.view.progress.setValue(page)
                self.view.status.setText(f"Analyzed {page} / {total} pages; {count} matching sentences")
            else:
                self.job_page.status.setText(f"Tested {page} / {total} examples")
        elif kind == "done":
            if self.job_kind == "pdf":
                self.view.clear_results()
                self.view.model.append(self.pending_records)
                self.export_context = self.pending_export_context
                history(self.window).commit("syntax", self.owner, self.view, self.pending_records, self.pending_query)
                self.export_context.update(data)
                history(self.window).get("syntax", self.owner).export_context = dict(self.export_context)
                self.update_general(data)
                self.view.status.setText(f"{data['matches']} matching sentences; {data['constructions']} structures."
                                         if data["text_pages"] else "No extractable body text. OCR is not included.")
            else:
                self.panel.test.show_result(data)
        elif kind == "error":
            if self.job_kind == "pdf":
                if not history(self.window).has("syntax", self.owner):
                    self.view.clear_results()
            else:
                self.panel.test.clear_output()
            self.job_page.status.setText("Analysis failed: " + data)
            self.window.log_debug("Syntax analysis: " + data)

    def finish_job(self):
        self.pending_records = []
        self.job_id = self.job_kind = self.job_page = self.job_owner = self.job_native_id = None
        self.accept_results = False
        if self.panel is not None:
            self.view.set_busy(False)
            self.panel.test.set_busy(False)
            self.refresh_context()

    def cancel(self):
        if self.job_id is not None:
            self.accept_results = False
            self.service.cancel()
            self.job_page.status.setText("Analysis cancelled.")
            if self.job_kind == "pdf":
                if not history(self.window).has("syntax", self.owner):
                    self.view.clear_results()

    def before_save(self, document):
        if self.job_owner is document and self.job_kind == "pdf":
            self.cancel()
            if not self.service.cancel_and_wait():
                raise RuntimeError("The PDF analysis reader has not stopped. Please retry saving.")
        if document is self.owner and self.view is not None:
            self.stop_markers()
            self.update_general()

    def after_save(self, document):
        super().after_save(document)

    def body_changed(self, document):
        history(self.window).note_mutation(document, body=True)
        if document is self.owner and self.view is not None:
            if self.job_kind == "pdf":
                self.cancel()
            self.stop_markers()
            if not history(self.window).has("syntax", document):
                self.view.clear_results()
            self.view.status.setText("Body content changed. Save the PDF before analyzing again.")
            self.update_general()

    def select_record(self, record):
        if (record is None or self.owner is None or self.owner is not self.active_document()
                or self.owner.doc is None or self.owner.doc.is_closed or id(self.owner.doc) != self.native_id):
            return
        if not history(self.window).valid_text_location("syntax", self.owner):
            return
        try:
            if file_version(self.owner.path) != self.version:
                self.view.status.setText("PDF changed on disk. Reopen and analyze again.")
                return
        except OSError:
            return
        pane = self.window.reading_workspace.active
        key = (id(pane), id(pane.session), id(self.owner), self.native_id, id(record))
        if key == self.last_location_key:
            if pane.body_text_controller.enabled:
                self.view.status.setText("Exit Editing before locating a syntax result.")
                return
            if pane.view_mode != "continuous" and pane.page_index != record["page_index"]:
                self.view.status.setText(f"Result is on page {record['page_index'] + 1}; repeated clicks do not change pages.")
                return
            self.stop_markers()
            pane.canvas_controller.text_search_locator.show(record["page_index"], record["hit_rects"])
            return
        if super().select_record(record):
            self.last_location_key = key

    def clear_debug_state(self):
        self.clear_result_location()
        self.export_context = {}
        self.last_location_key = None

    def export_debug_info(self):
        if self.view is None or self.job_id is not None:
            return
        records = self.view.model.checked_records()
        if not records or not self.export_context:
            return
        # Freeze everything before opening a modal file chooser: document and
        # input changes must not rewrite the provenance of these results.
        context = dict(self.export_context)
        source = Path(context["pdf_path"])
        path, _filter = QFileDialog.getSaveFileName(
            self.window, "Export Syntax Debug Info", str(source.with_suffix(".syntax-debug.md")),
            "Markdown files (*.md)",
        )
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".md")
        try:
            write_debug_report(target, records, context)
        except Exception as exc:
            self.window.show_error("Export Syntax Debug Info", exc)
            return
        message = f"Exported {len(records)} syntax results: {target}"
        self.window.statusBar().showMessage(message, 10000)
        self.window.log_debug(message)

    def dock_visibility_changed(self, visible):
        if not visible:
            # Qt also reports false for an obscured tabified dock; only an
            # explicitly hidden/closed dock should cancel a job.
            dock = self.window.text_analysis_dock
            if dock is not None and dock.isHidden():
                self.cancel()

    def shutdown(self):
        self.cancel()
        self.stop_markers()
        self.service.shutdown()
