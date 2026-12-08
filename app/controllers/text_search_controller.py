from __future__ import annotations

import re
from PySide6.QtCore import QObject, Slot
from PySide6.QtWidgets import QMessageBox
import pymupdf as fitz

from app.services.all_annotations_worker import file_version
from app.services.pdf_text_search import TextSearchWorker, compile_conditions
from app.services.retained_search_results import history


class TextSearchController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.view = None
        self.owner = None
        self.native_id = None
        self.version = None
        self.worker = None
        self.job_owner = None
        self.job_native_id = None
        self.cancelled = False
        self.last_text_location_key = None
        self.result_key = "text"
        self.pending_records = []
        self.pending_query = {}

    def bind(self, view):
        self.view = view
        view.search_requested.connect(self.find)
        view.cancel_requested.connect(self.cancel)
        view.record_selected.connect(self.select_record)
        view.results_cleared.connect(self.clear_result_location)
        self.refresh_context()

    def active_document(self):
        pane = self.window.reading_workspace.active
        return pane.document if pane.doc is not None and not pane.doc.is_closed else None

    def stop_markers(self):
        for pane in self.window.reading_workspace.panes:
            pane.canvas_controller.text_search_locator.stop()

    def refresh_context(self):
        if self.view is None:
            return
        owner = self.active_document()
        native_id = id(owner.doc) if owner is not None else None
        if owner is self.owner and native_id == self.native_id:
            self.view.find_button.setEnabled(owner is not None and self.worker is None)
            if owner is None:
                self.view.status.setText("No PDF open.")
            return
        self.cancel()
        self.stop_markers()
        changed_owner = owner is not self.owner
        self.owner, self.native_id = owner, native_id
        entry = history(self.window).get(self.result_key, owner)
        if changed_owner or entry is None:
            self.view.clear_results()
            if entry is not None:
                self.view.model.append(entry.records)
        history(self.window).hide(self.view)
        history(self.window).show(self.result_key, owner)
        try:
            self.version = file_version(owner.path) if owner is not None else None
        except OSError:
            self.version = None
        self.view.status.setText(f"{owner.path.name}: click Find to search body text." if owner else "No PDF open.")
        self.view.find_button.setEnabled(owner is not None and self.worker is None)

    @Slot()
    def find(self, query=None):
        self.refresh_context()
        if self.owner is None or self.worker is not None:
            return
        pane = self.window.reading_workspace.active
        document = self.owner
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        if pane.inline_freetext_editor.is_active():
            pane.inline_freetext_editor.accept_current()
        if document is not self.active_document():
            return
        conditions = query["conditions"] if query is not None else self.view.conditions()
        try:
            compile_conditions(conditions)
        except (ValueError, re.error) as exc:
            QMessageBox.warning(self.window, "Text Search", str(exc))
            return
        if (getattr(document.doc, "_pdfreader_body_text_deleted", False)
                or getattr(document.doc, "_pdfreader_vector_deleted", False)
                or getattr(document.doc, "_pdfreader_text_search_body_changed", False)):
            QMessageBox.warning(self.window, "Text Search", "正文存在未保存修改，请先保存 PDF 后再搜索，以免结果与页面不一致。")
            return
        if (self.window.index_management_controller.applying or self.window.index_management_controller.preparing
                or self.window.reindex_thread is not None or self.window.bulk_annotation_controller.busy
                or self.window.pdf_file_controller.busy):
            self.view.status.setText("Wait for the current PDF operation to finish before searching.")
            return
        try:
            if self.version is None or file_version(document.path) != self.version:
                raise ValueError("The PDF changed on disk. Reopen it before searching.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, "Text Search", str(exc))
            return
        pages = [pane.page_index] if self.view.scope.currentData() == "current_page" else None
        if query is not None:
            pages = query["pages"]
        mode = query["mode"] if query is not None else self.view.include_mode_combo.currentData()
        self.pending_query = dict(conditions=conditions, pages=pages, mode=mode)
        self.pending_records = []
        self.stop_markers()
        if not history(self.window).has(self.result_key, document):
            self.view.clear_results()
        self.view.status.setText(f"Searching {document.path.name}" + (f" — page {pages[0] + 1}" if pages else " — Document"))
        self.view.set_busy(True)
        self.job_owner, self.job_native_id, self.cancelled = document, id(document.doc), False
        worker = self.worker = TextSearchWorker(document.path, conditions, mode,
                                                pages, self, version=self.version)
        worker.batch.connect(self.receive_batch)
        worker.progress.connect(self.progress)
        worker.completed.connect(self.completed)
        worker.failed.connect(self.failed)
        worker.finished.connect(self.finished)
        worker.start()
        self.window.record_recent_search_terms([condition["text"] for condition in conditions])

    def valid_job(self):
        return bool(not self.cancelled and self.job_owner is self.owner and self.owner is not None
                    and self.owner is self.active_document() and self.owner.doc is not None
                    and not self.owner.doc.is_closed and id(self.owner.doc) == self.job_native_id)

    @Slot(object)
    def receive_batch(self, records):
        if self.valid_job():
            self.pending_records.extend(records)

    @Slot(int, int, int)
    def progress(self, page, total, results):
        if self.valid_job():
            self.view.progress.setRange(0, total)
            self.view.progress.setValue(page)
            self.view.status.setText(f"Searched {page} / {total} pages; {results} matching text blocks")

    @Slot(object)
    def completed(self, result):
        if not self.valid_job():
            return
        self.view.clear_results()
        self.view.model.append(self.pending_records)
        history(self.window).commit(self.result_key, self.owner, self.view, self.pending_records, self.pending_query)
        if result["text_pages"] == 0:
            self.view.status.setText("No extractable body text in the searched pages. Image-only pages require OCR; OCR is not included.")
        else:
            self.view.status.setText(f"Found {result['blocks']} matching text blocks in {result['pages']} searched pages.")

    @Slot(str)
    def failed(self, error):
        if self.valid_job():
            if not history(self.window).has(self.result_key, self.owner):
                self.view.clear_results()
            self.view.status.setText("Search failed: " + error)
            self.window.log_debug("Text Search: " + error)

    @Slot()
    def finished(self):
        worker = self.worker
        self.pending_records = []
        self.worker, self.job_owner, self.job_native_id = None, None, None
        if worker is not None:
            worker.deleteLater()
        if self.view is not None:
            self.view.set_busy(False)
            self.view.find_button.setEnabled(self.active_document() is not None)

    @Slot()
    def cancel(self):
        if self.worker is not None:
            self.cancelled = True
            self.worker.requestInterruption()
            if self.view is not None:
                self.view.status.setText("Search cancelled. Click Find to search again.")
                if not history(self.window).has(self.result_key, self.owner):
                    self.view.clear_results()

    def before_save(self, document):
        if self.job_owner is document and self.worker is not None:
            self.cancel()
            self.worker.wait(2500)
        if document is self.owner and self.view is not None:
            self.stop_markers()

    def after_save(self, document):
        if document is self.owner:
            self.native_id = id(document.doc)
            try:
                self.version = file_version(document.path)
            except OSError:
                self.version = None

    def body_changed(self, document):
        if document is None or document.doc is None:
            return
        document.doc._pdfreader_text_search_body_changed = True
        history(self.window).note_mutation(document, body=True)
        if document is self.owner:
            self.cancel()
            self.stop_markers()
            if self.view is not None:
                if not history(self.window).has(self.result_key, document):
                    self.view.clear_results()
                self.view.status.setText("Body text changed. Save the PDF before searching again.")

    @Slot(object)
    def select_record(self, record):
        if (record is None or self.owner is None or self.owner is not self.active_document()
                or self.owner.doc is None or self.owner.doc.is_closed or id(self.owner.doc) != self.native_id):
            return
        if not history(self.window).valid_text_location(getattr(self, "result_key", "text"), self.owner):
            return
        pane = self.window.reading_workspace.active
        if pane.body_text_controller.enabled:
            self.view.status.setText("Exit Editing before locating a text search result.")
            return
        key = (id(pane), id(pane.session), id(self.owner), self.native_id, id(record))
        if key == self.last_text_location_key:
            if pane.view_mode != "continuous" and pane.page_index != record["page_index"]:
                self.view.status.setText(f"Result is on page {record['page_index'] + 1}; repeated clicks do not change pages.")
                return
            self.stop_markers()
            pane.canvas_controller.text_search_locator.show(record["page_index"], record["hit_rects"])
            return True
        document = self.owner
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        if pane.inline_freetext_editor.is_active():
            pane.inline_freetext_editor.accept_current()
        if document is not self.active_document():
            return
        try:
            pane.record_view_location_before_navigation()
            pane.annotation_controller.clear_tool_interaction()
            pane.annotation_controller.select_annotation(None)
            self.stop_markers()
            page_index, rects = record["page_index"], record["hit_rects"]
            first = fitz.Rect(rects[0]) * pane.doc[page_index].rotation_matrix
            if pane.view_mode == "continuous":
                pane.canvas_controller.scroll_continuous_rect_into_view(page_index, first)
            else:
                if pane.page_index != page_index:
                    pane.page_index = page_index
                    pane.render_page(preserve_selection=False)
                    pane.sync_page_spin()
                pane.view.centerOn(pane.canvas_controller.scene_rect(first).center())
            pane.canvas_controller.text_search_locator.show(page_index, rects)
            pane.update_current_recent_page()
            pane.statusBar().showMessage("Text Search: temporary marks only; no PDF annotation created.", 6000)
            self.last_text_location_key = key
            return True
        except Exception as exc:
            self.window.show_error("Locate Text Search Result", exc)

    def clear_result_location(self):
        self.last_text_location_key = None

    def shutdown(self):
        self.cancel()
        self.stop_markers()
        if self.worker is not None:
            self.worker.wait(2500)
