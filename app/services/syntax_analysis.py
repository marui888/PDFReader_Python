"""English structure detection shared by the PDF and diagnostic interfaces.

Only primitive values leave this module; no spaCy or PDF object is retained by
the GUI. Structural matches are deliberately not semantic subjunctive claims.
"""
from __future__ import annotations

from app.services.postnominal_participle import (
    EXAMPLES as POSTNOMINAL_EXAMPLES, RULE_KEY as POSTNOMINAL_KEY,
    RULE_TITLE as POSTNOMINAL_TITLE, find_postnominal_participles,
)

from app.services.comparison_structures import STRUCTURES as COMPARISON_STRUCTURES, find_comparisons

MODEL_NAME = "en_core_web_sm"
RULE_VERSION = "7"
STRUCTURES = {
    "would_perfect": "would have + past participle (candidate)",
    "could_perfect": "could have + past participle (candidate)",
    "might_perfect": "might have + past participle (candidate)",
    "will_perfect": "will have + past participle",
    "progressive": "Progressive",
    POSTNOMINAL_KEY: POSTNOMINAL_TITLE,
    **COMPARISON_STRUCTURES,
}
EXAMPLES = [
    ("Contracted would", "He'd have gone.", ["would_perfect"]),
    ("Curly apostrophe", "He\u2019d have gone. He\u2019s working.", ["would_perfect", "progressive"]),
    ("Contracted had", "He'd gone.", []),
    ("Contracted is", "He's working.", ["progressive"]),
    ("Not progressive", "He's finished the task.", []),
    ("Adverb and negation", "She would probably not have written it.", ["would_perfect"]),
    ("Causative have", "I will have the report done.", []),
    ("Gerund", "Swimming is fun.", []),
    ("Progressive passive", "The car is being repaired.", ["progressive"]),
    ("Perfect progressive", "She would have been working.", ["would_perfect", "progressive"]),
    ("Past possibility", "He might have left.", ["might_perfect"]),
    ("Future perfect", "She will have finished.", ["will_perfect"]),
    ("Could perfect", "They could have taken the train.", ["could_perfect"]),
    ("Past progressive", "They were reading when I arrived.", ["progressive"]),
    ("Future progressive", "They will be waiting.", ["progressive"]),
    ("Object plus participle", "She could have her car repaired.", []),
]
EXAMPLES += POSTNOMINAL_EXAMPLES
EXAMPLES += [
    ("Equality comparison", "Galaxies are as immense as atoms are small.", ["as_comparison"]),
    ("Negative equality", "She is not as tall as her sister.", ["as_comparison"]),
    ("Not even", "He never so much as smiled.", ["negative_so_comparison"]),
    ("Without even", "They left without so much as saying goodbye.", ["negative_so_comparison"]),
]


def load_model():
    import spacy
    try:
        return spacy.load(MODEL_NAME, disable=["ner"])
    except OSError as exc:
        raise RuntimeError(
            "English model is unavailable. In this application's Python environment run: "
            "python -m spacy download en_core_web_sm"
        ) from exc


def model_info(nlp):
    import spacy
    return dict(model=MODEL_NAME, model_version=nlp.meta.get("version", "unknown"),
                spacy_version=spacy.__version__, rule_version=RULE_VERSION)


def token_record(token):
    return dict(text=token.text, lemma=token.lemma_, pos=token.pos_, tag=token.tag_,
                morph=str(token.morph), dep=token.dep_, head=token.head.text,
                start=token.idx, end=token.idx + len(token))


def phrase(token):
    # Restrict to the current sentence; relative clauses can otherwise include
    # most of a paragraph. This is an aid, not a complete clause parser.
    children = [t for t in token.subtree if token.sent.start <= t.i < token.sent.end]
    return token.doc[min(t.i for t in children):max(t.i for t in children) + 1].text if children else token.text


def analyze_doc(doc, *, include_tokens=False):
    records = []
    for sentence in doc.sents:
        hits, clauses = [], []
        for verb in sentence:
            if verb.pos_ not in ("VERB", "AUX") or verb.dep_ in ("aux", "auxpass"):
                continue
            auxiliaries = sorted((t for t in verb.children if t.dep_ in ("aux", "auxpass")), key=lambda t: t.i)
            chain = sorted([*auxiliaries, verb], key=lambda t: t.i)
            labels = []
            for modal in auxiliaries:
                lemma = modal.lemma_.lower()
                if lemma not in ("would", "could", "might", "will"):
                    continue
                have = next((t for t in auxiliaries if t.i > modal.i and t.lemma_ == "have"), None)
                if have is not None and any(t.i > have.i and t.tag_ == "VBN" for t in chain):
                    labels.append(lemma + "_perfect")
            if any(be.lemma_ == "be" and any(t.i > be.i and t.tag_ == "VBG" for t in chain)
                   for be in auxiliaries):
                labels.append("progressive")
            if not labels:
                continue
            subject_parent = verb
            while subject_parent.dep_ == "conj" and not any(t.dep_ in ("nsubj", "nsubjpass") for t in subject_parent.children):
                subject_parent = subject_parent.head
            subjects = [phrase(t) for t in subject_parent.children if t.dep_ in ("nsubj", "nsubjpass", "csubj")]
            objects = [phrase(t) for t in verb.children if t.dep_ in ("dobj", "obj", "iobj", "attr", "oprd")]
            start, end = chain[0].idx, chain[-1].idx + len(chain[-1])
            hits.append(dict(labels=labels, text=doc.text[start:end],
                             normalized=" ".join(t.lemma_ for t in chain), start=start, end=end,
                             evidence=[token_record(t) for t in chain]))
            clauses.append(dict(subject=subjects, predicate=verb.text, objects=objects,
                                note="Dependency-based aids; passive subjects are not agents."))
        hits.extend(find_postnominal_participles(sentence, token_record))
        hits.extend(find_comparisons(sentence, token_record))
        hits.sort(key=lambda hit: (hit["start"], hit["end"]))
        records.append(dict(text=sentence.text, start=sentence.start_char, end=sentence.end_char,
                            labels=list(dict.fromkeys(label for hit in hits for label in hit["labels"])),
                            hits=hits, clauses=clauses,
                            tokens=[token_record(t) for t in sentence] if include_tokens else []))
    return records


def analyze_text(nlp, text, *, include_tokens=False):
    if not text.strip():
        return []
    # Smart apostrophes are tokenized but not reliably lemmatized by the small
    # English model. One-for-one normalization preserves every PDF offset.
    normalized = text.translate({0x2019: "'", 0x2018: "'"})
    records = analyze_doc(nlp(normalized), include_tokens=include_tokens)
    for record in records:
        record["text"] = text[record["start"]:record["end"]]
        for token in record["tokens"]:
            token["text"] = text[token["start"]:token["end"]]
        for hit in record["hits"]:
            hit["text"] = text[hit["start"]:hit["end"]]
            if hit.get("kind") == "nominal_postmodifier":
                hit["nominal"] = text[hit["nominal_start"]:hit["nominal_end"]]
                hit["modifier"] = text[hit["modifier_start"]:hit["modifier_end"]]
            for token in hit["evidence"]:
                token["text"] = text[token["start"]:token["end"]]
            if hit.get("kind") == "comparison":
                hit["markers"] = " / ".join(t["text"] for t in hit["evidence"])
    return records
