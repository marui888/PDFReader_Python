"""Groups matching, staged filtering and export checks without GUI startup."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import MethodType, SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from app.controllers.groups_controller import GroupsController
from app.services.groups_filter import compile_group_conditions, group_matches, groups_markdown, markdown_literal
from app.widgets.including_query import IncludingQueryMixin
from app.widgets.text_search import TextSearchWidget
from app.widgets.groups import GroupsPage
from test_annotation_groups import controller_for, document


def query(*terms, mode="and", scope="current_document", page=0):
    return dict(conditions=[term if isinstance(term, dict) else dict(text=term) for term in terms],
                mode=mode, scope=scope, page_index=page)


def record(text, page=0, identifier="group-1"):
    return dict(group=identifier, page=page, root_text=text, root_available=True, title=text[:90], members=[
        dict(text=text, is_root=True, app_type="freetext"),
        dict(text="Highlit original\nsecond line", is_root=False, app_type="highlight")])


class MatchingTests(TestCase):
    def matches(self, text, q):
        return group_matches(record(text), q, compile_group_conditions(q))

    def test_full_root_content_and_not_member_text(self):
        self.assertTrue(self.matches("a" * 200 + " needle", query("needle")))
        self.assertFalse(self.matches("No match", query("Highlit original")))

    def test_and_or_and_case_follow_text_search(self):
        self.assertTrue(self.matches("red blue", query("red", "blue")))
        self.assertFalse(self.matches("red", query("red", "blue")))
        self.assertTrue(self.matches("red", query("red", "blue", mode="or")))
        self.assertFalse(self.matches("Red", query("red")))

    def test_phrase_whole_word_with_punctuation_and_wrapping(self):
        q = query(dict(text="As he entered", whole_word=True))
        self.assertTrue(self.matches("As he\nentered, he stopped.", q))
        self.assertFalse(self.matches("XAs he enteredly", q))

    def test_regex_and_invalid_regex(self):
        self.assertTrue(self.matches("She has written it.", query(dict(text=r"has\s+\w+", regex=True))))
        with self.assertRaises(Exception):
            compile_group_conditions(query(dict(text="[", regex=True)))

    def test_empty_query_shows_all_within_scope(self):
        q = query(scope="current_page", page=2)
        self.assertFalse(group_matches(record("", 0), q, []))
        self.assertTrue(group_matches(record("", 2), q, []))
        missing = record("", 2)
        missing["root_available"] = False
        self.assertTrue(group_matches(missing, q, []))
        self.assertFalse(group_matches(missing, query("a"), compile_group_conditions(query("a"))))


class MarkdownTests(TestCase):
    def test_full_text_order_metadata_and_escaping(self):
        root = "# Header\n\n" + "long content " * 30 + "END"
        records = [record(root), record("Another group", page=4, identifier="second")]
        records[0]["members"].append(dict(text="*extra*", is_root=False, app_type="freetext"))
        text = groups_markdown(records, r"C:\notes\Book.pdf", query("long content"),
                               stale=True, unsaved=True, exported_at=datetime(2026, 12, 8, tzinfo=timezone.utc))
        self.assertIn("END", text)
        self.assertIn(r"\# Header", text)
        self.assertIn("Highlit original", text)
        self.assertIn("> second line", text)
        self.assertIn(r"\*extra\*", text)
        self.assertLess(text.index("group\\-1"), text.index("GroupID：second"))
        self.assertIn("第 5 页（物理页码）", text)
        self.assertIn("尚未重新加载的结果快照", text)
        self.assertIn("加载时包含未保存修改", text)
        self.assertIn("2026-12-08", text)

    def test_empty_highlight_is_explicit_not_comment(self):
        row = record("Root")
        row["members"][1]["text"] = ""
        self.assertIn("未提取到高亮原文", groups_markdown([row], "book.pdf", query()))

    def test_carriage_returns_and_html_entities_are_literal(self):
        text = markdown_literal("first\r\nsecond\rthird &copy;\n    # heading")
        self.assertIn("first  \nsecond  \nthird &amp;copy;", text)
        self.assertIn("&#32;" * 4 + r"\# heading", text)


class FilteringControllerTests(TestCase):
    def setUp(self):
        self.doc, _, _ = document()
        self.addCleanup(self.doc.close)
        self.c, self.pane = controller_for(self.doc)
        self.c.refresh_context()
        self.c.doc_loaded = True
        self.c.snapshot = [record("red" if i % 2 else "blue", identifier=f"g-{i}") for i in range(250)]
        self.c.displayed = [record("previous")]
        self.c.snapshot_path = r"C:\notes\Source.pdf"
        self.c.window.record_recent_search_terms = Mock()
        self.queue = []
        timer = patch("app.controllers.groups_controller.QTimer.singleShot",
                      side_effect=lambda _delay, _parent, callback: self.queue.append(callback))
        timer.start()
        self.addCleanup(timer.stop)

    def drain(self):
        while self.queue:
            self.queue.pop(0)()

    def test_chunking_commits_only_completed_results(self):
        before = self.c.displayed
        self.c.start_filter(query("red"))
        self.queue.pop(0)()
        self.assertIs(before, self.c.displayed)
        self.c.widget.doc.set_records.assert_called_once_with([])  # initial owner switch only
        self.drain()
        self.assertEqual(len(self.c.displayed), 125)
        self.assertTrue(all(row["root_text"] == "red" for row in self.c.displayed))
        self.assertIsNone(self.c.filter_job)

    def test_cancel_and_late_callbacks_keep_previous_results(self):
        before, applied = self.c.displayed, deepcopy(self.c.applied_query)
        self.c.start_filter(query("red"))
        self.queue.pop(0)()
        self.c.cancel_filter()
        self.drain()
        self.assertIs(self.c.displayed, before)
        self.assertEqual(self.c.applied_query, applied)

    def test_switching_document_discards_running_job(self):
        self.c.start_filter(query("red"))
        self.pane.document = NS(doc=self.doc, path=Path("different.pdf"), is_dirty=False)
        self.c.refresh_context()
        self.drain()
        self.assertFalse(self.c.doc_loaded)
        self.assertEqual(self.c.displayed, [])

    def test_filter_survives_temporary_native_close_during_save(self):
        self.c.start_filter(query("red"))
        self.pane.doc = None
        self.drain()
        self.assertEqual(len(self.c.displayed), 125)
        self.assertTrue(self.c.doc_loaded)

    def test_mutation_marks_export_snapshot_stale_without_replacing_results(self):
        before = self.c.displayed
        self.c.note_mutation(self.pane)
        self.assertTrue(self.c.doc_stale)
        self.assertIs(self.c.displayed, before)
        self.c.widget.doc.stale.show.assert_called_once()

    def test_find_records_history_and_keeps_pending_edits_out_of_applied_query(self):
        self.c.records = Mock(side_effect=AssertionError("Find must only read the snapshot"))
        self.c.widget.doc.conditions.return_value = [dict(text="red")]
        self.c.widget.doc.include_mode_combo.currentData.return_value = "and"
        self.c.widget.doc.scope.currentData.return_value = "current_document"
        self.c.find()
        self.c.widget.doc.conditions.return_value = [dict(text="pending")]
        self.drain()
        self.assertEqual(self.c.applied_query["conditions"], [dict(text="red")])
        self.c.window.record_recent_search_terms.assert_called_once_with(["red"])

    def test_reload_reapplies_last_filter_not_pending_edits(self):
        self.c.applied_query = query("red")
        self.c.widget.doc.conditions.return_value = [dict(text="not applied")]
        self.c.records = Mock(return_value=[record("red"), record("blue")])
        self.c.load()
        self.drain()
        self.assertEqual([r["root_text"] for r in self.c.displayed], ["red"])
        self.assertEqual(self.c.applied_query["conditions"], [dict(text="red")])

    def test_export_uses_displayed_snapshot_without_rereading_pdf(self):
        self.c.records = Mock(side_effect=AssertionError("Export must only read the snapshot"))
        self.c.displayed = [record("Old root")]
        self.c.applied_query = query("Old")
        self.c.doc_stale = True
        self.c.widget.doc.conditions.return_value = [dict(text="not applied")]
        path = Path(__file__).resolve().parent / ("groups-export-test-" + uuid4().hex + ".md")
        try:
            with patch("app.controllers.groups_controller.GroupsExportDialog.choose",
                       return_value=dict(format="md", content="all", filename=path.name)), patch(
                       "app.controllers.groups_controller.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                self.c.export()
            text = path.read_text(encoding="utf-8")
            self.assertIn("Old root", text)
            self.assertIn("term1：Old", text)
            self.assertNotIn("not applied", text)
            self.assertIn("尚未重新加载的结果快照", text)
            self.c.window.show_error.assert_not_called()
        finally:
            path.unlink(missing_ok=True)


class QueryReuseTests(TestCase):
    def widget(self):
        widget = NS(query_kind="groups_filter", include_inputs=[Mock() for _ in range(4)],
                    whole_checks=[Mock() for _ in range(4)], regex_checks=[Mock() for _ in range(4)],
                    case_checks=[Mock() for _ in range(4)],
                    include_mode_combo=Mock(), scope=Mock())
        for name in ("conditions", "clear_terms", "query_state", "apply_query_state", "regex_toggled"):
            setattr(widget, name, MethodType(getattr(IncludingQueryMixin, name), widget))
        return widget

    def test_shared_component_is_used_by_both_views(self):
        self.assertIs(TextSearchWidget.conditions, IncludingQueryMixin.conditions)
        self.assertIs(GroupsPage.conditions, IncludingQueryMixin.conditions)

    def test_query_load_preserves_terms_and_regex_disables_whole_word(self):
        widget = self.widget()
        widget.regex_checks[0].isChecked.return_value = True
        for check in widget.regex_checks[1:]:
            check.isChecked.return_value = False
        state = dict(include_terms=["word", "two words"], include_whole_words=[False, True],
                     include_regexes=[True, False], include_mode="or", scope="current_page")
        widget.apply_query_state(state)
        widget.include_inputs[1].setText.assert_called_once_with("two words")
        widget.include_mode_combo.setCurrentIndex.assert_called_once_with(1)
        widget.scope.setCurrentIndex.assert_called_once_with(0)
        widget.whole_checks[0].setEnabled.assert_called_once_with(False)

    def test_clear_only_edits_controls(self):
        widget = self.widget()
        widget.search_requested = Mock()
        widget.clear_terms()
        widget.search_requested.assert_not_called()
        for edit in widget.include_inputs:
            edit.clear.assert_called_once()
