"""Companion renames must preserve content and recover from partial failure; no GUI."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from PySide6.QtWidgets import QDialog, QMessageBox

from app.controllers.pdf_file_controller import PdfFileController
from app.services import pdf_file_operations as files


class MarkdownRenameTests(TestCase):
    def setUp(self):
        self.folder = Path(__file__).resolve().parent / ("rename_test_" + uuid4().hex)
        self.folder.mkdir()
        self.source = self.folder / "old.pdf"
        self.target = self.folder / "new.pdf"
        self.md = self.folder / "old.MD"
        self.source.write_bytes(b"pdf unchanged")
        self.md.write_bytes(b"markdown unchanged\r\n")
        self.progress = Mock()

    def tearDown(self):
        for path in self.folder.iterdir():
            path.unlink()
        self.folder.rmdir()

    def test_find_matches_stem_and_extension_case_insensitively(self):
        mixed = self.md.with_name("OLD.MD")
        self.md.rename(mixed)
        (self.folder / "old_extra.md").write_text("unrelated")
        self.assertEqual(files.find_markdown_companion(self.source), mixed)
        mixed.unlink()
        self.assertIsNone(files.find_markdown_companion(self.source))

    def test_rename_both_preserves_content_and_md_extension(self):
        files.rename_pdf_with_markdown(self.source, self.target, self.md, self.progress)
        self.assertFalse(self.source.exists())
        self.assertFalse(self.md.exists())
        self.assertEqual(self.target.read_bytes(), b"pdf unchanged")
        self.assertEqual((self.folder / "new.MD").read_bytes(), b"markdown unchanged\r\n")

    def test_unchecked_or_absent_companion_only_renames_pdf(self):
        files.rename_pdf_with_markdown(self.source, self.target, None, self.progress)
        self.assertTrue(self.md.exists())
        self.assertFalse((self.folder / "new.MD").exists())

    def test_conflicts_leave_both_originals_unchanged(self):
        for target in (self.target, self.folder / "new.MD"):
            with self.subTest(target=target):
                target.write_bytes(b"existing destination")
                with self.assertRaises(FileExistsError):
                    files.rename_pdf_with_markdown(self.source, self.target, self.md, self.progress)
                self.assertEqual(target.read_bytes(), b"existing destination")
                self.assertTrue(self.source.exists())
                self.assertTrue(self.md.exists())
                target.unlink()

    def test_pdf_failure_rolls_back_markdown_before_propagating(self):
        with patch.object(files, "relocate_pdf", side_effect=PermissionError("PDF locked")):
            with self.assertRaisesRegex(PermissionError, "PDF locked"):
                files.rename_pdf_with_markdown(self.source, self.target, self.md, self.progress)
        self.assertTrue(self.source.exists())
        self.assertEqual(self.md.read_bytes(), b"markdown unchanged\r\n")
        self.assertFalse((self.folder / "new.MD").exists())

    def test_missing_md_stops_before_pdf_is_touched(self):
        self.md.unlink()
        with self.assertRaises(FileNotFoundError):
            files.rename_pdf_with_markdown(self.source, self.target, self.md, self.progress)
        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_rollback_failure_reports_remaining_md_path_without_overwriting(self):
        def fail_pdf(*args):
            self.md.write_bytes(b"new external file")
            raise PermissionError("PDF locked")

        with patch.object(files, "relocate_pdf", side_effect=fail_pdf):
            with self.assertRaises(RuntimeError) as caught:
                files.rename_pdf_with_markdown(self.source, self.target, self.md, self.progress)
        self.assertIn(str(self.folder / "new.MD"), str(caught.exception))
        self.assertEqual(self.md.read_bytes(), b"new external file")
        self.assertEqual((self.folder / "new.MD").read_bytes(), b"markdown unchanged\r\n")

    def test_dialog_checkbox_passes_companion_to_shared_session_flow(self):
        for checked in (True, False):
            with self.subTest(checked=checked):
                dialog = NS(exec=Mock(return_value=QDialog.DialogCode.Accepted),
                            name=NS(text=lambda: self.target.name), markdown_path=self.md,
                            md_file=NS(isChecked=lambda: checked))
                controller = NS(window=Mock(), change_path=Mock())
                with patch("app.controllers.pdf_file_controller.RenamePdfDialog", return_value=dialog), \
                        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as question:
                    PdfFileController.choose_rename(controller, self.source)
                controller.change_path.assert_called_once_with(
                    self.source, self.target, "Rename", markdown=self.md if checked else None)
                self.assertEqual(question.call_args.args[-1], QMessageBox.StandardButton.Yes)
                self.assertEqual("MD File" in question.call_args.args[2], checked)
