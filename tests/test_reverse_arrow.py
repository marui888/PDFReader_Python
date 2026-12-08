"""Native arrow reversal and controller refresh/undo checks without GUI startup."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

import pymupdf as fitz

from app.controllers.annotation_controller import AnnotationController
from app.repositories.annotation_repository import AnnotationRepository
from app.services.pdf_annotation_writer import PdfAnnotationWriter


class ReverseArrowTests(TestCase):
    def exercise_reverse(self, view_mode):
        with fitz.open() as doc:
            page = doc.new_page()
            writer = PdfAnnotationWriter(doc)
            annot = writer.add_arrow_annotation(page, (70, 90), (220, 180), (0.2, 0.4, 0.6), 1.5, "Keep note")
            annot.update(opacity=0.3)
            model = AnnotationRepository(doc).annotation_to_model(0, annot)
            original_ends = annot.line_ends
            window = NS(doc=doc, selected_annotation_id=model.id, view_mode=view_mode,
                        mark_dirty=Mock(), refresh_annotation_overlay=Mock(), update_actions=Mock(),
                        statusBar=Mock(return_value=Mock()), show_error=Mock())
            controller = NS(window=window, find_page_annotation_by_xref=lambda p, x: p.load_annot(x),
                            refresh_continuous_page_after_geometry_edit=Mock())
            controller.record_geometry_undo = lambda label, m: AnnotationController.record_geometry_undo(controller, label, m)
            AnnotationController.reverse_arrow(controller, model, doc)
            window.show_error.assert_not_called()
            window.mark_dirty.assert_called_once()
            current = page.load_annot(annot.xref)
            self.assertEqual(current.vertices, [model.line_end, model.line_start])
            self.assertEqual(current.line_ends, original_ends)
            self.assertAlmostEqual(current.opacity, 0.3, places=5)
            self.assertEqual(current.border["width"], 1.5)
            self.assertEqual(current.info["content"], "Keep note")
            for actual, expected in zip(current.colors["stroke"], (0.2, 0.4, 0.6)):
                self.assertAlmostEqual(actual, expected, places=5)
            self.assertEqual(window.selected_annotation_id, model.id)
            if view_mode == "continuous":
                controller.refresh_continuous_page_after_geometry_edit.assert_called_once_with(0, model.xref)
                window.refresh_annotation_overlay.assert_not_called()
            else:
                window.refresh_annotation_overlay.assert_called_once_with(preserve_selection=True)
            with fitz.open(stream=doc.tobytes(), filetype="pdf") as saved:
                saved_page = saved[0]
                self.assertEqual(saved_page.load_annot(model.xref).vertices, [model.line_end, model.line_start])
            undo = window.undo_action
            self.assertEqual(undo.operation, "geometry")
            writer.restore_annotation_geometry(page, model.xref, "arrow", undo.rect,
                                               undo.line_start, undo.line_end, model, 7)
            self.assertEqual(page.load_annot(model.xref).vertices, [model.line_start, model.line_end])

    def test_single_page_reverse_preserves_style_and_supports_undo(self):
        self.exercise_reverse("single")

    def test_continuous_reverse_preserves_style_and_supports_undo(self):
        self.exercise_reverse("continuous")

    def test_changed_document_or_selection_does_not_edit(self):
        with fitz.open() as doc:
            model = NS(id="arrow", app_type="arrow", is_supported=True)
            window = NS(doc=doc, selected_annotation_id="different", mark_dirty=Mock())
            controller = NS(window=window)
            AnnotationController.reverse_arrow(controller, model, doc)
            window.selected_annotation_id = model.id
            AnnotationController.reverse_arrow(controller, model, object())
            window.mark_dirty.assert_not_called()

    def test_missing_endpoints_reports_error_without_editing(self):
        with fitz.open() as doc:
            model = NS(id="arrow", app_type="arrow", is_supported=True, line_start=None, line_end=None)
            window = NS(doc=doc, selected_annotation_id=model.id, show_error=Mock(), mark_dirty=Mock())
            AnnotationController.reverse_arrow(NS(window=window), model, doc)
            window.show_error.assert_called_once()
            window.mark_dirty.assert_not_called()
