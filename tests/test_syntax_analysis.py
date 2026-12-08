"""Non-GUI regression checks. Run: python -B -m unittest discover -s tests -v"""
from __future__ import annotations

from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

import pymupdf as fitz
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, Qt

from app.services.all_annotations_worker import file_version
from app.services.syntax_analysis import EXAMPLES, STRUCTURES, analyze_text, load_model
from app.services.syntax_worker import SyntaxService, analyze_pdf, page_text
from app.controllers.syntax_analysis_controller import SyntaxAnalysisController
from app.services.postnominal_participle import EXAMPLES as POSTNOMINAL_EXAMPLES, RULE_KEY
from app.widgets.syntax_analysis import sentence_details


class AnalysisTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nlp = load_model()

    def test_positive_and_negative_examples(self):
        for name, text, expected in EXAMPLES:
            with self.subTest(name=name):
                records = analyze_text(self.nlp, text, include_tokens=True)
                actual = {key for record in records for key in record["labels"]}
                self.assertEqual(actual, set(expected))
                self.assertTrue(all(record["tokens"] for record in records))

    def test_multiple_sentences_and_offsets(self):
        text = "She would have finished. They were working. Swimming is fun."
        records = analyze_text(self.nlp, text)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["labels"], ["would_perfect"])
        self.assertEqual(records[1]["labels"], ["progressive"])
        self.assertEqual(records[2]["labels"], [])
        for record in records:
            self.assertEqual(text[record["start"]:record["end"]], record["text"])
            for hit in record["hits"]:
                self.assertEqual(text[hit["start"]:hit["end"]], hit["text"])

    def test_curly_apostrophe(self):
        records = analyze_text(self.nlp, "He\u2019d have gone. He\u2019s working.")
        self.assertEqual(records[0]["labels"], ["would_perfect"])
        self.assertEqual(records[1]["labels"], ["progressive"])

    def test_postnominal_targets_and_recognition(self):
        expected = [
            ("parts", "unseen", "supplementary"),
            ("million", "sold", "dependency"),
            ("road", "not taken", "dependency"),
            ("man", "possessed", "dependency"),
            ("app", "ever written", "dependency"),
            ("managers", "gathered", "supplementary"),
            ("movies", "already made", "dependency"),
            ("projects", "discussed", "supplementary"),
        ]
        for (_name, text, _labels), (noun, modifier, method) in zip(POSTNOMINAL_EXAMPLES, expected):
            with self.subTest(noun=noun):
                records = analyze_text(self.nlp, text, include_tokens=True)
                hits = [h for r in records for h in r["hits"] if RULE_KEY in h["labels"]]
                self.assertEqual(len(hits), 1, hits)
                hit = hits[0]
                self.assertEqual(hit["noun"], noun)
                self.assertEqual(hit["modifier"], modifier)
                self.assertEqual(hit["recognition"], method)
                self.assertTrue(hit["reason"])
                self.assertEqual(text[hit["start"]:hit["end"]], hit["text"])
                self.assertEqual(text[hit["nominal_start"]:hit["nominal_end"]], hit["nominal"])
                self.assertEqual(text[hit["modifier_start"]:hit["modifier_end"]], modifier)
                details = "\n".join(sentence_details(r) for r in records)
                self.assertIn("Nominal: " + hit["nominal"], details)
                self.assertIn("Postposed modifier: " + modifier, details)
                self.assertIn("Recognition:", details)

    def test_postnominal_extra_positive_and_negative_contexts(self):
        positives = [
            ("The parts unseen were important.", "unseen"),
            ("The books being sold are new.", "being sold"),
            ("the books referred to", "referred to"),
            ("books not referred to", "not referred to"),
            ("the road not taken", "not taken"),
            ("the movies already made.", "already made"),
            ("The books referred to are on the table.", "referred to"),
        ]
        for text, modifier in positives:
            with self.subTest(text=text):
                hits = [h for r in analyze_text(self.nlp, text) for h in r["hits"] if RULE_KEY in h["labels"]]
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["modifier"], modifier)
        for text in [
            "The books sold quickly.", "Six million sold.", "The road led home.",
            "The managers who gathered spoke.", "The managers that had gathered spoke.",
            "The books that were sold were old.", "The book she had written was new.",
            "The books have sold well.", "The man was tired.", "The green books lay there.",
            "The managers gathered and were tired.", "The reports he reviewed were helpful.",
            "on more than forty interviews with Jobs conducted over two years",
            "I read the books referred to in the report.",
            "The books referred to by the author are useful.",
            "The reports reviewed yesterday were helpful.",
            "The projects discussed yesterday included two new ideas.",
            "The man chosen by the board spoke.",
            "He was a man possessed by ambition.",
            "The book written quickly was poor.",
            "The books to be sold are new.",
        ]:
            with self.subTest(text=text):
                self.assertFalse(any(RULE_KEY in r["labels"] for r in analyze_text(self.nlp, text)))

    def test_pages_indicated_full_paragraph(self):
        text = (
            "Tree diagrams for the expressions listed in [1\u201340] below are given on the pages indicated. "
            "The conventions used in the diagrams are explained in the commentaries on [1] (the major concepts), "
            "[3] (for the \u2018gap\u2019 notation), and [8] (for the abbreviatory triangle)."
        )
        records = analyze_text(self.nlp, text, include_tokens=True)
        hits = [h for r in records for h in r["hits"] if RULE_KEY in h["labels"]]
        self.assertEqual(len(hits), 1, hits)
        hit = hits[0]
        self.assertEqual(hit["noun"], "pages")
        self.assertEqual(hit["nominal"], "the pages")
        self.assertEqual(hit["modifier"], "indicated")
        self.assertEqual(hit["recognition"], "supplementary")
        self.assertEqual(text[hit["start"]:hit["end"]], "the pages indicated")
        self.assertIn("conjunct governor", hit["reason"])

    def test_pp_conj_repair_keeps_real_predicates_and_nonterminal_modifiers_excluded(self):
        for text in [
            "The notes were printed on the pages and distributed.",
            "They worked on the pages and rested.",
            "He worked on the pages, but she indicated the figures.",
            "He worked on the pages which indicated the figures.",
            "He worked on the pages that he indicated.",
            "Tree diagrams are given on the pages indicated below.",
            "Tree diagrams are given on the pages indicated in the report.",
            "Tree diagrams are given on the pages to be indicated.",
            "The pages indicated the answer.",
        ]:
            with self.subTest(text=text):
                self.assertFalse(any(RULE_KEY in r["labels"] for r in analyze_text(self.nlp, text)))

    def test_infinitives_and_misparsed_pp_predicate_are_excluded(self):
        for name, text, expected in POSTNOMINAL_EXAMPLES:
            if expected:
                continue
            with self.subTest(name=name):
                records = analyze_text(self.nlp, text, include_tokens=True)
                self.assertFalse(any(RULE_KEY in record["labels"] for record in records))
        # A to-infinitive elsewhere or a trailing prepositional to must not
        # disable a legitimate bare modifier in the same sentence.
        for text in ["To begin, he was a man possessed.", "books not referred to",
                     "The books referred to are on the table."]:
            with self.subTest(text=text):
                self.assertTrue(any(RULE_KEY in record["labels"] for record in analyze_text(self.nlp, text)))

    def test_explicit_predicates_are_not_overridden_by_following_copulas(self):
        texts = [
            "It finally sank in. Jobs realized there was no appeal, no way to warp the reality.",
            "Jobs realized there was no appeal, no way to warp the reality.",
            "He knew there was a problem.", "Jobs reported there were problems.",
            "Jobs realized he was wrong.", "The managers discovered the system was broken.",
            "She understood there was no choice.",
        ]
        for text in texts:
            with self.subTest(text=text):
                records = analyze_text(self.nlp, text, include_tokens=True)
                self.assertFalse(any(RULE_KEY in record["labels"] for record in records))
        from app.services.postnominal_participle import has_clause_subject, outer_copula_boundary
        doc = self.nlp("Jobs realized there was no appeal.")
        realized = next(t for t in doc if t.text == "realized")
        was = next(t for t in doc if t.text == "was")
        self.assertTrue(has_clause_subject(was))
        self.assertIsNone(outer_copula_boundary(realized, realized.sent))

    def test_postnominal_pdf_filter_counts_and_marker_bounds(self):
        path = Path(__file__).parent / ("syntax_postnominal_" + uuid4().hex + ".pdf")
        try:
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((50, 70), "He was a man possessed. She was working.")
                page.insert_text((50, 100), "The managers gathered.")
                page.insert_text((50, 120), "on more than forty interviews with Jobs conducted over two years")
                page.add_freetext_annot(fitz.Rect(50, 130, 400, 160), "The parts unseen.")
                doc.save(path)
            events = []
            request = dict(path=str(path), version=file_version(path), pages=None, structures=[RULE_KEY])
            result = analyze_pdf(self.nlp, request, lambda kind, data: events.append((kind, data)) or True, Event())
            self.assertEqual(result["matches"], 1)
            self.assertEqual(result["constructions"], 1)
            records = [r for kind, data in events if kind == "batch" for r in data]
            self.assertEqual(records[0]["selected_labels"], [RULE_KEY])
            self.assertTrue(all(50 < fitz.Rect(rect).y0 < 80 for rect in records[0]["hit_rects"]))
        finally:
            path.unlink(missing_ok=True)

    def test_pdf_annotation_exclusion_scope_and_locations(self):
        path = Path(__file__).parent / ("syntax_" + uuid4().hex + ".pdf")
        try:
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((50, 70), "She would have finished. They were working.")
                page.add_freetext_annot(fitz.Rect(50, 120, 400, 155), "He might have escaped.")
                page.set_rotation(90)
                page = doc.new_page()
                page.insert_text((50, 70), "They could have gone.")
                doc.save(path)
            events = []
            request = dict(path=str(path), version=file_version(path), pages=[0], structures=list(STRUCTURES))
            result = analyze_pdf(self.nlp, request, lambda kind, data: events.append((kind, data)) or True, Event())
            self.assertEqual(result["matches"], 2)
            self.assertEqual(result["pages"], 1)
            records = [r for kind, data in events if kind == "batch" for r in data]
            self.assertEqual(len(records), 2)
            self.assertNotIn("might_perfect", {k for r in records for k in r["labels"]})
            self.assertTrue(all(50 < fitz.Rect(rect).y0 < 80 for r in records for rect in r["hit_rects"]))
            with fitz.open(path) as doc:
                from app.services.pdf_text_extract import page_body_rawdict
                text, locations = page_text(page_body_rawdict(doc[0]))
                self.assertEqual(len(text), len(locations))
                self.assertEqual(len(list(doc[0].annots())), 1)
            request["pages"] = None
            result = analyze_pdf(self.nlp, request, lambda *_args: True, Event())
            self.assertEqual(result["matches"], 3)
            request["structures"] = ["could_perfect"]
            result = analyze_pdf(self.nlp, request, lambda *_args: True, Event())
            self.assertEqual(result["matches"], 1)
            request["version"] = (0, 0)
            with self.assertRaisesRegex(RuntimeError, "changed"):
                analyze_pdf(self.nlp, request, lambda *_args: True, Event())
        finally:
            path.unlink(missing_ok=True)


class ServiceTests(TestCase):
    """Uses a real child process and QThread, with no QApplication or GUI."""

    def test_queued_delivery_keeps_main_event_loop_responsive(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        service, loop, timer, deadline = SyntaxService(), QEventLoop(), QTimer(), QTimer()
        events, ticks = [], []

        def receive(_job, kind, data):
            events.append((kind, data))
            if kind == "finished":
                loop.quit()

        service.message_received.connect(receive, Qt.ConnectionType.QueuedConnection)
        timer.timeout.connect(lambda: ticks.append(1))
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        try:
            timer.start(10)
            deadline.start(30000)
            service.submit(dict(kind="text", text="She would have been working."))
            loop.exec()
            self.assertTrue(any(kind == "done" for kind, _data in events), events)
            self.assertGreater(len(ticks), 5)
        finally:
            timer.stop()
            deadline.stop()
            service.shutdown()
            app.processEvents()

    def test_reuse_cancellation_and_restart(self):
        service = SyntaxService()
        events = []
        finished = Event()

        def receive(job, kind, data):
            events.append((job, kind, data))
            if kind == "finished":
                finished.set()

        service.message_received.connect(receive, Qt.ConnectionType.DirectConnection)
        try:
            def run(request):
                finished.clear()
                job = service.submit(request)
                self.assertTrue(finished.wait(45), "Background task timed out")
                output = [(kind, data) for j, kind, data in events if j == job]
                self.assertFalse([data for kind, data in output if kind == "error"], output)
                return output

            first = run(dict(kind="text", text="She would have been working."))
            self.assertTrue(any(kind == "status" and "Loading" in data for kind, data in first))
            self.assertTrue(any(kind == "done" for kind, _ in first))
            second = run(dict(kind="examples"))
            self.assertFalse(any(kind == "status" and "Loading" in data for kind, data in second))
            results = next(data for kind, data in second if kind == "done")
            self.assertTrue(all(case["passed"] for case in results["cases"]))
            path = Path(__file__).parent / ("syntax_service_" + uuid4().hex + ".pdf")
            try:
                with fitz.open() as doc:
                    page = doc.new_page()
                    page.insert_text((50, 70), "She might have left. They are working.")
                    doc.save(path)
                pdf_events = run(dict(kind="pdf", path=str(path), version=file_version(path),
                                      pages=None, structures=list(STRUCTURES)))
                pdf_result = next(data for kind, data in pdf_events if kind == "done")
                self.assertEqual(pdf_result["matches"], 2)
                self.assertTrue(any(kind == "batch" for kind, _ in pdf_events))
                # The worker must release the PDF before reporting completion.
                renamed = path.with_suffix(".moved.pdf")
                path.rename(renamed)
                renamed.rename(path)
            finally:
                path.unlink(missing_ok=True)
            finished.clear()
            job = service.submit(dict(kind="text", text="She was working. " * 10000))
            started = monotonic()
            service.cancel()
            self.assertTrue(service.cancel_and_wait())
            self.assertTrue(finished.wait(3))
            self.assertLess(monotonic() - started, 3)
            self.assertFalse(any(j == job and kind == "done" for j, kind, _ in events))
            third = run(dict(kind="text", text="They are reading."))
            self.assertTrue(any(kind == "done" for kind, _ in third))
        finally:
            service.shutdown()
            self.assertFalse(service.isRunning())


class LifecycleTests(TestCase):
    def setUp(self):
        self.controller = SyntaxAnalysisController(None)
        self.controller.service = Mock()
        self.controller.service.cancel_and_wait.return_value = True
        self.controller.stop_markers = Mock()
        self.controller.view = Mock()
        self.controller.panel = Mock()
        self.owner = SimpleNamespace(path=Path(__file__), doc=SimpleNamespace(is_closed=False))
        self.controller.window = SimpleNamespace(reading_workspace=SimpleNamespace(active=SimpleNamespace(document=self.owner)))
        self.controller.owner = self.owner
        self.controller.native_id = id(self.owner.doc)
        self.controller.active_document = lambda: self.owner
        self.controller.job_owner = self.owner
        self.controller.job_native_id = id(self.owner.doc)
        self.controller.job_id = "current"
        self.controller.job_kind = "pdf"
        self.controller.job_page = self.controller.view
        self.controller.accept_results = True

    def test_reject_late_batches_after_cancel_or_switch(self):
        controller = self.controller
        controller.cancel()
        controller.handle_event("current", "batch", [{"text": "obsolete"}])
        controller.view.model.append.assert_not_called()
        controller.accept_results = True
        controller.active_document = lambda: None
        controller.handle_event("current", "batch", [{"text": "wrong PDF"}])
        controller.view.model.append.assert_not_called()
        controller.handle_event("previous", "error", "obsolete error")
        controller.view.status.setText.assert_called_once_with("Analysis cancelled.")

    def test_save_waits_for_reader_and_reopen_refreshes_version(self):
        controller = self.controller
        controller.before_save(self.owner)
        controller.service.cancel_and_wait.assert_called_once()
        controller.view.clear_results.assert_called()
        controller.after_save(self.owner)
        self.assertEqual(controller.version, file_version(__file__))
        self.assertEqual(controller.native_id, id(self.owner.doc))
        controller.service.cancel_and_wait.return_value = False
        with self.assertRaisesRegex(RuntimeError, "has not stopped"):
            controller.before_save(self.owner)
