"""Per-term case settings and compatibility checks without GUI startup."""
from types import MethodType, SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

import pymupdf as fitz

from app.services.text_match import TermCondition, literal_match_spans, term_matches, term_match_count, term_first_match
from app.services.pdf_text_search import compile_conditions, search_block
from app.services.groups_filter import compile_group_conditions, group_matches
from app.services.freetext_batch import find_freetext_matches
from app.widgets.including_query import IncludingQueryMixin
from app.widgets.freetext_batch import FreeTextBatchWidget
from app.widgets.term_options import update_regex_options


class Box:
    def __init__(self, value=False):
        self.value, self.enabled = value, True

    def setChecked(self, value): self.value = value
    def isChecked(self): return bool(self.value)
    def setEnabled(self, value): self.enabled = value
    def text(self): return str(self.value) if self.value else ""
    def setText(self, value): self.value = value
    def clear(self): self.value = ""


class TermCaseTests(TestCase):
    def test_sensitive_and_insensitive_literal_whole_and_regex(self):
        for whole, regex in ((False, False), (True, False), (False, True)):
            insensitive = TermCondition("cat", whole, regex, False)
            sensitive = TermCondition("cat", whole, regex, True)
            self.assertTrue(term_matches("CAT", insensitive))
            self.assertFalse(term_matches("CAT", sensitive))
            self.assertEqual(term_match_count("CAT cat", insensitive), 2)
            self.assertEqual(term_first_match("CAT cat", sensitive), (4, 7))

    def test_insensitive_positions_refer_to_original_unicode_text(self):
        self.assertEqual(list(literal_match_spans("İ CAT cat", "cat", case_sensitive=False)), [(2, 5), (6, 9)])

    def test_whole_word_punctuation_and_inline_regex_case(self):
        self.assertTrue(term_matches("AS HE ENTERED,", TermCondition("as he entered", True, False, False)))
        self.assertFalse(term_matches("cats", TermCondition("cat", True, False, False)))
        self.assertEqual(term_match_count("CAT cat", TermCondition("(?-i:cat)", False, True, False)), 1)

    def test_native_freetext_search_count_and_position(self):
        with fitz.open() as doc:
            page = doc.new_page()
            page.add_freetext_annot((10, 10, 200, 50), "CAT cat")
            for sensitive, count, start in ((False, 2, 0), (True, 1, 4)):
                result, warnings = find_freetext_matches(doc, [dict(text="cat", case_sensitive=sensitive)])
                self.assertEqual(len(result), 1)
                self.assertEqual((result[0].match_count, result[0].first_match_start), (count, start))

    def test_pdf_text_search_keeps_original_hit_coordinates(self):
        text = "CAT cat"
        block = dict(bbox=[0, 0, 70, 10], lines=[dict(spans=[dict(chars=[dict(c=c, bbox=[i*10, 0, (i+1)*10, 10])
                                                                                   for i, c in enumerate(text)])])])
        conditions = [dict(text="cat", case_sensitive=False, whole_word=True)]
        found = search_block(block, 0, 0, compile_conditions(conditions), "and")
        self.assertEqual(found["text"], text)
        self.assertEqual(found["match_count"], 2)
        self.assertEqual(found["first_position"], 0)

    def test_groups_use_per_term_case(self):
        row = dict(page=0, root_text="CAT")
        for sensitive, matches in ((False, True), (True, False)):
            q = dict(conditions=[dict(text="cat", case_sensitive=sensitive)])
            self.assertEqual(group_matches(row, q, compile_group_conditions(q)), matches)

    def test_legacy_engine_callers_keep_sensitive_default(self):
        self.assertFalse(term_matches("CAT", TermCondition("cat")))


class CaseControlsTests(TestCase):
    def widget(self, freetext=False):
        w = NS(include_inputs=[Box() for _ in range(4)], whole_checks=[Box() for _ in range(4)],
               regex_checks=[Box() for _ in range(4)], case_checks=[Box() for _ in range(4)],
               include_mode_combo=Mock(), scope=Mock(), query_kind="groups_filter")
        cls = IncludingQueryMixin
        if freetext:
            cls = FreeTextBatchWidget
            w.include_whole_word_checks, w.include_regex_checks, w.include_case_checks = w.whole_checks, w.regex_checks, w.case_checks
            w.exclude_inputs, w.exclude_mode_combo, w.scope_combo = [Box(), Box()], Mock(), Mock()
            for combo in (w.include_mode_combo, w.exclude_mode_combo, w.scope_combo):
                combo.findData.return_value = 0
            w.include_mode_combo.currentData.return_value = "and"
            w.exclude_mode_combo.currentData.return_value = "or"
            w.scope_combo.currentData.return_value = "current_document"
            w.replace_input, w.replace_target_input = Box(), Box()
            w.replace_whole_word_checkbox, w.replace_regex_checkbox = Box(), Box()
            for name in ("current_include_mode", "current_exclude_mode", "current_scope", "first_include_term",
                         "current_include_conditions", "on_include_regex_toggled"):
                setattr(w, name, MethodType(getattr(cls, name), w))
        else:
            w.regex_toggled = MethodType(cls.regex_toggled, w)
            w.conditions = MethodType(cls.conditions, w)
        for name in ("query_state", "apply_query_state"):
            setattr(w, name, MethodType(getattr(cls, name), w))
        return w

    def test_regex_clears_and_disables_other_switches(self):
        whole, case = Box(True), Box(True)
        update_regex_options(whole, case, True)
        self.assertFalse(whole.value or case.value or whole.enabled or case.enabled)
        update_regex_options(whole, case, False)
        self.assertTrue(whole.enabled and case.enabled)
        self.assertFalse(whole.value or case.value)

    def test_old_files_default_to_insensitive_and_new_files_roundtrip(self):
        for freetext in (False, True):
            with self.subTest(freetext=freetext):
                w = self.widget(freetext)
                w.apply_query_state(dict(include_terms=["cat"]))
                self.assertEqual(w.query_state()["include_case_sensitive"], [False]*4)
                w.case_checks[0].setChecked(True)
                state = w.query_state()
                restored = self.widget(freetext)
                restored.apply_query_state(state)
                self.assertTrue(restored.case_checks[0].isChecked())
                conditions = restored.current_include_conditions() if freetext else restored.conditions()
                self.assertTrue(conditions[0]["case_sensitive"])

    def test_load_regex_overrides_saved_whole_and_case(self):
        for freetext in (False, True):
            w = self.widget(freetext)
            w.apply_query_state(dict(include_terms=["cat"], include_regexes=[True],
                                    include_whole_words=[True], include_case_sensitive=[True]))
            self.assertFalse(w.case_checks[0].isChecked())
            self.assertFalse(w.whole_checks[0].isChecked())
            self.assertFalse(w.case_checks[0].enabled)
