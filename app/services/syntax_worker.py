"""A lazy, reusable NLP child process coordinated by a Qt thread.

The child owns the model and any PDFs. Cancellation may kill the child if a
native call does not finish promptly; the next request then reloads the model.
"""
from __future__ import annotations

import multiprocessing
from queue import Empty, Full, Queue
from threading import Event
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QThread, Signal

from app.services.all_annotations_worker import file_version


def syntax_process(requests, responses, cancelled):
    from app.services.syntax_analysis import analyze_text, load_model, model_info, EXAMPLES
    nlp = None

    def send(job, kind, value):
        while not cancelled.is_set():
            try:
                responses.put((job, kind, value), timeout=0.1)
                return True
            except Full:
                pass
        return False

    while True:
        request = requests.get()
        if request is None:
            return
        job = request["id"]
        try:
            if nlp is None:
                send(job, "status", "Loading English model...")
                nlp = load_model()
            if cancelled.is_set():
                continue
            info = model_info(nlp)
            if request["kind"] == "pdf":
                result = analyze_pdf(nlp, request, lambda kind, data: send(job, kind, data), cancelled)
            elif request["kind"] == "examples":
                cases = []
                for index, (name, text, expected) in enumerate(EXAMPLES):
                    if cancelled.is_set():
                        break
                    sentences = analyze_text(nlp, text, include_tokens=True)
                    actual = sorted({key for sentence in sentences for key in sentence["labels"]})
                    cases.append(dict(name=name, text=text, expected=sorted(expected), actual=actual,
                                      passed=actual == sorted(expected), sentences=sentences))
                    send(job, "progress", (index + 1, len(EXAMPLES), len(cases)))
                result = dict(cases=cases, sentences=[s for c in cases for s in c["sentences"]])
            else:
                result = dict(sentences=analyze_text(nlp, request["text"], include_tokens=True))
            if result is not None:
                send(job, "done", dict(result, **info))
        except Exception as exc:
            send(job, "error", str(exc))


def page_text(raw):
    """Page-order text with a character-to-page-coordinate map.

    Inserted separators have no coordinates. Line identifiers include block
    identity so rectangles on different lines/columns cannot merge together.
    """
    from app.services.pdf_text_search import block_text
    parts, locations = [], []
    blocks = sorted((b for b in raw.get("blocks", []) if b.get("type") == 0),
                    key=lambda b: (b["bbox"][1], b["bbox"][0]))
    for index, block in enumerate(blocks):
        text, mapped, _display = block_text(block)
        if not text.strip():
            continue
        if parts:
            parts.append("\n")
            locations.append(None)
        parts.append(text)
        locations.extend(((index, value[0]), value[1]) if value is not None else None for value in mapped)
    return "".join(parts), locations


def analyze_pdf(nlp, request, send, cancelled):
    import pymupdf as fitz
    from app.services.pdf_text_extract import page_body_rawdict
    from app.services.pdf_text_search import hit_rectangles
    from app.services.syntax_analysis import analyze_text
    path, version = request["path"], tuple(request["version"])
    if file_version(path) != version:
        raise RuntimeError("PDF changed on disk. Reopen it before analyzing.")
    total_sentences = total_matches = constructions = text_pages = 0
    with fitz.open(path) as pdf:
        if pdf.needs_pass:
            raise RuntimeError("Password-protected PDFs cannot be analyzed independently.")
        pages = request["pages"] if request["pages"] is not None else list(range(len(pdf)))
        flags = (fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES) | fitz.TEXT_DEHYPHENATE
        for number, page_index in enumerate(pages, 1):
            if cancelled.is_set():
                return None
            page = pdf[page_index]
            text, locations = page_text(page_body_rawdict(page, flags=flags))
            text_pages += bool(text.strip())
            records = []
            for sentence in analyze_text(nlp, text):
                if cancelled.is_set():
                    return None
                total_sentences += 1
                selected_hits = [h for h in sentence["hits"] if set(h["labels"]) & set(request["structures"])]
                if not selected_hits:
                    continue
                spans = [(h["start"], h["end"]) for h in selected_hits]
                sentence.update(page_index=page_index, hit_rects=hit_rectangles(locations, spans, page.rect),
                                selected_labels=list(dict.fromkeys(k for h in selected_hits for k in h["labels"]
                                                                  if k in request["structures"])))
                records.append(sentence)
                total_matches += 1
                constructions += len(selected_hits)
                if len(records) >= 32:
                    if not send("batch", records):
                        return None
                    records = []
            if records:
                if not send("batch", records):
                    return None
            send("progress", (number, len(pages), total_matches))
    if file_version(path) != version:
        raise RuntimeError("PDF changed during analysis. Results discarded; analyze again.")
    return dict(pages=len(pages), sentences=total_sentences, matches=total_matches,
                constructions=constructions, text_pages=text_pages)


class SyntaxService(QThread):
    message_received = Signal(str, str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pending = Queue()
        self.cancel_flag = Event()
        self.idle = Event()
        self.idle.set()

    def submit(self, request):
        if not self.idle.is_set():
            raise RuntimeError("An analysis is already running.")
        request = dict(request, id=uuid4().hex)
        self.cancel_flag.clear()
        self.idle.clear()
        self.pending.put(request)
        if not self.isRunning():
            self.start()
        return request["id"]

    def cancel(self):
        if not self.idle.is_set():
            self.cancel_flag.set()

    def cancel_and_wait(self):
        self.cancel()
        return self.idle.wait(3)

    def shutdown(self):
        self.requestInterruption()
        self.cancel()
        self.wait(4000)

    def run(self):
        process = requests = responses = cancelled = None

        def dispose():
            nonlocal process, requests, responses, cancelled
            if process is not None and process.pid is not None:
                process.join(0.1)
                if process.is_alive():
                    process.terminate()
                    process.join(1)
                process.close()
            for channel in (requests, responses):
                if channel is not None:
                    channel.close()
                    channel.cancel_join_thread()
            process = requests = responses = cancelled = None

        try:
            while not self.isInterruptionRequested():
                try:
                    request = self.pending.get(timeout=0.1)
                except Empty:
                    continue
                job = request["id"]
                try:
                    if process is None or not process.is_alive():
                        dispose()
                        context = multiprocessing.get_context("spawn")
                        requests, responses = context.Queue(2), context.Queue(8)
                        cancelled = context.Event()
                        process = context.Process(target=syntax_process, args=(requests, responses, cancelled), daemon=True)
                        process.start()
                    cancelled.clear()
                    requests.put(request)
                    stopped_at = None
                    while True:
                        if self.cancel_flag.is_set() or self.isInterruptionRequested():
                            cancelled.set()
                            stopped_at = stopped_at or monotonic()
                            if monotonic() - stopped_at > 0.5:
                                dispose()
                                break
                        try:
                            received, kind, data = responses.get(timeout=0.1)
                        except Empty:
                            if not process.is_alive():
                                raise RuntimeError(f"Analysis process exited (code {process.exitcode}).")
                            continue
                        if received != job:
                            continue
                        if not self.cancel_flag.is_set():
                            self.message_received.emit(job, kind, data)
                        if kind in ("done", "error"):
                            # A cancelled child may not have enqueued a terminal
                            # message. Recycle it to prevent stale work on reuse.
                            if self.cancel_flag.is_set():
                                dispose()
                            break
                except Exception as exc:
                    if not self.cancel_flag.is_set():
                        self.message_received.emit(job, "error", str(exc))
                    dispose()
                finally:
                    self.idle.set()
                    self.message_received.emit(job, "finished", None)
        finally:
            dispose()
            self.idle.set()
