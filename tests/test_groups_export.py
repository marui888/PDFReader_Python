"""Export options and format checks without starting the GUI."""
import json
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from app.services.groups_export import render_export
from app.widgets.groups_export import GroupsExportDialog
from test_groups_filter import record, query
import test_groups_filter as fixtures


class ExportFormatsTests(TestCase):
    def setUp(self):
        self.records = [record("SECRET ROOT NAME"), record("EMPTY GROUP NAME", identifier="empty")]
        self.records[0]["members"].append(dict(app_type="freetext", is_root=False, text="SECRET MEMBER"))
        self.records[1]["members"] = [self.records[1]["members"][0]]

    def test_only_highlight_excludes_names_and_freetext_in_every_format(self):
        for format in ("md", "json", "txt"):
            with self.subTest(format=format):
                text, count = render_export(self.records, r"F:\Books\Title.pdf", query(), format, "highlight", stale=True)
                self.assertEqual(count, 1)
                self.assertIn("Highlit original", text)
                for forbidden in ("SECRET ROOT NAME", "SECRET MEMBER", "EMPTY GROUP NAME"):
                    self.assertNotIn(forbidden, text)
                self.assertIn("尚未重新加载的结果快照", text)
                if format == "json":
                    data = json.loads(text)
                    self.assertEqual(data["metadata"]["group_count"], 1)
                    self.assertNotIn("name", data["groups"][0])
                    self.assertNotIn("root_text", data["groups"][0])
                    self.assertTrue(all(m["type"] == "highlight" for m in data["groups"][0]["members"]))

    def test_all_formats_preserve_complete_notes(self):
        for format in ("md", "json", "txt"):
            text, count = render_export(self.records, "Title.pdf", query("condition"), format)
            self.assertEqual(count, 2)
            self.assertIn("SECRET ROOT NAME", text)
            self.assertIn("SECRET MEMBER", text)
            self.assertIn("condition", text)

    def test_txt_is_plain_text_and_json_preserves_raw_characters(self):
        row = record("# Note *text* C:\\Book\n第二行")
        txt, _ = render_export([row], r"F:\Books\Title.pdf", query(), "txt")
        self.assertIn("# Note *text* C:\\Book\n第二行", txt)
        self.assertIn(r"F:\Books\Title.pdf", txt)
        data = json.loads(render_export([row], "Title.pdf", query(), "json")[0])
        self.assertEqual(data["groups"][0]["root_text"], row["root_text"])

    def test_empty_highlight_selection_exports_zero_groups(self):
        row = record("Only root")
        row["members"] = row["members"][:1]
        for format in ("md", "json", "txt"):
            text, count = render_export([row], "Title.pdf", query(), format, "highlight")
            self.assertEqual(count, 0)
            self.assertNotIn("Only root", text)

    def test_filename_extension_changes_preserve_custom_name(self):
        for original, format, expected in (("My notes.md", "json", "My notes.json"),
                                            ("My notes.json", "txt", "My notes.txt"),
                                            ("My notes", "md", "My notes.md")):
            dialog = NS(filename=Mock(), format=Mock())
            dialog.filename.text.return_value = original
            dialog.format.currentData.return_value = format
            GroupsExportDialog.change_suffix(dialog)
            dialog.filename.setText.assert_called_once_with(expected)


class ExportCancellationTests(TestCase):
    def setUp(self):
        fixtures.FilteringControllerTests.setUp(self)

    def test_options_cancel_does_not_open_destination_dialog(self):
        with patch("app.controllers.groups_controller.GroupsExportDialog.choose", return_value=None), patch(
                "app.controllers.groups_controller.QFileDialog.getSaveFileName") as destination:
            self.c.export()
        destination.assert_not_called()
