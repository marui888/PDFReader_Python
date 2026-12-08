"""Experimental noun + postposed participle detector (拖后单身狗).

Layer one follows nominal modifier dependencies. Layer two is deliberately
bounded: participial adjectives and an adjacent PP nominal plus a mis-tagged
participle when there is a separate, explicit finite clause. These are
heuristics, not repairs to spaCy's parse or semantic guarantees.
"""
from __future__ import annotations

RULE_KEY = "postnominal_participle"
RULE_TITLE = "拖后单身狗 (postposed participle)"
NOMINAL_POS = {"NOUN", "PROPN", "NUM"}
SUBJECT_DEPS = {"nsubj", "nsubjpass", "csubj", "csubjpass"}
MODIFIER_DEPS = {"acl", "relcl", "amod"}
PP_FALLBACK_DEPS = MODIFIER_DEPS | {"advcl", "ccomp", "xcomp", "ROOT"}
RELATIVES = {"who", "whom", "whose", "which", "that", "where", "when"}
# A small, explicit participial-adjective vocabulary is safer than accepting
# every adjective ending in -en (e.g. green, wooden). Extend with countertests.
PARTICIPIAL_ADJECTIVES = {
    "unseen", "unheard", "unspoken", "unknown", "unwritten", "unbroken",
    "untouched", "unchanged", "unfinished", "unnoticed", "hidden", "forgotten",
    "broken", "chosen", "frozen", "lost", "left", "tired", "concerned",
    "involved", "required",
}
IRREGULAR_PARTICIPLES = {
    "been", "become", "begun", "bent", "bound", "bought", "brought", "built",
    "caught", "chosen", "come", "cost", "cut", "dealt", "done", "drawn", "driven",
    "eaten", "fallen", "fed", "felt", "found", "forgotten", "frozen", "given",
    "gone", "grown", "heard", "held", "hidden", "hit", "hurt", "kept", "known",
    "laid", "led", "left", "lent", "let", "lost", "made", "meant", "met", "paid",
    "put", "read", "ridden", "risen", "run", "said", "seen", "sent", "set",
    "shown", "shut", "sold", "spent", "split", "spoken", "stood", "stolen",
    "struck", "sung", "sunk", "sat", "sworn", "swum", "taken", "taught",
    "thought", "thrown", "told", "understood", "woken", "worn", "won", "written",
}

EXAMPLES = [
    ("拖后 1: parts unseen",
     "Jobs\u2019s father had once taught him that a drive for perfection meant caring "
     "about the craftsmanship even of the parts unseen.", [RULE_KEY]),
    ("拖后 2: six million sold",
     "The Apple II would be marketed, in various models, for the next sixteen "
     "years, with close to six million sold.", [RULE_KEY]),
    ("拖后 3: road not taken", "In fact we can see where the road not taken led.", [RULE_KEY]),
    ("拖后 4: man possessed", "He was a man possessed.", [RULE_KEY]),
    ("拖后 5: app ever written",
     "iTunes for Windows is probably the best Windows app ever written.", [RULE_KEY]),
    ("拖后 6: managers gathered",
     "In front of the two hundred managers gathered, he pulled the iPod out of his pocket.", [RULE_KEY]),
    ("拖后 7: movies already made",
     "He was referring to the fact that for the movies already made.", ["progressive", RULE_KEY]),
    ("拖后 8: projects discussed",
     "at most of his annual Top 100 retreats, the tablet was among the future projects discussed.", [RULE_KEY]),
    ("拖后反例 11: that erupted",
     "The only thing it didn\u2019t seem to know how to do was to wait for the wild "
     "cheering and shrieks that erupted.", []),
    ("拖后反例 22: that ran", "That was the only app that ran.", []),
    ("拖后反例 33: who upgraded",
     "a Mac user who upgraded would notice a lot of new features but not a whole new interface.", []),
    ("拖后反例: referred to in the report", "I read the books referred to in the report.", []),
    ("拖后: stranded preposition fragment", "the books referred to", [RULE_KEY]),
    ("拖后: not referred to", "books not referred to", [RULE_KEY]),
    ("拖后: not taken fragment", "the road not taken", [RULE_KEY]),
    ("拖后: already made fragment", "the movies already made.", [RULE_KEY]),
    ("拖后: stranded preposition before predicate", "The books referred to are on the table.", [RULE_KEY]),
    ("拖后反例: conducted over two years",
     "on more than forty interviews with Jobs conducted over two years", []),
    ("拖后反例: trailing time adverb", "The projects discussed yesterday included two new ideas.", []),
    ("拖后反例: trailing agent", "He was a man chosen by the board.", []),
    ("拖后反例: subject + predicate", "The managers gathered.", []),
    ("拖后反例: passive predicate", "The books were sold.", []),
    ("拖后反例: preposed participle", "The broken books lay there.", []),
    ("拖后反例: explicit passive relative", "The man who was chosen spoke.", []),
    ("拖后反例: omitted relative pronoun", "The book I bought was new.", []),
    ("拖后反例: finite subordinate clause", "He knew that the managers gathered.", []),
    ("拖后反例: adjective, not participle", "He saw something green.", []),
    ("拖后反例: causative complement", "He had the report written.", []),
    ("拖后反例: computer time to get started",
     "enough to rent a cutting-edge Teletype ASR-33 and pay for enough computer time to get started", []),
    ("拖后反例: directions to get started",
     "On the wall next to the terminal, a teacher had tacked up a half sheet of paper "
     "with the most rudimentary directions to get started", []),
    ("拖后反例: facts to be memorized",
     "He blew up the notion of science as a collection of proven facts to be rotely memorized", []),
    ("拖后反例: end won is a predicate",
     "Whoever had the highest value portfolio at the end won.", []),
    ("拖后反例: work to be done", "There was still a ton of work to be done.", []),
    ("拖后反例: infinitival passive", "The books to be sold are new.", []),
    ("拖后反例: Jobs realized there was",
     "It finally sank in. Jobs realized there was no appeal, no way to warp the reality.", []),
    ("拖后反例: realized existential clause",
     "Jobs realized there was no appeal, no way to warp the reality.", []),
    ("拖后反例: knew existential clause", "He knew there was a problem.", []),
    ("拖后反例: reported existential clause", "Jobs reported there were problems.", []),
    ("拖后反例: realized ordinary subject", "Jobs realized he was wrong.", []),
    ("拖后反例: discovered embedded subject", "The managers discovered the system was broken.", []),
    ("拖后反例: understood existential clause", "She understood there was no choice.", []),
]


def is_participle_candidate(token):
    if token.tag_ == "VBN":
        return True
    if token.pos_ == "ADJ":
        return token.lower_ in PARTICIPIAL_ADJECTIVES
    return token.tag_ == "VBD" and (token.lower_.endswith("ed") or token.lower_ in IRREGULAR_PARTICIPLES)


def nearest_nominal(token, sentence):
    index = token.i - 1
    while index >= sentence.start:
        previous = token.doc[index]
        if previous.pos_ == "ADV" or previous.dep_ == "neg" or previous.lower_ in ("not", "never"):
            index -= 1
            continue
        return previous if previous.pos_ in NOMINAL_POS else None
    return None


def nominal_start(noun, sentence):
    allowed = {"det", "predet", "amod", "compound", "nummod", "poss", "quantmod"}
    start = noun.i
    for child in noun.lefts:
        if child.dep_ in allowed:
            start = min(start, *(t.i for t in child.subtree if sentence.start <= t.i < noun.i))
    return start


def has_relative_or_subject(participle, noun):
    # Check only this modifier, not a surrounding relative clause. In
    # 'where the road not taken led', where belongs to led, not taken.
    for child in participle.children:
        if child.dep_ in SUBJECT_DEPS and child.i != noun.i:
            return True
        if child.lower_ in RELATIVES and child.dep_ in ("mark", "advmod", "dobj", "pobj"):
            return True
    return any(t.lower_ in RELATIVES or t.tag_ in ("WP", "WP$", "WDT", "WRB")
               for t in participle.doc[noun.i + 1:participle.i])


def own_auxiliaries(participle):
    return [t for t in participle.children if t.dep_ in ("aux", "auxpass", "cop")]


def has_clause_subject(token):
    # Existential there (expl / EX) also establishes a new clause. Absence of
    # nsubj alone does not imply that a following copula shares the old noun.
    return any(t.dep_ in SUBJECT_DEPS or t.dep_ == "expl" or t.tag_ == "EX" for t in token.children)


def has_infinitival_to(participle):
    # Inspect this candidate's auxiliary chain only. A preceding infinitive
    # elsewhere in the sentence, or the trailing preposition in 'referred to',
    # must not cause rejection. Some parses attach to to be/get rather than
    # directly to the past participle, so walk auxiliary children as well.
    pending, seen = [participle], set()
    while pending:
        token = pending.pop()
        if token.i in seen:
            continue
        seen.add(token.i)
        for child in token.children:
            if (child.i < participle.i and child.lower_ == "to" and child.tag_ == "TO"
                    and child.dep_ in ("aux", "mark")):
                return True
            if child.dep_ in ("aux", "auxpass", "cop"):
                pending.append(child)
    return False


def has_other_finite_clause(sentence, participle):
    for token in sentence:
        if token.i == participle.i or token.pos_ not in ("VERB", "AUX"):
            continue
        if any(t.dep_ in SUBJECT_DEPS for t in token.children):
            if token.tag_ in ("VBD", "VBP", "VBZ", "MD") or any(
                t.dep_ in ("aux", "auxpass") and t.tag_ in ("VBD", "VBP", "VBZ", "MD") for t in token.children
            ):
                return True
    return False


def modifier_bounds(participle, noun, sentence):
    # Include local negation, adverbs and phrase complements, but never a
    # surrounding subject/predicate accidentally attached by the parser.
    allowed = {"advmod", "npadvmod", "neg", "prt", "prep", "agent", "acomp", "oprd", "dative", "dobj"}
    indices = {participle.i}
    for child in participle.children:
        if child.dep_ in allowed:
            for token in child.subtree:
                if noun.i < token.i < sentence.end and not token.is_punct:
                    indices.add(token.i)
    auxiliaries = own_auxiliaries(participle)
    indices.update(t.i for t in auxiliaries if noun.i < t.i < participle.i)
    return min(indices), max(indices) + 1


def stranded_preposition(participle, sentence):
    """A narrow fallback for 'books referred to [are ...]' misparsed as ROOT."""
    index = participle.i + 1
    if index >= sentence.end:
        return None
    token = participle.doc[index]
    if token.lower_ not in ("to", "for", "of", "about", "with", "on", "upon", "at", "in", "from", "by"):
        return None
    remainder = [t for t in participle.doc[index + 1:sentence.end] if not t.is_punct]
    if not remainder:
        return token
    # An independent following finite copula is evidence that this earlier
    # participle is not the noun's sole predicate. Do not accept 'to be ...'.
    following = remainder[0]
    if following.lower_ in ("am", "is", "are", "was", "were") and not has_clause_subject(following):
        return token
    return None


def outer_copula_boundary(participle, sentence):
    # Used only to bound an ALREADY accepted modifier. A following copula must
    # never authorize overriding a subject + ROOT predicate. Coordination and
    # new-clause subjects/expletives cannot be silently crossed.
    for token in participle.doc[participle.i + 1:min(sentence.end, participle.i + 16)]:
        if token.is_punct or token.pos_ in ("CCONJ", "SCONJ") or token.dep_ == "expl" or token.tag_ == "EX":
            return None
        if token.lower_ in ("am", "is", "are", "was", "were"):
            if not has_clause_subject(token):
                return token
            return None
        if token.pos_ in ("VERB", "AUX") and token.tag_ in ("VBD", "VBP", "VBZ", "MD"):
            return None
    return None


def terminal_modifier_end(participle, sentence):
    """Require a bare terminal participle, allowing only stranded verb endings.

    Local right dependents (time/place adverbs, agents, objects, complements,
    coordinated modifiers, etc.) disqualify the candidate. A separate following
    finite copula is outside the modifier, even when spaCy attaches it here.
    """
    end = participle.i + 1
    copula = outer_copula_boundary(participle, sentence)
    if end < sentence.end:
        following = participle.doc[end]
        # The small model can attach a trailing adverb to the outer predicate
        # ('written quickly was poor'). Apply the intentionally strict surface
        # boundary before trusting that attachment.
        if following.pos_ == "ADV" or following.dep_ in ("npadvmod", "neg"):
            return None
        if following.pos_ == "ADP" and following.dep_ != "prt":
            if (list(following.children) or (end + 1 < sentence.end
                    and not participle.doc[end + 1].is_punct
                    and (copula is None or end + 1 != copula.i))):
                return None
    for child in participle.rights:
        if child.is_punct or (copula is not None and child.i == copula.i):
            continue
        if child.dep_ == "prt" and not list(child.children):
            end = max(end, child.i + 1)
            continue
        if child.dep_ == "prep" and not list(child.children):
            # Permit 'referred to', not 'referred to in the report' or
            # 'conducted over ...'. No modifier-internal material may follow.
            next_index = child.i + 1
            if (next_index == sentence.end or participle.doc[next_index].is_punct
                    or (copula is not None and next_index == copula.i)):
                end = max(end, child.i + 1)
                continue
        return None
    stranded = stranded_preposition(participle, sentence)
    if stranded is not None:
        # In 'books referred to are ...', to may incorrectly attach to are.
        end = max(end, stranded.i + 1)
    return end


def bare_participle_fragment(participle, noun, sentence):
    # Explicit phrase inputs ('the road not taken', 'the movies already made')
    # can be misparsed as a finite predicate. Require VBN, a preposed adverb or
    # negation, and no second verb; do not generalize to 'The managers gathered'.
    return (participle.tag_ == "VBN" and nearest_nominal(participle, sentence) == noun
            and any(t.dep_ in ("advmod", "neg") and noun.i < t.i < participle.i
                    for t in participle.children)
            and not any(t.i != participle.i and t.pos_ in ("VERB", "AUX") for t in sentence))


def misparsed_pp_conj(participle, noun, sentence):
    """Bounded repair for 'are given on the pages indicated', not coordination."""
    if (participle.dep_ != "conj" or participle.tag_ not in {"VBD", "VBN"}
            or noun.dep_ != "pobj" or noun.head.pos_ != "ADP"
            or nearest_nominal(participle, sentence) != noun
            or own_auxiliaries(participle) or has_clause_subject(participle)):
        return False
    governor = participle.head
    if (governor.pos_ not in {"VERB", "AUX"} or not sentence.start <= governor.i < noun.i
            or not has_clause_subject(governor)
            or not (governor.tag_ in {"VBD", "VBP", "VBZ", "MD"}
                    or any(t.tag_ in {"VBD", "VBP", "VBZ", "MD"} for t in own_auxiliaries(governor)))):
        return False
    # The intervening PP must belong to this earlier predicate. Do not borrow
    # evidence from a different clause elsewhere in the sentence.
    node, seen = noun.head, set()
    while node != governor:
        if node.i in seen or node.pos_ not in NOMINAL_POS | {"ADP", "DET", "ADJ"}:
            return False
        seen.add(node.i)
        node = node.head
    if any(t.dep_ == "cc" or t.lower_ in {"and", "or", "but", "nor", "yet"}
           for t in sentence.doc[governor.i + 1:participle.i]):
        return False
    return True


def find_postnominal_participles(sentence, describe_token):
    hits = []
    for participle in sentence:
        if not is_participle_candidate(participle) or has_infinitival_to(participle):
            continue
        noun = participle.head if (participle.dep_ in MODIFIER_DEPS
                                   and participle.head.pos_ in NOMINAL_POS
                                   and participle.head.i < participle.i) else nearest_nominal(participle, sentence)
        if noun is None or noun.i >= participle.i or has_relative_or_subject(participle, noun):
            continue
        # Reject a finite clause misparsed as a nominal + acl, e.g. the
        # supplied 'that a drive ... meant caring' under the small model.
        if noun.dep_ in ("ccomp", "xcomp") and any(t.dep_ == "mark" for t in noun.children):
            continue
        # Causative object complements are not independent noun modifiers.
        if noun.dep_ in ("dobj", "obj") and noun.head.lemma_ in ("have", "get", "make"):
            continue
        auxiliaries = own_auxiliaries(participle)
        if any(t.tag_ in ("VBD", "VBP", "VBZ", "MD") for t in auxiliaries):
            continue
        if any(t.dep_ == "nsubjpass" and t.i == noun.i for t in participle.children):
            continue
        direct = participle.dep_ in MODIFIER_DEPS and participle.head.i == noun.i
        nominal_is_subject = any(t.dep_ in SUBJECT_DEPS and t.i == noun.i for t in participle.children)
        stranded = stranded_preposition(participle, sentence)
        # Preserve the explicit subject/predicate parse. Only the separately
        # bounded phrase-fragment / stranded-ending exceptions remain; finding
        # another finite verb later in the sentence is not a reason to flip it.
        if nominal_is_subject and stranded is None and not bare_participle_fragment(participle, noun, sentence):
            continue
        method, reason = None, None
        if direct and not nominal_is_subject and participle.tag_ == "VBN":
            # A nominal-root sentence like 'The books sold quickly.' can be a
            # misparsed finite clause. Prefer precision to guessing here.
            if noun.dep_ == "ROOT" and not has_other_finite_clause(sentence, participle):
                if not bare_participle_fragment(participle, noun, sentence):
                    continue
                method = "supplementary"
                reason = "Noun-phrase fragment with preposed adverb/negation and a terminal VBN; inspect ambiguous fragments."
            else:
                method = "dependency"
                reason = f"Postposed VBN attached to nominal head by {participle.dep_}; no own subject or finite auxiliary."
        elif direct and not nominal_is_subject and participle.pos_ == "ADJ":
            method = "supplementary"
            reason = "Known participial adjective placed after its nominal head."
        elif (direct and not nominal_is_subject and participle.tag_ == "VBD"
              and has_other_finite_clause(sentence, participle)):
            method = "supplementary"
            reason = ("Nominal modifier dependency and a separate finite clause support a participle reading; "
                      "the model tagged the regular/irregular participle as VBD.")
        elif (not nominal_is_subject and noun.dep_ == "pobj" and noun.head.pos_ == "ADP"
              and participle.dep_ in PP_FALLBACK_DEPS
              and nearest_nominal(participle, sentence) == noun and has_other_finite_clause(sentence, participle)):
            method = "supplementary"
            reason = ("Adjacent nominal is a preposition's object; a separate explicit finite clause exists; "
                      "the participle has no own subject or finite auxiliary. Parser tag/relation may be wrong.")
        elif not nominal_is_subject and misparsed_pp_conj(participle, noun, sentence):
            method = "supplementary"
            reason = ("Terminal participle immediately follows a preposition's nominal object; "
                      "its apparent conjunct governor is an earlier explicit finite predicate owning that PP. "
                      "No own subject/auxiliary or coordinating marker supports a real conjunct predicate.")
        elif stranded is not None and nearest_nominal(participle, sentence) == noun:
            method = "supplementary"
            reason = ("Stranded preposition after participle, in a noun-phrase fragment or before a separate copula. "
                      "This can be ambiguous; inspect the original context.")
        elif bare_participle_fragment(participle, noun, sentence):
            method = "supplementary"
            reason = "Noun-phrase fragment with preposed adverb/negation and a terminal VBN; inspect ambiguous fragments."
        if method is None:
            continue
        terminal_end = terminal_modifier_end(participle, sentence)
        if terminal_end is None:
            continue
        noun_start = nominal_start(noun, sentence)
        modifier_start, _ = modifier_bounds(participle, noun, sentence)
        modifier_end = terminal_end
        reason += " Strict terminal rule: no following modifier-internal component, except a stranded verb ending."
        start = sentence.doc[noun_start].idx
        end_token = sentence.doc[modifier_end - 1]
        end = end_token.idx + len(end_token)
        modifier_first = sentence.doc[modifier_start].idx
        nominal_end = noun.idx + len(noun)
        evidence = sorted({noun.i, participle.i, *(t.i for t in auxiliaries)})
        hits.append(dict(kind="nominal_postmodifier", labels=[RULE_KEY], start=start, end=end,
                         text=sentence.doc.text[start:end],
                         normalized=f"{noun.lemma_} -> {participle.lemma_}",
                         nominal=sentence.doc.text[start:nominal_end], nominal_start=start, nominal_end=nominal_end,
                         noun=noun.text, modifier=sentence.doc.text[modifier_first:end],
                         modifier_start=modifier_first, modifier_end=end,
                         recognition=method, reason=reason,
                         evidence=[describe_token(sentence.doc[i]) for i in evidence]))
    return hits
