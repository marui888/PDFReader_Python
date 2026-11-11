"""Text result re-click regression checks; no reader or GUI startup."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import pymupdf as fitz

from app.controllers.text_search_controller import TextSearchController
from app.widgets.text_search import TextSearchWidget


class TextResultClickTests(TestCase):
    def test_repeat_blinks_without_scroll_or_history(self):
        with fitz.open() as doc:
            doc.new_page()
            owner = SimpleNamespace(doc=doc)
            pane = Mock()
            pane.doc, pane.session = doc, object()
            pane.page_index, pane.view_mode = 0, "single"
            pane.body_text_controller.enabled = False
            pane.inline_freetext_editor.is_active.return_value = False
            pane.annotation_controller.confirm_pending_props_text.return_value = True
            controller = TextSearchController(None)
            controller.owner, controller.native_id = owner, id(doc)
            controller.active_document = lambda: owner
            controller.view = Mock()
            controller.stop_markers = Mock()
            controller.window = SimpleNamespace(reading_workspace=SimpleNamespace(active=pane), show_error=Mock())
            item = dict(page_index=0, hit_rects=[[10, 10, 80, 25]])
            self.assertTrue(controller.select_record(item))
            self.assertTrue(controller.select_record(item))
            pane.view.centerOn.assert_called_once()
            pane.record_view_location_before_navigation.assert_called_once()
            pane.annotation_controller.confirm_pending_props_text.assert_called_once()
            self.assertEqual(pane.canvas_controller.text_search_locator.show.call_count, 2)
            controller.clear_result_location()
            controller.select_record(item)
            self.assertEqual(pane.view.centerOn.call_count, 2)
            pane.session = object()
            controller.select_record(item)
            self.assertEqual(pane.view.centerOn.call_count, 3)
            controller.window.show_error.assert_not_called()

    def test_mouse_selection_defers_to_click_and_keeps_keyboard_navigation(self):
        item = dict(display_text="Selected body text")
        table = Mock()
        table.mouse_selecting = True
        row = Mock()
        row.row.return_value = 0
        table.selectionModel.return_value.selectedRows.return_value = [row]
        widget = SimpleNamespace(table=table, model=SimpleNamespace(records=[item]),
                                 preview=Mock(), record_selected=Mock())
        TextSearchWidget.selection_changed(widget)
        widget.record_selected.emit.assert_not_called()
        table.mouse_selecting = False
        TextSearchWidget.selection_changed(widget)
        TextSearchWidget.selection_changed(widget)
        self.assertEqual(widget.record_selected.emit.call_count, 2)
        widget.record_selected.emit.assert_called_with(item)
