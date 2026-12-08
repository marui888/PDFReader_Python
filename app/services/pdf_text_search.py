from __future__ import annotations

import re
from queue import Full
from time import monotonic

import pymupdf as fitz

from app.services.all_annotations_worker import AllAnnotationsWorker, file_version
from app.services.pdf_text_extract import page_body_rawdict
from app.services.text_match import literal_match_spans, normalize_term_conditions


def compile_conditions(conditions):
    result = []
    for condition in normalize_term_conditions(conditions):
        pattern = re.compile(condition.normalized_text() if condition.regex else re.escape(condition.normalized_text()),
                             0 if condition.case_sensitive else re.IGNORECASE)
        result.append((condition, pattern))
    if not result:
        raise ValueError("Enter at least one Including term.")
    return result


def is_cjk(character):
    return bool(character) and (0x3400 <= ord(character) <= 0x9FFF
                               or 0x3000 <= ord(character) <= 0x303F
                               or 0xFF00 <= ord(character) <= 0xFFEF
                               or 0xF900 <= ord(character) <= 0xFAFF
                               or 0x20000 <= ord(character) <= 0x323AF)


def block_text(block):
    characters, locations, display_lines = [], [], []
    for line_index, line in enumerate(block.get("lines", [])):
        line_chars = [(char.get("c", ""), char.get("bbox"))
                      for span in line.get("spans", []) for char in span.get("chars", []) if char.get("c")]
        if not line_chars:
            continue
        display_lines.append("".join(text for text, _bbox in line_chars))
        first = line_chars[0][0][0]
        if characters and not characters[-1].isspace() and not first.isspace():
            # No artificial space inside a wrapped Chinese word or after a
            # retained hyphen. MuPDF also dehyphenates soft line breaks below.
            if not (is_cjk(characters[-1]) and is_cjk(first)) and characters[-1] not in "-\u00ad":
                characters.append(" ")
                locations.append(None)
        for text, bbox in line_chars:
            for character in text:
                if character.isspace():
                    if not characters or characters[-1] == " ":
                        continue
                    character = " "
                characters.append(character)
                locations.append((line_index, tuple(bbox)))
    return "".join(characters), locations, "\n".join(display_lines)


def hit_rectangles(locations, spans, fallback):
    rows = {}
    for start, end in spans:
        segments = {}
        for location in locations[start:end]:
            if location is None:
                continue
            line, bbox = location
            rect = fitz.Rect(bbox)
            if rect.is_empty or rect.is_infinite:
                continue
            if line in segments:
                segments[line] |= rect
            else:
                segments[line] = rect
        for line, rect in segments.items():
            rows.setdefault(line, []).append(rect)
    result = []
    for line in sorted(rows):
        merged = []
        for rect in sorted(rows[line], key=lambda r: r.x0):
            if merged and rect.x0 <= merged[-1].x1 + 0.5:
                merged[-1] |= rect
            else:
                merged.append(fitz.Rect(rect))
        result.extend(list(rect) for rect in merged)
    return result or [list(fallback)]


def search_block(block, page_index, block_index, compiled, mode):
    text, locations, display_text = block_text(block)
    if not text.strip():
        return None
    all_spans, matched_terms = set(), []
    for condition, pattern in compiled:
        spans = ([(match.start(), match.end()) for match in pattern.finditer(text)] if condition.regex
                 else list(literal_match_spans(text, condition.normalized_text(), whole_word=condition.whole_word,
                                               case_sensitive=condition.case_sensitive)))
        if not spans and mode == "and":
            return None
        if spans:
            matched_terms.append(condition.normalized_text())
            all_spans.update(spans)
    if not all_spans:
        return None
    first = min(all_spans)[0]
    snippet_start, snippet_end = max(0, first - 45), min(len(text), first + 130)
    bounds = list(block["bbox"])
    return dict(page_index=page_index, block_index=block_index, text=text, display_text=display_text,
                snippet=("…" if snippet_start else "") + text[snippet_start:snippet_end] + ("…" if snippet_end < len(text) else ""),
                match_count=len(all_spans), terms=matched_terms, rect=bounds,
                hit_rects=hit_rectangles(locations, sorted(all_spans), bounds), first_position=first)


def search_text_process(path, version, task_id, messages, cancelled, conditions, mode, pages):
    def send(kind, data):
        while not cancelled.is_set():
            try:
                messages.put((task_id, kind, data), timeout=0.1)
                return True
            except Full:
                pass
        return False

    try:
        compiled = compile_conditions(conditions)
        if file_version(path) != version:
            raise RuntimeError("The PDF changed before searching. Reopen it and search again.")
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise RuntimeError("The PDF requires a password and cannot be searched independently.")
            page_numbers = list(range(len(doc))) if pages is None else list(pages)
            batch, matches, text_pages, last_progress = [], 0, 0, 0.0
            flags = (fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES) | fitz.TEXT_DEHYPHENATE
            for scanned, page_index in enumerate(page_numbers, 1):
                if cancelled.is_set():
                    return
                raw = page_body_rawdict(doc[page_index], flags=flags)
                blocks = [block for block in raw.get("blocks", []) if block.get("type") == 0]
                text_pages += bool(blocks)
                for block_index, block in enumerate(blocks):
                    if cancelled.is_set():
                        return
                    record = search_block(block, page_index, block_index, compiled, mode)
                    if record is not None:
                        batch.append(record)
                        matches += 1
                    if len(batch) >= 64:
                        if not send("batch", batch):
                            return
                        batch = []
                now = monotonic()
                if now - last_progress >= 0.1 or scanned == len(page_numbers):
                    send("progress", (scanned, len(page_numbers), matches))
                    last_progress = now
            if batch:
                send("batch", batch)
            if file_version(path) != version:
                raise RuntimeError("The PDF changed during searching. Discarded results; search again.")
            send("done", dict(blocks=matches, pages=len(page_numbers), text_pages=text_pages))
    except Exception as exc:
        send("error", str(exc))


class TextSearchWorker(AllAnnotationsWorker):
    process_target = staticmethod(search_text_process)

    def __init__(self, path, conditions, mode, pages, parent=None, *, version=None):
        super().__init__(path, parent, version=version)
        self.extra_args = (conditions, mode, pages)
