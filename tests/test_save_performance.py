"""Diagnostic scopes must not alter incremental-save order or exceptions."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from app.controllers.document_controller import DocumentController
from app.services.save_performance import save_stage, trace_incremental_save


class SavePerformanceTests(TestCase):
    def test_scopes_are_inactive_outside_a_save(self):
        with save_stage("not_saving"):
            pass

    def test_trace_batches_nested_phases_and_returns_original_result(self):
        window = NS(pdf_path="example.pdf", log_debug=Mock())

        @trace_incremental_save
        def operation(self):
            with save_stage("outer"):
                with save_stage("inner", page=3):
                    window.log_debug.assert_not_called()
            return True

        self.assertTrue(operation(NS(window=window)))
        window.log_debug.assert_called_once()
        report = window.log_debug.call_args.args[0]
        for name in ("total", "outer", "inner", "result"):
            self.assertIn("stage=" + name, report)
        self.assertIn("elapsed_ms=", report)
        self.assertIn("page=3", report)
        self.assertIn("success=True", report)

    def test_save_check_reopen_order_and_check_failure(self):
        for fails in (False, True):
            with self.subTest(check_fails=fails):
                events = []
                window = NS(pdf_path="mock.pdf", page_index=2, selected_annotation_id="item",
                            doc=NS(saveIncr=lambda: events.append("saveIncr")),
                            qpdf_bin_dir="mock", log_debug=Mock())
                controller = NS(window=window, reopen_current_pdf_after_incremental_save=lambda *_: events.append("reopen"))

                def check(*_args, **_kwargs):
                    events.append("check")
                    if fails:
                        raise ValueError("check failed")
                    return "report.txt"

                @trace_incremental_save
                def run(self):
                    # Bypass only the shared-view decorator; execute the actual
                    # write/check/finally-reopen body with mocked external I/O.
                    return DocumentController.write_incremental_and_reopen.__wrapped__(self, True)

                with patch("app.controllers.document_controller.run_qpdf_check", side_effect=check):
                    if fails:
                        with self.assertRaisesRegex(ValueError, "check failed"):
                            run(controller)
                    else:
                        self.assertEqual(run(controller), "report.txt")
                self.assertEqual(events, ["saveIncr", "check", "reopen"])
                report = window.log_debug.call_args.args[0]
                self.assertIn("stage=saveIncr", report)
                self.assertIn("stage=qpdf_check", report)
                if fails:
                    self.assertIn("status=error", report)

    def test_logging_failure_does_not_mask_save_exception(self):
        window = NS(pdf_path="mock.pdf", log_debug=Mock(side_effect=RuntimeError("log failed")))

        @trace_incremental_save
        def run(self):
            raise ValueError("original failure")

        with self.assertRaisesRegex(ValueError, "original failure"):
            run(NS(window=window))
