"""Anchoring master switch; no GUI or PDF modifications."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

from app.controllers.navigation_controller import NavigationController
from app.services.settings import AppSettings, load_settings, save_settings
from app.widgets.navigation import NavigationWidget


class EnableAnchoringTests(TestCase):
    def test_settings_default_legacy_and_roundtrip(self):
        path = Path(__file__).parent / ("anchoring_" + uuid4().hex + ".json")
        try:
            self.assertFalse(AppSettings().enable_anchoring)
            self.assertFalse(load_settings(path).enable_anchoring)
            path.write_text('{"anchor_page_basis":"book"}', encoding="utf-8")
            self.assertFalse(load_settings(path).enable_anchoring)
            settings = AppSettings(enable_anchoring=True)
            save_settings(path, settings)
            self.assertTrue(load_settings(path).enable_anchoring)
            settings.enable_anchoring = False
            save_settings(path, settings)
            self.assertFalse(load_settings(path).enable_anchoring)
        finally:
            path.unlink(missing_ok=True)

    def make_window(self, enabled):
        doc = Mock()
        doc.get_toc.return_value = []
        return NS(enable_anchoring=enabled, navigation_widget=Mock(), doc=doc,
                  anchor_page_basis="physical", state=NS(navigation=NS(anchor_cache={})),
                  selected_annotation_id=None, pdf_path="mock.pdf", log_debug=Mock(), statusBar=Mock())

    def test_disabled_never_scans_resolves_or_edits(self):
        window = self.make_window(False)
        controller = NavigationController(window)
        with patch("app.controllers.navigation_controller.scan_document_anchor_data") as scan, patch(
            "app.controllers.navigation_controller.resolve_anchor_reference"
        ) as resolve:
            for _ in range(3):
                controller.refresh_navigation()
                controller.refresh_navigation_anchors()
            controller.go_to_anchor(0, 12)
            controller.go_to_anchor_reference_by_name("ref")
            controller.insert_anchor_reference("ref")
            controller.add_serial_number_to_selected_freetext()
            controller.remove_serial_number_from_selected_freetext()
            self.assertFalse(controller.can_insert_anchor_reference())
            scan.assert_not_called()
            resolve.assert_not_called()
            window.navigation_widget.set_anchoring_enabled.assert_called_with(False)
            self.assertEqual(window.doc.get_toc.call_count, 3)

    def test_enable_scans_once_and_toggle_invalidates_all_panes(self):
        window = self.make_window(True)
        # save_stage page count needs len(), but no actual PDF is opened.
        window.doc = MagicMock()
        window.doc.get_toc.return_value = []
        window.doc.__len__.return_value = 10
        other = NS(state=NS(navigation=NS(anchor_cache={123: "stale"})))
        window.reading_workspace = NS(panes=[window, other])
        controller = NavigationController(window)
        with patch("app.controllers.navigation_controller.scan_document_anchor_data",
                   return_value=NS(anchors=[], references_by_anchor={})) as scan:
            controller.refresh_navigation()
            controller.refresh_navigation()
            scan.assert_called_once()
            window.enable_anchoring = False
            controller.anchoring_setting_changed()
            self.assertFalse(other.state.navigation.anchor_cache)
            scan.assert_called_once()
            window.enable_anchoring = True
            controller.anchoring_setting_changed()
            self.assertEqual(scan.call_count, 2)
            self.assertFalse(other.state.navigation.anchor_cache)

    def test_navigation_disabled_message_and_controls(self):
        widget = NS(anchors_widget=Mock(), clear_anchors=Mock())
        NavigationWidget.set_anchoring_enabled(widget, False)
        widget.clear_anchors.assert_called_once()
        widget.anchors_widget.setEnabled.assert_called_with(False)
        widget.anchors_widget.empty_label.setText.assert_called_with("Anchoring disabled")
        NavigationWidget.set_anchoring_enabled(widget, False)
        widget.clear_anchors.assert_called_once()
        NavigationWidget.set_anchor_insert_enabled(widget, True)
        widget.anchors_widget.set_insert_enabled.assert_called_with(False)
        NavigationWidget.set_anchoring_enabled(widget, True)
        widget.anchors_widget.setEnabled.assert_called_with(True)
