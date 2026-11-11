from __future__ import annotations

import multiprocessing
from pathlib import Path
from queue import Empty, Full
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QThread, Signal


def file_version(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def read_annotations_process(path, version, task_id, messages, cancelled):
    # Imported in the child: it owns its own PDF and never receives a live Qt
    # object or a parent-process Document / Page / Annot.
    import pymupdf as fitz
    from app.repositories.annotation_repository import AnnotationRepository
    from app.services.all_annotations_data import annotation_record

    def send(kind, data):
        while not cancelled.is_set():
            try:
                messages.put((task_id, kind, data), timeout=0.1)
                return True
            except Full:
                pass
        return False

    try:
        if file_version(path) != version:
            raise RuntimeError("The PDF changed before loading. Please load again.")
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise RuntimeError("This PDF requires a password and cannot be read independently.")
            repository = AnnotationRepository(doc)
            batch, count, last_progress = [], 0, 0.0
            for page_index in range(len(doc)):
                for annot in repository.iter_page_annotations(page_index):
                    if cancelled.is_set():
                        return
                    try:
                        batch.append(annotation_record(repository.annotation_to_model(page_index, annot)))
                    except Exception as exc:
                        repository.add_warning(page_index, "all_annotations", exc, annot)
                    if len(batch) >= 256:
                        count += len(batch)
                        if not send("batch", batch):
                            return
                        batch = []
                if cancelled.is_set():
                    return
                now = monotonic()
                if now - last_progress >= 0.1 or page_index + 1 == len(doc):
                    send("progress", (page_index + 1, len(doc), count + len(batch)))
                    last_progress = now
            if batch:
                send("batch", batch)
            if file_version(path) != version:
                raise RuntimeError("The PDF changed while loading. Discarded results; please load again.")
            send("done", [warning.format() for warning in repository.warnings[:100]])
    except Exception as exc:
        send("error", str(exc))


class AllAnnotationsWorker(QThread):
    process_target = staticmethod(read_annotations_process)
    batch = Signal(object)
    progress = Signal(int, int, int)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, path, parent=None, *, version=None):
        super().__init__(parent)
        self.path = str(path)
        self.task_id = uuid4().hex
        self.version = version
        self.extra_args = ()

    def run(self):
        messages = cancelled = process = None
        stopped_at = None
        try:
            context = multiprocessing.get_context("spawn")
            messages = context.Queue(maxsize=8)
            cancelled = context.Event()
            version = self.version if self.version is not None else file_version(self.path)
            process = context.Process(target=self.process_target,
                                      args=(self.path, version, self.task_id, messages, cancelled, *self.extra_args), daemon=True)
            process.start()
            while True:
                if self.isInterruptionRequested():
                    cancelled.set()
                    stopped_at = stopped_at or monotonic()
                    if not process.is_alive() or monotonic() - stopped_at > 1:
                        break
                try:
                    task_id, kind, data = messages.get(timeout=0.1)
                except Empty:
                    if not process.is_alive():
                        if not self.isInterruptionRequested():
                            self.failed.emit(f"PDF reader exited without completing (exit {process.exitcode}).")
                        break
                    continue
                if self.isInterruptionRequested():
                    continue
                if task_id != self.task_id:
                    continue
                if kind == "batch":
                    self.batch.emit(data)
                elif kind == "progress":
                    self.progress.emit(*data)
                elif kind == "done":
                    self.completed.emit(data)
                    break
                elif kind == "error":
                    self.failed.emit(data)
                    break
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))
        finally:
            if cancelled is not None:
                cancelled.set()
            if process is not None and process.pid is not None:
                process.join(timeout=0.3)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=1)
                process.close()
            if messages is not None:
                messages.close()
                messages.cancel_join_thread()
