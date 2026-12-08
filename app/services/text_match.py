from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


class InvalidRegexError(ValueError):
    def __init__(self, pattern: str, error: re.error) -> None:
        self.pattern = pattern
        self.error = error
        super().__init__(f"Invalid regex {pattern!r}: {error}")


@dataclass(frozen=True)
class TermCondition:
    text: str
    whole_word: bool = False
    regex: bool = False
    case_sensitive: bool = True

    def normalized_text(self) -> str:
        return self.text.strip()

    def is_valid(self) -> bool:
        return bool(self.normalized_text())


def normalize_term_conditions(terms) -> list[TermCondition]:
    conditions: list[TermCondition] = []
    for item in terms or []:
        if isinstance(item, TermCondition):
            condition = item
        elif isinstance(item, dict):
            condition = TermCondition(
                text=str(item.get("text", "")),
                whole_word=bool(item.get("whole_word", False)),
                regex=bool(item.get("regex", False)),
                case_sensitive=bool(item.get("case_sensitive", True)),
            )
        else:
            condition = TermCondition(text=str(item or ""))
        if condition.is_valid():
            conditions.append(condition)
    return conditions


def term_matches(text: str, condition: TermCondition) -> bool:
    term = condition.normalized_text()
    if not term:
        return True
    if condition.regex:
        try:
            return re.search(term, text, 0 if condition.case_sensitive else re.IGNORECASE) is not None
        except re.error as exc:
            raise InvalidRegexError(term, exc) from exc
    if not condition.whole_word and condition.case_sensitive:
        return term in text
    return next(literal_match_spans(text, term, whole_word=condition.whole_word, case_sensitive=condition.case_sensitive), None) is not None


def term_match_count(text: str, condition: TermCondition) -> int:
    term = condition.normalized_text()
    if not term:
        return 0
    if condition.regex:
        try:
            return len(list(re.finditer(term, text, 0 if condition.case_sensitive else re.IGNORECASE)))
        except re.error as exc:
            raise InvalidRegexError(term, exc) from exc
    if not condition.whole_word and condition.case_sensitive:
        return text.count(term)
    return sum(1 for _ in literal_match_spans(text, term, whole_word=condition.whole_word, case_sensitive=condition.case_sensitive))


def term_first_match(text: str, condition: TermCondition) -> tuple[int, int]:
    term = condition.normalized_text()
    if not term:
        return -1, -1
    if condition.regex:
        try:
            match = re.search(term, text, 0 if condition.case_sensitive else re.IGNORECASE)
        except re.error as exc:
            raise InvalidRegexError(term, exc) from exc
        return (match.start(), match.end()) if match is not None else (-1, -1)
    if not condition.whole_word and condition.case_sensitive:
        start = text.find(term)
        return (start, start + len(term)) if start >= 0 else (-1, -1)

    return next(literal_match_spans(text, term, whole_word=condition.whole_word, case_sensitive=condition.case_sensitive), (-1, -1))


def whole_word_match_count(text: str, term: str) -> int:
    return sum(1 for _ in literal_match_spans(text, term, whole_word=True))


def literal_match_spans(text: str, term: str, *, whole_word: bool = False, case_sensitive: bool = True):
    """Yield non-overlapping valid matches, consistent with literal replace.

    Rejected boundaries advance only one character: an overlapping candidate
    can still be the first valid match (e.g. 'a-a' in 'Xa-a-a,').
    """
    if not term:
        return
    cursor = 0
    pattern = None if case_sensitive else re.compile(re.escape(term), re.IGNORECASE)
    while True:
        match = pattern.search(text, cursor) if pattern is not None else None
        start = (match.start() if match else -1) if pattern is not None else text.find(term, cursor)
        if start < 0:
            return
        end = start + len(term)
        if not whole_word or has_word_boundaries(text, start, end):
            yield start, end
            cursor = end
        else:
            cursor = start + 1


def is_word_character(character: str) -> bool:
    # Combining marks belong to the preceding letter; punctuation, including
    # apostrophes and hyphens, is a separator. Keep identifier underscores.
    return character == "_" or unicodedata.category(character)[0] in {"L", "N", "M"}


def has_word_boundaries(text: str, start: int, end: int) -> bool:
    """Check the outer boundaries of a literal word or multi-word phrase."""
    if not 0 <= start < end <= len(text):
        return False
    left_ok = start == 0 or not is_word_character(text[start - 1])
    right_ok = end == len(text) or not is_word_character(text[end])
    return left_ok and right_ok
