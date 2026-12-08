"""User examples plus sentence boundaries and pairing regressions; no GUI."""
from unittest import TestCase
from pathlib import Path
from threading import Event
from uuid import uuid4

import pymupdf as fitz

from app.services.syntax_analysis import analyze_text, load_model, STRUCTURES
from app.services.comparison_structures import AS_KEY, SO_KEY
from app.services.syntax_debug import sentence_details
from app.services.syntax_worker import analyze_pdf
from app.services.all_annotations_worker import file_version


EXAMPLES = [
    ("Nisseen had not so much as glanced back in my direction.", SO_KEY),
    ("Galaxies are as immense as atoms are small.", AS_KEY),
    ("The reason for this is not so much that he has at his command only a fairly limited vocabulary, but that he is suddenly thrust into the world of ideas.", SO_KEY),
    ("Just as the Japanese forced the issue against the Russian in 1904 by attacking Port Arthur without a declaration of war, so now on December 7, 1941, they struck at Pearl Harbor.", None),
    ("All these machines soon were produced far more thread than could be handled by the weaver.", None),
    ("Within a few years the railroad dominated long-distance traffic, for it could move passengers and freight faster and more cheaply than was possible by road and canal.", None),
    ("The industrial revolution had as profound an impact on women as did the agricultural revolution several millennia earlier.The industrial revolution had as profound an impact on women as did the agricultural revolution several millennia earlier.", AS_KEY),
    ("The atmosphere is as much a part of the earth as are its soils and the water of its lakes, rivers and oceans.", AS_KEY),
    ("The ideal listener stays both inside and outside the music as the moment it is played and enjoys it almost as much as the composer does at the moment he composes.", AS_KEY),
    ("Our society spends more than 50 times as much treating people sick as we invest in finding cures so people don't get sick in the first place.", AS_KEY),
    ('The Open Door was a program not so much of leaving China to the Chinese as of assuring that all outsiders should find it literally "open".', SO_KEY),
    ("They left without so much as saying goodbye.", SO_KEY),
    ("He had received not so much as a thank-you from Tiffany.", SO_KEY),
    ("The things will never be the same again.", None),
    ("He never so much as smiled.", SO_KEY),
    ("He did not smile even once.", None),
    ("I do everything for him, and he has never so much as made me a cup of coffee.", SO_KEY),
    ("He passed a hundred yards away and never so much as changed course to take a closer look.", SO_KEY),
    ("It was not so much the many blows he received as the lack of fighting spirit that led to his losing the game.", SO_KEY),
    ("It was not so much that I dislike her as that I just wasn't interested in the whole business.", SO_KEY),
    ("Small as it is, the ant is as much a creature as are all other animals on the earth.", AS_KEY),
]


class ComparisonTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nlp = load_model()

    def hits(self, text):
        return [h for r in analyze_text(self.nlp, text, include_tokens=True)
                for h in r["hits"] if h.get("kind") == "comparison"]

    def test_all_user_examples(self):
        for text, expected in EXAMPLES:
            with self.subTest(text=text):
                hits = self.hits(text)
                self.assertEqual({k for hit in hits for k in hit["labels"]}, {expected} if expected else set())
                for hit in hits:
                    self.assertEqual(text[hit["start"]:hit["end"]], hit["text"])
                    self.assertTrue(hit["reason"])

    def test_negative_variants_and_noncomparative_as(self):
        for text, expected in [
            ("She isn't as tall as her sister.", AS_KEY),
            ("She is not nearly as tall as her sister.", AS_KEY),
            ("She isn't so tall as her sister.", SO_KEY),
            ("He didn't so much as look back.", SO_KEY),
            ("She is not so careful as her sister.", SO_KEY),
            ("He is not so much a teacher but a friend.", SO_KEY),
            ("She has as many books as I do.", AS_KEY),
            ("As he arrived, he spoke as a friend.", None),
            ("He worked as a teacher and as a writer.", None),
            ("She is as tall when he arrived as a child.", None),
            ("He has so much work as a teacher.", None),
            ("He is so tired that he went home.", None),
            ("He was not angry when she was so tired as to fall asleep.", None),
        ]:
            with self.subTest(text=text):
                self.assertEqual({k for h in self.hits(text) for k in h["labels"]}, {expected} if expected else set())

    def test_sentence_boundaries_multiple_pairs_and_linebreaks(self):
        self.assertFalse(self.hits("She is as tall. As a child, he was small."))
        self.assertFalse(self.hits("He did not smile. She has so much work as a teacher."))
        text = "She is as tall as her sister and as clever as her brother."
        hits = self.hits(text)
        self.assertEqual(len(hits), 2)
        self.assertLessEqual(hits[0]["end"], hits[1]["start"])
        self.assertEqual(len(self.hits("She is as\ntall\nas her sister.")), 1)

    def test_original_offsets_and_debug_details(self):
        text = "He hasn\u2019t so much as smiled."
        records = analyze_text(self.nlp, text, include_tokens=True)
        hits = [h for r in records for h in r["hits"] if h.get("kind") == "comparison"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["text"], text[hits[0]["start"]:hits[0]["end"]])
        details = sentence_details(records[0])
        for field in ("Structure:", "Variant:", "Markers:", "Reason:"):
            self.assertIn(field, details)
        self.assertEqual(len(STRUCTURES), 8)

    def test_pdf_filters_counts_coordinates_and_annotation_exclusion(self):
        path = Path(__file__).parent / ("comparison_" + uuid4().hex + ".pdf")
        try:
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((50, 70), "She is as tall as her sister and as clever as her brother.")
                page.insert_text((50, 95), "He never so much as smiled.")
                page.add_freetext_annot(fitz.Rect(50, 120, 500, 150), "He never so much as looked back.")
                doc.save(path)
            for selected, expected_sentences, expected_structures in [
                ([AS_KEY, SO_KEY], 2, 3), ([AS_KEY], 1, 2), ([SO_KEY], 1, 1), ([], 0, 0),
            ]:
                with self.subTest(selected=selected):
                    events = []
                    request = dict(path=str(path), version=file_version(path), pages=None, structures=selected)
                    result = analyze_pdf(self.nlp, request, lambda k, d: events.append((k, d)) or True, Event())
                    self.assertEqual(result["matches"], expected_sentences)
                    self.assertEqual(result["constructions"], expected_structures)
                    records = [r for k, d in events if k == "batch" for r in d]
                    for record in records:
                        self.assertTrue(record["hit_rects"])
                        self.assertLess(max(fitz.Rect(r).y1 for r in record["hit_rects"]), 110)
                        self.assertTrue(set(record["selected_labels"]).issubset(selected))
        finally:
            path.unlink(missing_ok=True)
