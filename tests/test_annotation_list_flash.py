"""List-click routing checks using mocks; no reader or graphics startup."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

from app.controllers.annotation_controller import AnnotationController
from app.controllers.all_annotations_controller import AllAnnotationsController
from app.widgets.all_annotations import AllAnnotationsWidget
from main import MainWindow


def model():
    return NS(id="0:12", page_index=0, xref=12, is_supported=True, rect=[10, 10, 60, 30])


class AnnotationListFlashTests(TestCase):
    def test_anno_first_repeat_and_cancelled_switch(self):
        target = model()
        pane = NS(updating_table_selection=False, annotations_table=Mock(mouse_selecting=False),
                  current_annotations=[target], selected_annotation_id=None, view_mode="single",
                  canvas_controller=Mock(), sync_table_selection=Mock())
        pane.annotations_table.selected_row.return_value = 0
        controller = NS(window=pane, confirm_pending_props_text=Mock(return_value=True))

        def select(annotation_id, **_kwargs):
            pane.selected_annotation_id = annotation_id

        controller.select_annotation = Mock(side_effect=select)
        AnnotationController.on_annotations_table_selection_changed(controller)
        AnnotationController.on_annotations_table_selection_changed(controller)
        self.assertEqual(pane.canvas_controller.annotation_locator.show.call_count, 2)
        controller.confirm_pending_props_text.assert_called_once()
        controller.select_annotation.assert_called_once()
        pane.selected_annotation_id = "other"
        controller.confirm_pending_props_text.return_value = False
        AnnotationController.on_annotations_table_selection_changed(controller)
        pane.sync_table_selection.assert_called_once()
        self.assertEqual(pane.canvas_controller.annotation_locator.show.call_count, 2)

    def test_all_annotations_first_repeat_and_cancelled_switch(self):
        target, owner = model(), object()
        pane = NS(body_text_controller=NS(enabled=False), annotation_model_map={}, selected_annotation_id=None,
                  inline_freetext_editor=Mock(), annotation_controller=Mock(), annotation_repo=Mock(),
                  canvas_controller=Mock(), view_mode="continuous", doc=[Mock()])
        pane.inline_freetext_editor.is_active.return_value = False
        pane.annotation_repo.annotation_to_model.return_value = target
        pane.annotation_controller.confirm_pending_props_text.return_value = True
        pane.annotation_controller.select_annotation.side_effect = lambda annotation_id, **_kw: setattr(pane, "selected_annotation_id", annotation_id)
        window = NS(reading_workspace=NS(active=pane), show_error=Mock())
        controller = NS(owner=owner, state=lambda _owner: NS(loaded=True), window=window,
                        active_document=lambda: owner, sync_selection=Mock())
        record = dict(page_index=0, xref=12)
        AllAnnotationsController.select_record(controller, record)
        AllAnnotationsController.select_record(controller, record)
        self.assertEqual(pane.canvas_controller.annotation_locator.show.call_count, 2)
        pane.annotation_controller.confirm_pending_props_text.assert_called_once()
        pane.canvas_controller.scroll_continuous_rect_into_view.assert_called_once()
        pane.selected_annotation_id = "other"
        pane.annotation_controller.confirm_pending_props_text.return_value = False
        AllAnnotationsController.select_record(controller, record)
        controller.sync_selection.assert_called_once()
        self.assertEqual(pane.canvas_controller.annotation_locator.show.call_count, 2)
        window.show_error.assert_not_called()

    def test_freetext_first_click_and_repeat(self):
        target = model()
        pane = Mock()
        pane.annotation_model_map = {target.id: target}
        pane.selected_annotation_id = None
        pane.doc, pane.page_index, pane.view_mode = [object()], 0, "single"
        pane.batch_freetext_widget.results = [NS(page_index=0, xref=12, text="example")]
        pane.annotation_controller.confirm_pending_props_text.return_value = True

        def select(_xref, **_kw):
            pane.selected_annotation_id = target.id
            return True

        pane.select_annotation_by_xref.side_effect = select
        MainWindow.jump_to_batch_freetext_result(pane, 0, 12)
        MainWindow.jump_to_batch_freetext_result(pane, 0, 12)
        pane.render_page.assert_called_once()
        pane.record_view_location_before_navigation.assert_called_once()
        pane.annotation_controller.confirm_pending_props_text.assert_called_once()
        self.assertEqual(pane.canvas_controller.annotation_locator.show.call_count, 2)

    def test_mouse_press_is_not_also_handled_as_selection_change(self):
        record = dict(page_index=0, xref=12)
        widget = NS(update_info=Mock(), restoring=False, table=NS(mouse_selecting=True),
                    current_record=lambda: record, record_selected=Mock())
        AllAnnotationsWidget.selection_changed(widget)
        widget.record_selected.emit.assert_not_called()
        widget.table.mouse_selecting = False
        AllAnnotationsWidget.selection_changed(widget)
        AllAnnotationsWidget.selection_changed(widget)
        self.assertEqual(widget.record_selected.emit.call_count, 2)
