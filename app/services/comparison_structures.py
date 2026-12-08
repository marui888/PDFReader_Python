"""Sentence-local equality comparisons and negative so/as constructions."""
AS_KEY = "as_comparison"
SO_KEY = "negative_so_comparison"
STRUCTURES = {AS_KEY: "as … as", SO_KEY: "not so … as / related forms"}
NEGATIVES = {"not", "n't", "never", "without"}
QUANTITIES = {"much", "many", "little", "few"}


def degree_head(token):
    if (token.lower_ in {"as", "so"} and token.dep_ == "advmod"
            and (token.head.pos_ in {"ADJ", "ADV"} or token.head.lower_ in QUANTITIES)):
        return token.head
    return None


def negative_before(sentence, opening):
    # Do not borrow negation from another clause or from a later comparison.
    for token in reversed(list(sentence.doc[sentence.start:opening.i])):
        if token.lower_ in NEGATIVES:
            middle = sentence.doc[token.i + 1:opening.i]
            if all(t.pos_ in {"ADV", "PART", "AUX"} for t in middle):
                return token
            anchor = opening.head
            governors = {anchor, anchor.head}
            if token.head in governors and not any(t.dep_ in {"nsubj", "nsubjpass", "csubj"}
                                                   or t.text in {";", ":"} for t in middle):
                return token
            return None
        if token.text in {";", ":"} or token.lower_ in {"as", "so", "but"}:
            break
    return None


def related_closer(degree, closing):
    # A comparison can attach to an adjective, noun, or governing verb.
    # Keep the small model's attachment alternatives, including inverted clauses.
    anchors = {degree}
    if degree.dep_ in {"amod", "advmod", "acomp", "attr"}:
        anchors.add(degree.head)
    if degree.head.pos_ == "NUM":
        anchors.add(degree.head.head)
    if closing.dep_ == "mark" and degree.head.dep_ in {"attr", "dobj", "obj"}:
        anchors.add(degree.head.head)
    if (closing.dep_ == "prep" and closing.head.pos_ in {"VERB", "AUX"}
            and closing.head.dep_ in {"ROOT", "advcl", "ccomp", "relcl"}
            and degree.lower_ not in QUANTITIES
            and closing.head not in anchors):
        return False
    return any(t in anchors for t in [closing.head, *closing.head.ancestors])


def find_comparisons(sentence, token_record):
    tokens = list(sentence)
    openings = [t for t in tokens if degree_head(t) is not None]
    hits = []
    for index, opening in enumerate(openings):
        degree = degree_head(opening)
        negative = negative_before(sentence, opening)
        if opening.lower_ == "so" and negative is None:
            continue
        limit = openings[index + 1].i if index + 1 < len(openings) else sentence.end
        for closing in sentence.doc[degree.i + 1:limit]:
            is_but = (opening.lower_ == "so" and degree.lower_ == "much"
                      and closing.lower_ == "but")
            if closing.lower_ != "as" and not is_but:
                continue
            if (closing.i + 1 >= sentence.end or sentence.doc[closing.i + 1].is_punct
                    or not related_closer(degree, closing)):
                continue
            # A second degree marker belongs to its own pair, never this pair.
            if degree_head(closing) is not None:
                continue
            right_head = closing if closing.dep_ == "prep" else closing.head
            right_tokens = [t for t in right_head.subtree if closing.i <= t.i < limit]
            end_index = max([closing.i + 1, *(t.i + 1 for t in right_tokens)])
            while end_index > closing.i + 1 and (sentence.doc[end_index - 1].is_punct
                                                 or sentence.doc[end_index - 1].pos_ == "CCONJ"):
                end_index -= 1
            if end_index <= closing.i + 1:
                continue
            left = negative if negative is not None else opening
            if opening.lower_ == "as":
                key, variant = AS_KEY, "not as … as" if negative else "as … as"
            else:
                key = SO_KEY
                if is_but:
                    variant = "not so much … but"
                elif degree.lower_ == "much" and closing.i == degree.i + 1:
                    variant = "negative + so much as (not even)"
                else:
                    variant = "negative + so … as"
            evidence = list(dict.fromkeys([*([negative] if negative else []), opening, degree, closing]))
            start, end = left.idx, sentence.doc[end_index - 1].idx + len(sentence.doc[end_index - 1])
            hits.append(dict(kind="comparison", labels=[key], start=start, end=end,
                             text=sentence.doc.text[start:end], normalized=variant, variant=variant,
                             markers=" / ".join(t.text for t in evidence),
                             reason="Sentence-local degree marker, paired connector and dependency attachment"
                                    + ("; preceding negative scope" if negative else ""),
                             evidence=[token_record(t) for t in evidence]))
            break
    return hits
