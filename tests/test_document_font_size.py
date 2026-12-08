from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from app.controllers.annotation_controller import AnnotationController
from app.controllers.document_controller import DocumentController
from app.services.document_font_size import document_font_size
from app.services.settings import AppSettings, load_settings, normalize_recent_files, save_settings


class DocumentFontSizeTests(TestCase):
    def test_document_isolation_shared_sessions_and_global_fallback(self):
        first, second = Path("first.pdf").resolve(), Path("second.pdf").resolve()
        records = [{"path": str(first), "freetext_font_size": 12.5}, {"path": str(second)}]
        self.assertEqual(document_font_size(records, first, 7), 12.5)
        self.assertEqual(document_font_size(records, str(first).upper(), 7), 12.5)
        self.assertEqual(document_font_size(records, second, 7), 7)
        self.assertEqual(document_font_size(records, None, 7), 7)
        self.assertEqual(document_font_size(records, "unknown.pdf", 9), 9)

    def test_invalid_sizes_fall_back_and_legacy_records_remain_valid(self):
        for value in (None, "bad", 0, -1, float("nan"), float("inf"), True):
            records = [{"path": "first.pdf", "freetext_font_size": value}]
            self.assertEqual(document_font_size(records, "first.pdf", 7), 7)
            self.assertNotIn("freetext_font_size", normalize_recent_files(records, 20)[0])

    def test_settings_roundtrip_keeps_twenty_files_and_fractional_sizes(self):
        path = Path(__file__).resolve().parent / ("font_test_" + uuid4().hex + ".json")
        records = [{"path": f"file_{i}.pdf", "freetext_font_size": 5.5 + i} for i in range(25)]
        try:
            save_settings(path, AppSettings(recent_files=records))
            settings = load_settings(path)
            self.assertEqual(len(settings.recent_files), 20)
            self.assertEqual(settings.recent_files[0]["freetext_font_size"], 5.5)
            self.assertEqual(settings.recent_files[-1]["path"], "file_19.pdf")
            self.assertEqual(settings.default_freetext_font_size, 7)
        finally:
            path.unlink(missing_ok=True)

    def test_opening_moves_existing_record_without_losing_its_font_size(self):
        target = Path("first.pdf").resolve()
        window = NS(recent_files=[{"path": f"other_{i}.pdf"} for i in range(19)] +
                    [{"path": str(target), "freetext_font_size": 13.5}],
                    max_recent_files=20, recent_directories=[], save_app_settings=Mock(),
                    reading_workspace=NS(path_key=lambda p: str(Path(p).resolve()).casefold()))
        controller = NS(window=window, recent_file_index=lambda p: 19, refresh_recent_files_menu=Mock())
        DocumentController.update_recent_file(controller, target, 4)
        self.assertEqual(len(window.recent_files), 20)
        self.assertEqual(window.recent_files[0]["freetext_font_size"], 13.5)
        self.assertEqual(window.recent_files[0]["last_page_index"], 4)

    def test_context_action_only_updates_current_document_default(self):
        path, doc = Path("first.pdf").resolve(), object()
        window = NS(doc=doc, pdf_path=path, selected_annotation_id="annot", page_index=2,
                    recent_files=[{"path": str(path)}, {"path": "other.pdf", "freetext_font_size": 9}],
                    update_recent_file=Mock(), document_controller=NS(recent_file_index=lambda p: 0),
                    save_app_settings=Mock(), statusBar=Mock(return_value=Mock()))
        model = NS(id="annot", font_size=11.5)
        AnnotationController.set_document_default_font_size(NS(window=window), model, doc)
        self.assertEqual(window.recent_files[0]["freetext_font_size"], 11.5)
        self.assertEqual(window.recent_files[1]["freetext_font_size"], 9)
        window.save_app_settings.assert_called_once()
        window.save_app_settings.reset_mock()
        AnnotationController.set_document_default_font_size(NS(window=window), model, object())
        window.save_app_settings.assert_not_called()
