"""Preserved results, single save prompts and staged refreshes without GUI startup."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf as fitz
from PySide6.QtWidgets import QMessageBox

from app.services.retained_search_results import RetainedSearchResults, history
from app.controllers.text_search_controller import TextSearchController
from app.controllers.syntax_analysis_controller import SyntaxAnalysisController
from app.controllers.all_annotations_controller import AllAnnotationsController
from app.main_window.reading_workspace import ReadingWorkspace


class RetainedResultsTests(TestCase):
    def setUp(self):
        self.document = NS(path=Path(__file__), doc=NS(is_closed=False))
        self.window = NS(reading_workspace=NS(active=NS(document=self.document)),
                         statusBar=Mock(return_value=Mock()))
        self.manager = history(self.window)
        self.view = NS(modified_results_label=Mock())

    def commit(self, key="text", query=None):
        self.manager.commit(key, self.document, self.view, [{"text": "old result"}], query or {"pages": [3]})
        return self.manager.get(key, self.document)

    def test_one_combined_prompt_and_declining_suppresses_later_saves(self):
        for key in ("text", "syntax", "all", "freetext"):
            self.commit(key)
        callbacks = []
        with patch("app.services.retained_search_results.file_version", return_value=(99, 100)), \
                patch("app.services.retained_search_results.QTimer.singleShot", side_effect=lambda ms, fn: callbacks.append(fn)), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.manager.after_save(self.document)
            self.manager.after_save(self.document)
            self.assertEqual(len(callbacks), 1)
            callbacks.pop()()
            question.assert_called_once()
            for title in ("Text", "Syntax", "All Annotations", "FreeText"):
                self.assertIn(title, question.call_args.args[2])
            self.manager.after_save(self.document)
            self.assertFalse(callbacks)
        self.assertTrue(all(e.records and e.dirty and e.prompted for e in self.manager.entries.values()))

    def test_successful_refresh_rearms_prompt_and_empty_results_do_not_prompt(self):
        entry = self.commit()
        self.manager.note_mutation(self.document)
        entry.prompted = True
        fresh = self.commit()
        self.assertFalse(fresh.dirty)
        self.assertFalse(fresh.prompted)
        self.manager.commit("text", self.document, self.view, [], {})
        with patch("app.services.retained_search_results.QTimer.singleShot") as timer:
            self.manager.after_save(self.document)
            timer.assert_not_called()

    def test_failed_save_with_unchanged_disk_does_not_prompt(self):
        entry = self.commit()
        self.manager.note_mutation(self.document)
        with patch("app.services.retained_search_results.QTimer.singleShot") as timer:
            self.manager.after_save(self.document)
            timer.assert_not_called()
        self.assertTrue(entry.records)

    def test_yes_uses_saved_queries_not_current_controls(self):
        for key in ("all", "text", "syntax", "freetext"):
            entry = self.commit(key, {"pages": [3], "original": key})
            entry.dirty = True
        controllers = {}
        for key, name in (("text", "text_search_controller"), ("syntax", "syntax_analysis_controller"),
                          ("all", "all_annotations_controller")):
            controllers[key] = NS(worker=None, job_id=None, find=Mock(), load=Mock())
            setattr(self.window, name, controllers[key])
        self.window.reading_workspace.active.find_batch_freetext = Mock()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.manager.offer_refresh(self.document)
        controllers["all"].load.assert_called_once()
        controllers["text"].find.assert_called_once_with({"pages": [3], "original": "text"})
        controllers["syntax"].find.assert_called_once_with({"pages": [3], "original": "syntax"})
        self.window.reading_workspace.active.find_batch_freetext.assert_called_once_with(pages=[3], original="freetext")

    def test_repeat_waits_for_cancelled_worker_and_never_runs_on_other_document(self):
        entry = self.commit()
        controller = NS(worker=object(), find=Mock())
        callbacks = []
        with patch("app.services.retained_search_results.QTimer.singleShot", side_effect=lambda ms, fn: callbacks.append(fn)):
            self.manager.repeat_when_ready("text", entry, controller)
        controller.find.assert_not_called()
        controller.worker = None
        callbacks.pop()()
        controller.find.assert_called_once_with(entry.query)
        self.window.reading_workspace.active.document = object()
        self.manager.repeat_when_ready("text", entry, controller)
        self.assertEqual(controller.find.call_count, 1)

    def test_only_relevant_document_is_invalidated_and_body_locations_are_guarded(self):
        text = self.commit()
        other = NS(path=Path(__file__), doc=NS(is_closed=False))
        self.manager.commit("text", other, self.view, [1], {})
        self.manager.note_mutation(self.document)
        self.assertTrue(text.dirty)
        self.assertFalse(self.manager.get("text", other).dirty)
        self.assertTrue(self.manager.valid_text_location("text", self.document))
        self.manager.note_mutation(self.document, body=True)
        self.assertFalse(self.manager.valid_text_location("text", self.document))
        self.manager.drop_document(self.document)
        self.assertIsNone(self.manager.get("text", self.document))
        self.assertIsNotNone(self.manager.get("text", other))

    def text_controller(self):
        controller = TextSearchController(None)
        controller.window, controller.owner, controller.view = self.window, self.document, Mock()
        controller.stop_markers = Mock()
        controller.valid_job = lambda: True
        controller.pending_query = {"conditions": [{"text": "original"}], "pages": [3], "mode": "and"}
        return controller

    def test_text_batches_are_staged_then_atomically_replace_and_clear_warning(self):
        self.commit().dirty = True
        controller = self.text_controller()
        controller.receive_batch([{"text": "new result"}])
        controller.view.model.append.assert_not_called()
        controller.completed(dict(text_pages=1, blocks=1, pages=1))
        controller.view.clear_results.assert_called_once()
        controller.view.model.append.assert_called_once_with([{"text": "new result"}])
        self.assertFalse(self.manager.get("text", self.document).dirty)

    def test_failed_or_cancelled_text_query_and_save_preserve_old_results(self):
        entry = self.commit()
        controller = self.text_controller()
        controller.window.log_debug = Mock()
        controller.failed("failure")
        controller.view.clear_results.assert_not_called()
        controller.worker = Mock()
        controller.cancel()
        controller.view.clear_results.assert_not_called()
        controller.job_owner = self.document
        controller.before_save(self.document)
        controller.worker.wait.assert_called_once_with(2500)
        controller.view.clear_results.assert_not_called()
        self.assertEqual(entry.records, [{"text": "old result"}])

    def test_same_document_reopen_preserves_model_and_selection(self):
        self.commit()
        controller = self.text_controller()
        controller.cancel = Mock()
        controller.native_id = -1
        controller.active_document = lambda: self.document
        controller.refresh_context()
        controller.view.clear_results.assert_not_called()
        self.assertEqual(controller.native_id, id(self.document.doc))

    def test_all_annotations_save_does_not_invalidate_loaded_snapshot(self):
        self.commit("all")
        controller = NS(window=self.window, job_owner=None, worker=None, close_page_reader=Mock(), invalidate=Mock())
        AllAnnotationsController.before_save(controller, self.document)
        controller.close_page_reader.assert_called_once()
        controller.invalidate.assert_not_called()

    def test_syntax_failure_and_cancellation_keep_results_and_export_context(self):
        self.commit("syntax")
        controller = SyntaxAnalysisController(None)
        controller.window = self.window
        controller.view = Mock()
        controller.job_page = controller.view
        controller.service = Mock()
        controller.owner = self.document
        controller.job_id, controller.job_kind = "current", "pdf"
        controller.valid_job = lambda: True
        controller.export_context = {"original": "metadata"}
        self.window.log_debug = Mock()
        controller.handle_event("current", "error", "failed")
        controller.cancel()
        controller.view.clear_results.assert_not_called()
        self.assertEqual(controller.export_context, {"original": "metadata"})

    def test_live_freetext_validation_and_stale_batch_edit_guard(self):
        with fitz.open() as doc:
            page = doc.new_page()
            annot = page.add_freetext_annot(fitz.Rect(20, 20, 200, 80), "old text")
            self.document.doc = doc
            record = NS(page_index=0, xref=annot.xref, text="old text")
            self.manager.commit("freetext", self.document, self.view, [record], {})
            self.manager.note_mutation(self.document)
            self.assertTrue(self.manager.valid_freetext(self.document, [record]))
            self.assertFalse(self.manager.valid_freetext(self.document, [record], editing=True))
            annot.set_info(content="changed text")
            self.assertFalse(self.manager.valid_freetext(self.document, [record]))
            self.assertFalse(self.manager.valid_freetext(object(), [record]))

    def test_save_notification_runs_after_readers_reopen_and_views_restore(self):
        events = []
        source = NS(doc=object())
        doc = NS(doc=source.doc, undo_action=object())
        host = NS(all_annotations_controller=NS(after_save=lambda _: events.append("all reopened")),
                  text_search_controller=NS(after_save=lambda _: events.append("text reopened")),
                  syntax_analysis_controller=NS(after_save=lambda _: events.append("syntax reopened")))
        workspace = NS(host=host, sync=NS(hold=nullcontext), preserve_tool_mode=nullcontext,
                       prepare_document_save=lambda _: (doc, []),
                       finish_document_save=lambda *_: events.append("views restored"))
        with patch("app.services.retained_search_results.history", return_value=NS(after_save=lambda _: events.append("offer refresh"))):
            with ReadingWorkspace.saving_document(workspace, source):
                doc.doc = NS(is_closed=False)
        self.assertEqual(events, ["all reopened", "text reopened", "syntax reopened", "views restored", "offer refresh"])

    def test_all_annotation_batches_and_failed_refresh_leave_old_records_untouched(self):
        entry = self.commit("all")
        old = entry.records
        state = NS(records=old, loaded=True, message="old", pending_pages=set())
        controller = NS(window=self.window, owner=self.document, view=Mock(), loading_records=[],
                        valid_job=lambda: True, state=lambda doc: state, sync_selection=Mock(), invalidate=Mock())
        self.window.log_debug = Mock()
        AllAnnotationsController.receive_batch(controller, [{"xref": 100}])
        self.assertIs(state.records, old)
        controller.view.set_records.assert_not_called()
        AllAnnotationsController.failed(controller, "interrupted")
        controller.invalidate.assert_not_called()
        self.assertIs(state.records, old)
        AllAnnotationsController.completed(controller, [])
        self.assertEqual(state.records, [{"xref": 100}])
        self.assertTrue(state.loaded)
        self.assertEqual(self.manager.get("all", self.document).records, [{"xref": 100}])

    def test_syntax_batches_commit_only_on_success_with_original_query_and_metadata(self):
        self.commit("syntax")
        controller = SyntaxAnalysisController(None)
        controller.window, controller.owner, controller.view = self.window, self.document, Mock()
        controller.job_page, controller.job_id, controller.job_kind = controller.view, "job", "pdf"
        controller.valid_job = lambda: True
        controller.update_general = Mock()
        controller.pending_query = dict(structures=["progressive"], pages=[3])
        controller.pending_export_context = {"original": "query metadata"}
        controller.handle_event("job", "batch", [{"text": "new sentence"}])
        controller.view.model.append.assert_not_called()
        controller.handle_event("job", "done", dict(matches=1, constructions=1, text_pages=1))
        controller.view.model.append.assert_called_once_with([{"text": "new sentence"}])
        entry = self.manager.get("syntax", self.document)
        self.assertEqual(entry.query, dict(structures=["progressive"], pages=[3]))
        self.assertEqual(entry.export_context["original"], "query metadata")

    def test_save_prompt_waits_for_other_pdf_operation_to_finish(self):
        entry = self.commit()
        entry.dirty = True
        self.window.pdf_file_controller = NS(busy=True)
        callbacks = []
        with patch("app.services.retained_search_results.QTimer.singleShot", side_effect=lambda ms, fn: callbacks.append(fn)), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.manager.offer_refresh(self.document)
            question.assert_not_called()
            self.window.pdf_file_controller.busy = False
            callbacks.pop()()
            question.assert_called_once()

    def test_saved_inactive_document_can_offer_refresh_when_shown_again(self):
        entry = self.commit()
        self.window.reading_workspace.active.document = object()
        callbacks = []
        with patch("app.services.retained_search_results.file_version", return_value=(99, 100)), \
                patch("app.services.retained_search_results.QTimer.singleShot", side_effect=lambda ms, fn: callbacks.append(fn)), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as question:
            self.manager.after_save(self.document)
            callbacks.pop()()
            question.assert_not_called()
            self.window.reading_workspace.active.document = self.document
            self.manager.show("text", self.document)
            callbacks.pop()()
            question.assert_called_once()
        self.assertTrue(entry.prompted)

    def test_warning_is_a_separate_red_label_and_success_hides_it(self):
        view = NS(layout=Mock(return_value=NS(insertWidget=Mock())))
        label = Mock()
        with patch("app.services.retained_search_results.QWidget", NS), \
                patch("app.services.retained_search_results.QLabel", return_value=label):
            self.manager.commit("text", self.document, view, [1], {})
            view.layout().insertWidget.assert_called_once_with(0, label)
            self.assertIn("#B00020", label.setStyleSheet.call_args.args[0])
            label.setVisible.assert_called_with(False)
            self.manager.note_mutation(self.document)
            label.setVisible.assert_called_with(True)
            self.manager.commit("text", self.document, view, [], {})
            label.setVisible.assert_called_with(False)

    def test_unexpected_refresh_error_preserves_snapshot_and_does_not_escape_timer(self):
        entry = self.commit()
        self.window.log_debug = Mock()
        self.manager.run_refresh(Mock(side_effect=RuntimeError("reader failed")))
        self.assertEqual(entry.records, [{"text": "old result"}])
        self.window.statusBar().showMessage.assert_called_once()
        self.window.log_debug.assert_called_once()
