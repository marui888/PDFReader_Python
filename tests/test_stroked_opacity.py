"""Opacity persistence, undo routing and Props wiring without GUI startup."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf as fitz

from app.canvas.annotation_items import AnnotationItemRenderer
from app.canvas.annotation_selection import AnnotationSelectionRenderer
from app.controllers.annotation_controller import AnnotationController
from app.models.undo import UndoAction
from app.repositories.annotation_repository import AnnotationRepository
from app.services.pdf_annotation_writer import PdfAnnotationWriter
from app.widgets.annotation_properties import AnnotationPropertiesWidget


class StrokedOpacityTests(TestCase):
    def test_native_square_and_arrow_persistence(self):
        for kind in ("square", "arrow"):
            with self.subTest(kind=kind), fitz.open() as doc:
                page = doc.new_page()
                annot = (page.add_rect_annot(fitz.Rect(20, 20, 100, 70)) if kind == "square"
                         else page.add_line_annot((20, 20), (100, 70)))
                if kind == "arrow":
                    annot.set_line_ends(0, 4)
                color = (0.2, 0.4, 0.6)
                annot.set_colors(stroke=color)
                annot.set_border(width=0.75)
                annot.update()
                xref, ends = annot.xref, annot.line_ends
                repository, writer = AnnotationRepository(doc), PdfAnnotationWriter(doc)
                model = repository.annotation_to_model(0, annot)
                writer.update_stroked_annotation(page, model, color, 0.75, 0.3)
                current = page.load_annot(xref)
                self.assertAlmostEqual(current.opacity, 0.3, places=5)
                self.assertAlmostEqual(current.border["width"], 0.75)
                self.assertEqual(current.line_ends, ends)
                writer.update_stroked_annotation(page, model, color, 2)
                self.assertAlmostEqual(page.load_annot(xref).opacity, 0.3, places=5)
                with fitz.open(stream=doc.tobytes(), filetype="pdf") as reopened:
                    saved_page = reopened[0]
                    saved = saved_page.load_annot(xref)
                    self.assertAlmostEqual(saved.opacity, 0.3, places=5)
                    self.assertEqual(saved.line_ends, ends)
                    for value, expected in zip(saved.colors["stroke"], color):
                        self.assertAlmostEqual(value, expected, places=5)

    def test_undo_restores_opacity_and_fractional_width(self):
        for opacity, expected in ((None, 1.0), (0.3, 0.3), (0.0, 0.0)):
            action = UndoAction("Props", 0, 12, "square", operation="property", color=(1, 0, 0),
                                border_width=0.75, opacity=opacity)
            model = NS(xref=12)
            controller = NS(window=NS(current_annotations=[model], page_index=0),
                            update_stroked_annotation_on_page=Mock())
            self.assertEqual(AnnotationController.restore_annotation_property(controller, action), 12)
            controller.update_stroked_annotation_on_page.assert_called_once_with(0, model, (1, 0, 0), 0.75, expected)

    def test_props_default_and_opacity_only_preserve_color_and_width(self):
        class Signal:
            def __init__(self):
                self.callbacks = []

            def connect(self, callback):
                self.callbacks.append(callback)

        class Spin:
            def __init__(self):
                self.valueChanged, self.number = Signal(), 0

            def setRange(self, *args):
                self.limits = args

            def setKeyboardTracking(self, enabled):
                self.keyboard_tracking = enabled

            def setValue(self, value):
                self.number = value

            def setSuffix(self, suffix):
                self.suffix = suffix

            def value(self):
                return self.number

        for opacity in (None, 0.3):
            spins = [Spin(), Spin()]
            combo = NS(currentTextChanged=Signal())
            widget = NS(create_color_combo=lambda *_: combo, constrain_field_width=Mock(), updating=False,
                        on_stroked_change=Mock())
            model = NS(color=(0.2, 0.4, 0.6), border_width=0.75, opacity=opacity, app_type="square")
            with patch("app.widgets.annotation_properties.QSpinBox", side_effect=spins):
                AnnotationPropertiesWidget.populate_stroked_properties(widget, Mock(), model)
            self.assertEqual(spins[1].limits, (5, 100))
            self.assertFalse(spins[1].keyboard_tracking)
            self.assertEqual(spins[1].value(), 100 if opacity is None else 30)
            widget.on_stroked_change.assert_not_called()
            spins[1].number = 45
            for callback in spins[1].valueChanged.callbacks:
                callback(45)
            widget.on_stroked_change.assert_called_once_with(model.color, 0.75, 0.45)

    def test_stroke_display_alpha(self):
        for opacity, expected in ((None, 1), (-1, 1), (0, 0), (0.3, 0.3), (1, 1)):
            color = AnnotationItemRenderer.stroke_color(AnnotationItemRenderer.__new__(AnnotationItemRenderer),
                                                        NS(color=(1, 0, 0), opacity=opacity))
            self.assertAlmostEqual(color.alphaF(), expected, places=4)

    def test_selection_strokes_do_not_hide_opacity(self):
        for kind in ("square", "arrow"):
            scene = Mock()
            renderer = AnnotationSelectionRenderer(scene, 1.0, read_only=True)
            model = NS(id="sample", rect=fitz.Rect(10, 10, 80, 40), color=(1, 0, 0), opacity=0.3,
                       border_width=1, line_start=(10, 10), line_end=(80, 40), line_ending="none")
            if kind == "square":
                renderer.draw_square_selection(model)
                pen = scene.addRect.call_args.args[1]
            else:
                renderer.draw_arrow_selection(model)
                pen = scene.addLine.call_args.args[1]
            self.assertAlmostEqual(pen.color().alphaF(), 0.3, places=4)
