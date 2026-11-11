"""Non-GUI tests for checkbox export and repeat-result location behavior."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from PySide6.QtCore import Qt

from app.controllers.syntax_analysis_controller import SyntaxAnalysisController
from app.controllers.text_search_controller import TextSearchController
from app.services.all_annotations_worker import file_version
from app.services.syntax_debug import debug_report, sentence_details, write_debug_report
from app.widgets.syntax_analysis import SyntaxPage, SyntaxResultsModel, SyntaxResultsTable


def record(text="A sentence.", page=0):
    return dict(text=text, page_index=page, start=0, end=len(text), labels=["postnominal_participle"],
                hits=[], clauses=[], hit_rects=[[10, 10, 100, 30]])


class CheckAndExportTests(TestCase):
    def test_checkbox_state_order_and_reset(self):
        model = SyntaxResultsModel()
        model.append([record("First"), record("Second"), record("Third")])
        changes = []
        model.checks_changed.connect(lambda: changes.append(1))
        self.assertEqual(model.data(model.index(0, 0), Qt.ItemDataRole.CheckStateRole), Qt.CheckState.Unchecked)
        self.assertTrue(model.flags(model.index(0, 0)) & Qt.ItemFlag.ItemIsUserCheckable)
        self.assertFalse(model.flags(model.index(0, 1)) & Qt.ItemFlag.ItemIsUserCheckable)
        self.assertTrue(model.setData(model.index(2, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole))
        self.assertTrue(model.setData(model.index(0, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole))
        self.assertEqual([r["text"] for r in model.checked_records()], ["First", "Third"])
        self.assertEqual([r["debug_result_row"] for r in model.checked_records()], [1, 3])
        self.assertNotIn("debug_result_row", model.records[0])
        model.setData(model.index(0, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
        self.assertEqual(len(model.checked_records()), 1)
        model.clear()
        model.append([record("New search")])
        self.assertFalse(model.checked_records())
        self.assertEqual(len(changes), 4)

    def test_export_matches_sentence_info_and_roundtrips_utf8(self):
        item = record("the parts unseen \u2014 \u6ce8\u91ca ``` quoted", page=4)
        item["debug_result_row"] = 12
        context = dict(pdf_name="\u6d4b\u8bd5.pdf", pdf_path="C:/\u6587\u6863/\u6d4b\u8bd5.pdf",
                       selected_structures=["postnominal_participle"], model="en_core_web_sm", model_version="3.8.0",
                       rule_version="2", scope="Document")
        text = debug_report([item], context)
        self.assertIn("Page 5, result row 12", text)
        self.assertIn(sentence_details(item), text)
        self.assertIn(context["pdf_path"], text)
        self.assertIn("\u9519\u8bef\u5206\u6790", text)
        self.assertIn("````text", text)
        target = Path(__file__).parent / ("syntax_debug_" + uuid4().hex + ".md")
        try:
            write_debug_report(target, [item], context)
            self.assertIn(sentence_details(item), target.read_text(encoding="utf-8"))
            # Replacing an existing report must also complete atomically.
            write_debug_report(target, [record("Replacement")], context)
            self.assertIn("Replacement", target.read_text(encoding="utf-8"))
            self.assertNotIn(item["text"], target.read_text(encoding="utf-8"))
        finally:
            target.unlink(missing_ok=True)
        with self.assertRaises(ValueError):
            debug_report([], context)
        # Even a manually typed PDF destination cannot be overwritten.
        with self.assertRaisesRegex(ValueError, "Markdown"):
            write_debug_report(target.with_suffix(".pdf"), [item], context)

    def test_checkbox_click_never_emits_result_location(self):
        model = SyntaxResultsModel()
        model.append([record()])
        page = SimpleNamespace(model=model, annotation_info=Mock(), record_selected=Mock(),
                               table=SimpleNamespace(mouse_selecting=False))
        SyntaxPage.clicked(page, model.index(0, 0))
        page.record_selected.emit.assert_not_called()
        SyntaxPage.clicked(page, model.index(0, 2))
        page.record_selected.emit.assert_called_once_with(model.records[0])
        # A mouse-driven current-row change is handled by clicked only once.
        page.table.mouse_selecting = True
        SyntaxPage.selected(page, model.index(0, 2), model.index(-1, -1))
        page.record_selected.emit.assert_called_once()

        fake_table = SimpleNamespace(indexAt=lambda _point: model.index(0, 0), model=lambda: model)
        event = Mock()
        event.button.return_value = Qt.MouseButton.LeftButton
        SyntaxResultsTable.mousePressEvent(fake_table, event)
        self.assertTrue(model.checked_records())
        event.accept.assert_called_once()

    def test_export_button_requires_checks_and_idle(self):
        page = SimpleNamespace(export_button=Mock(), busy=False, model=SimpleNamespace(checked_rows=set()))
        SyntaxPage.update_export_button(page)
        page.export_button.setEnabled.assert_called_with(False)
        page.model.checked_rows.add(0)
        SyntaxPage.update_export_button(page)
        page.export_button.setEnabled.assert_called_with(True)
        page.busy = True
        SyntaxPage.update_export_button(page)
        page.export_button.setEnabled.assert_called_with(False)


class RepeatedLocationTests(TestCase):
    def test_same_result_reflashes_without_navigation(self):
        controller = SyntaxAnalysisController(None)
        controller.view = Mock()
        controller.stop_markers = Mock()
        controller.owner = SimpleNamespace(path=Path(__file__), doc=SimpleNamespace(is_closed=False))
        controller.native_id = id(controller.owner.doc)
        controller.version = file_version(__file__)
        controller.active_document = lambda: controller.owner
        pane = SimpleNamespace(session=object(), body_text_controller=SimpleNamespace(enabled=False),
                               view_mode="single", page_index=0, canvas_controller=Mock())
        controller.window = SimpleNamespace(reading_workspace=SimpleNamespace(active=pane))
        item = record()
        with patch.object(TextSearchController, "select_record", return_value=True) as navigate:
            controller.select_record(item)
            navigate.assert_called_once_with(item)
            controller.select_record(item)
            navigate.assert_called_once()
            pane.canvas_controller.text_search_locator.show.assert_called_once_with(0, item["hit_rects"])
            controller.clear_debug_state()
            controller.select_record(item)
            self.assertEqual(navigate.call_count, 2)
            # The same record in another session needs navigation again.
            pane.session = object()
            controller.select_record(item)
            self.assertEqual(navigate.call_count, 3)

    def test_cancelled_navigation_is_not_treated_as_repeated_click(self):
        controller = SyntaxAnalysisController(None)
        controller.view = Mock()
        controller.owner = SimpleNamespace(path=Path(__file__), doc=SimpleNamespace(is_closed=False))
        controller.native_id = id(controller.owner.doc)
        controller.version = file_version(__file__)
        controller.active_document = lambda: controller.owner
        pane = SimpleNamespace(session=object())
        controller.window = SimpleNamespace(reading_workspace=SimpleNamespace(active=pane))
        item = record()
        with patch.object(TextSearchController, "select_record", return_value=None) as navigate:
            controller.select_record(item)
            controller.select_record(item)
            self.assertEqual(navigate.call_count, 2)
            self.assertIsNone(controller.last_location_key)
