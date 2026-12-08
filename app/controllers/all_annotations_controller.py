from __future__ import annotations

from time import monotonic

from PySide6.QtCore import QObject, QTimer, Slot
from PySide6.QtWidgets import QMessageBox

from app.repositories.annotation_repository import AnnotationRepository
from app.services.all_annotations_data import AllAnnotationsState, annotation_record, record_key
from app.services.all_annotations_worker import AllAnnotationsWorker, file_version
from app.services.retained_search_results import history


class AllAnnotationsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.view = None
        self.owner = None
        self.worker = None
        self.job_owner = None
        self.job_native_id = None
        self.job_cancelled = False
        self.pending_pages = set()
        self.page_reader = None
        self.page_repository = None
        self.page_buffer = []
        self.loading_records = []
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.refresh_changed_pages)

    def bind(self, view):
        self.view = view
        view.load_requested.connect(self.load)
        view.cancel_requested.connect(self.cancel)
        view.record_selected.connect(self.select_record)
        self.refresh_context()

    def active_document(self):
        pane = self.window.reading_workspace.active
        return pane.document if pane.doc is not None and not pane.doc.is_closed else None

    def state(self, document):
        if document.all_annotations_state is None:
            document.all_annotations_state = AllAnnotationsState(id(document.doc), source_version=self.disk_version(document))
        state = document.all_annotations_state
        if state.native_id != id(document.doc):
            if not history(self.window).has("all", document):
                self.invalidate(document, "PDF reopened. Click Load All to reload.")
            state.native_id = id(document.doc)
            state.source_version = self.disk_version(document)
        return state

    @staticmethod
    def disk_version(document):
        try:
            return file_version(document.path)
        except OSError:
            return None

    def close_page_reader(self):
        self.refresh_timer.stop()
        if self.page_reader is not None:
            self.page_reader.close()
        self.page_reader = None
        self.page_repository = None
        self.page_buffer = []
        self.pending_pages.clear()

    def refresh_context(self):
        if self.view is None:
            return
        current = self.active_document()
        if current is self.owner:
            if current is not None:
                self.state(current)
            self.view.load_button.setEnabled(current is not None and self.worker is None)
            if current is None:
                self.view.set_status("No PDF open.")
            return
        if self.owner is not None:
            old_state = self.state(self.owner)
            old_state.filters = self.view.options()
            old_state.pending_pages.update(self.pending_pages)
            if self.page_reader is not None:
                old_state.pending_pages.add(self.refreshing_page)
        self.close_page_reader()
        if self.worker is not None:
            self.cancel()
        self.owner = current
        history(self.window).hide(self.view)
        self.view.set_records([])
        if current is None:
            self.view.set_file("")
            self.view.set_status("No PDF open.")
            self.view.load_button.setEnabled(False)
            return
        state = self.state(current)
        self.view.set_file(current.path)
        self.view.restore_filters(state.filters, len(current.doc))
        self.view.set_records(state.records)
        self.view.set_status(state.message)
        history(self.window).show("all", current)
        self.view.load_button.setEnabled(self.worker is None)
        if state.loaded and state.pending_pages:
            self.pending_pages.update(state.pending_pages)
            state.pending_pages.clear()
            self.refresh_timer.start(1)
        self.sync_selection()

    @Slot()
    def load(self):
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
        if document.is_dirty:
            answer = QMessageBox.question(
                self.window, "Load All",
                "当前 PDF 有未保存修改。是否先执行增量保存，再读取全部注释？\n"
                "若文档需要完整重写，请取消并手动保存后再加载。",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Save or not pane.document_controller.save_incremental():
                return
            if document is not self.active_document() or document.is_dirty:
                return
        if (self.window.index_management_controller.applying or self.window.index_management_controller.preparing
                or self.window.reindex_thread is not None or self.window.bulk_annotation_controller.busy
                or self.window.pdf_file_controller.busy):
            self.view.set_status("Wait for the current PDF operation to finish before loading.")
            return
        state = self.state(document)
        if state.source_version is not None and state.source_version != self.disk_version(document):
            if history(self.window).has("all", document):
                self.view.set_status("The PDF changed on disk. Reopen the PDF before loading its annotations.")
            else:
                self.invalidate(document, "The PDF changed on disk. Reopen the PDF before loading its annotations.")
            return
        self.close_page_reader()
        state = self.state(document)
        state.filters = self.view.options()
        self.loading_records = []
        if not history(self.window).has("all", document):
            state.records, state.loaded = [], False
        state.pending_pages.clear()
        state.message = "Loading all annotations…"
        if not history(self.window).has("all", document):
            self.view.set_records([])
        self.view.set_status(state.message)
        self.view.set_busy(True)
        self.job_owner, self.job_native_id, self.job_cancelled = document, id(document.doc), False
        worker = self.worker = AllAnnotationsWorker(document.path, self, version=state.source_version)
        worker.batch.connect(self.receive_batch)
        worker.progress.connect(self.receive_progress)
        worker.completed.connect(self.completed)
        worker.failed.connect(self.failed)
        worker.finished.connect(self.finished)
        worker.start()

    def valid_job(self):
        return bool(not self.job_cancelled and self.job_owner is self.owner
                    and self.owner is self.active_document() and self.owner.doc is not None
                    and not self.owner.doc.is_closed and id(self.owner.doc) == self.job_native_id)

    @Slot(object)
    def receive_batch(self, records):
        if self.valid_job():
            self.loading_records.extend(records)

    @Slot(int, int, int)
    def receive_progress(self, page, total, count):
        if self.valid_job():
            self.view.progress.setRange(0, total)
            self.view.progress.setValue(page)
            self.view.set_status(f"Read page {page} / {total}; {count} annotations")

    @Slot(object)
    def completed(self, warnings):
        if not self.valid_job():
            return
        state = self.state(self.owner)
        state.records = self.loading_records
        state.loaded = True
        self.view.set_records(state.records)
        state.message = f"Loaded {len(state.records)} annotations."
        if warnings:
            state.message += f" {len(warnings)} read warnings; see Debug Log."
            for warning in warnings:
                self.window.log_debug("All Annotations: " + warning)
        self.view.set_status(state.message)
        self.view.refresh_facets()
        self.view.apply_filters()
        self.sync_selection()
        history(self.window).commit("all", self.owner, self.view, state.records, {})

    @Slot(str)
    def failed(self, message):
        if self.valid_job():
            if not history(self.window).has("all", self.owner):
                self.invalidate(self.owner, "Loading failed: " + message)
            else:
                self.view.set_status("Loading failed: " + message)
            self.window.log_debug("All Annotations: " + message)

    @Slot()
    def finished(self):
        worker = self.worker
        self.loading_records = []
        self.worker, self.job_owner, self.job_native_id = None, None, None
        if worker is not None:
            worker.deleteLater()
        if self.view is not None:
            self.view.set_busy(False)
            self.view.load_button.setEnabled(self.active_document() is not None)

    @Slot()
    def cancel(self):
        if self.worker is None:
            return
        self.job_cancelled = True
        self.worker.requestInterruption()
        if self.job_owner is not None:
            state = self.job_owner.all_annotations_state
            if state is not None and not state.loaded:
                state.records = []
                state.message = "Loading cancelled. Click Load All to retry."
                if self.job_owner is self.owner and self.view is not None:
                    self.view.set_records([])
                    self.view.set_status(state.message)

    def invalidate(self, document, message):
        if self.job_owner is document:
            self.cancel()
        state = document.all_annotations_state
        if state is not None:
            state.records, state.loaded, state.message = [], False, message
            state.pending_pages.clear()
        if document is self.owner:
            self.close_page_reader()
            if self.view is not None:
                self.view.set_records([])
                self.view.set_status(message)

    def before_save(self, document):
        if document is None:
            return
        if self.job_owner is document and self.worker is not None:
            self.cancel()
            self.worker.wait(2500)
        self.close_page_reader()
        if not history(self.window).has("all", document):
            self.invalidate(document, "PDF save/reopen requested. Click Load All to reload.")

    def after_save(self, document):
        state = document.all_annotations_state
        if state is not None:
            # Called only when the actual native Document changed, including
            # the unlikely case where Python reused its numeric object id.
            state.native_id = id(document.doc)
            state.source_version = self.disk_version(document)

    def note_mutation(self, pane):
        document = pane.document
        if document is None:
            return
        history(self.window).note_mutation(document)
        if history(self.window).get("all", document) is not None:
            self.close_page_reader()
            if self.job_owner is document and self.worker is not None:
                self.cancel()
            return
        pages = getattr(pane.doc, "_pdfreader_annotation_changed_pages", set())
        changed = set(pages)
        pages.clear()
        changed.add(pane.page_index)
        if self.job_owner is document and self.worker is not None:
            self.invalidate(document, "PDF edited during loading. Save and click Load All again.")
            return
        state = document.all_annotations_state
        if state is None or not state.loaded:
            return
        if document is not self.owner:
            state.pending_pages.update(changed)
            return
        if self.page_reader is not None:
            self.page_reader.close()
            self.page_reader = None
            self.pending_pages.add(self.refreshing_page)
        self.pending_pages.update(changed)
        self.refresh_timer.start(60)

    @Slot()
    def refresh_changed_pages(self):
        document = self.owner
        if document is None or document is not self.active_document():
            self.close_page_reader()
            return
        state = self.state(document)
        if not state.loaded:
            return
        if self.page_reader is None:
            if not self.pending_pages:
                return
            self.refreshing_page = self.pending_pages.pop()
            self.page_buffer = []
            self.page_repository = AnnotationRepository(document.doc)
            self.page_reader = self.page_repository.iter_page_annotations(self.refreshing_page)
        deadline = monotonic() + 0.008
        try:
            while monotonic() < deadline:
                annot = next(self.page_reader)
                self.page_buffer.append(annotation_record(self.page_repository.annotation_to_model(self.refreshing_page, annot)))
        except StopIteration:
            state.records = [r for r in state.records if r["page_index"] != self.refreshing_page] + self.page_buffer
            self.page_reader, self.page_buffer, self.page_repository = None, [], None
            state.message = f"Loaded {len(state.records)} annotations (including current unsaved edits)."
            self.view.set_status(state.message)
            self.view.set_records(state.records)
            self.sync_selection()
        except Exception as exc:
            self.invalidate(document, f"Annotation update failed. Reload: {exc}")
            return
        if self.page_reader is not None or self.pending_pages:
            self.refresh_timer.start(1)

    def sync_selection(self):
        entry = history(self.window).get("all", self.owner)
        if entry is not None and entry.dirty:
            return
        if self.view is None or self.owner is None or self.owner is not self.active_document():
            return
        pane = self.window.reading_workspace.active
        model = pane.annotation_model_map.get(pane.selected_annotation_id)
        key = (model.page_index, model.xref) if model is not None else None
        self.state(self.owner).selected = key
        self.view.select_key(key)

    @Slot(object)
    def select_record(self, record):
        if record is None or self.owner is None or not self.state(self.owner).loaded:
            return
        pane = self.window.reading_workspace.active
        if pane.body_text_controller.enabled:
            self.view.set_status("Exit Editing before selecting an annotation.")
            self.sync_selection()
            return
        document = self.owner
        if document is not self.active_document():
            return
        entry = history(self.window).get("all", document)
        if entry is not None and entry.dirty:
            try:
                page = document.doc[record["page_index"]]
                annot = page.load_annot(record["xref"])
                if annot is None:
                    raise ValueError("missing annotation")
                live = annotation_record(pane.annotation_repo.annotation_to_model(record["page_index"], annot))
                if any(live.get(key) != record.get(key) for key in ("app_type", "text", "rect", "creation_date")):
                    raise ValueError("changed annotation")
            except Exception:
                self.view.set_status("目标注释已修改或删除，请重新 Load All。")
                return
        page_index, xref = record_key(record)
        current = pane.annotation_model_map.get(pane.selected_annotation_id)
        if current is not None and (current.page_index, current.xref) == (page_index, xref):
            pane.canvas_controller.annotation_locator.show(current)
            return
        if not pane.annotation_controller.confirm_pending_props_text():
            self.sync_selection()
            return
        if pane.inline_freetext_editor.is_active():
            pane.inline_freetext_editor.accept_current()
        if document is not self.active_document():
            return
        page_index, xref = record_key(record)
        try:
            # Resolve from the live document, never from a child-process object.
            page = pane.doc[page_index]
            annot = page.load_annot(xref)
            if annot is None:
                raise RuntimeError("This annotation no longer exists. Reload the list.")
            target = pane.annotation_repo.annotation_to_model(page_index, annot)
            if pane.view_mode == "continuous":
                model = target
                pane.canvas_controller.scroll_continuous_rect_into_view(page_index, model.rect)
                pane.annotation_model_map[model.id] = model
                pane.annotation_controller.select_annotation(model.id, center_on=False)
            else:
                if pane.page_index != page_index:
                    pane.page_index = page_index
                    pane.render_page(preserve_selection=False)
                    pane.sync_page_spin()
                pane.select_annotation_by_xref(xref, render_page=False)
                model = pane.annotation_model_map.get(pane.selected_annotation_id)
                if model is not None:
                    pane.annotation_controller.center_on_annotation(model)
            if not target.is_supported or pane.selected_annotation_id == target.id:
                pane.canvas_controller.annotation_locator.show(target)
        except Exception as exc:
            self.window.show_error("All Annotations", exc)

    def shutdown(self):
        self.close_page_reader()
        self.cancel()
        if self.worker is not None:
            self.worker.wait(2500)
