"""Retain plain result snapshots across PDF close/reopen and coordinate one prompt."""
from copy import deepcopy
from dataclasses import dataclass

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QWidget

from app.services.all_annotations_worker import file_version


TITLES = {"freetext": "FreeText", "all": "All Annotations", "text": "Text", "syntax": "Syntax"}
WARNING = "文件已经修改，当前显示的是修改前的结果。"


def history(window):
    host = getattr(window, "host_window", window)
    manager = host.__dict__.get("retained_search_results")
    if manager is None:
        manager = RetainedSearchResults(host)
        host.retained_search_results = manager
    return manager


@dataclass
class ResultSnapshot:
    document: object
    view: object
    records: list
    query: dict
    version: object
    dirty: bool = False
    prompted: bool = False
    body_changed: bool = False
    saved_change: bool = False


class RetainedSearchResults:
    def __init__(self, window):
        self.window = window
        self.entries = {}
        self.scheduled = set()

    def get(self, key, document):
        return self.entries.get((id(document), key))

    def has(self, key, document):
        entry = self.get(key, document)
        return bool(entry is not None and entry.records)

    def commit(self, key, document, view, records, query):
        try:
            version = file_version(document.path)
        except OSError:
            version = None
        self.entries[id(document), key] = ResultSnapshot(document, view, list(records), deepcopy(query), version)
        if key == "freetext":
            self.freetext_owner = document
        self.show(key, document)

    def forget(self, key, document):
        entry = self.entries.pop((id(document), key), None)
        if entry is not None:
            self.hide(entry.view)

    def drop_document(self, document):
        for identity, key in list(self.entries):
            if identity == id(document):
                self.forget(key, document)
        if getattr(self, "freetext_owner", None) is document:
            self.freetext_owner = None

    def show(self, key, document):
        entry = self.get(key, document)
        if entry is None:
            return
        if entry.saved_change and self.window.reading_workspace.active.document is document:
            self.request_offer(document)
        view = entry.view
        if not isinstance(view, QWidget):
            return
        label = getattr(view, "modified_results_label", None)
        if label is None:
            label = view.modified_results_label = QLabel(WARNING, view)
            label.setWordWrap(True)
            label.setStyleSheet("color: #B00020; font-weight: bold;")
            view.layout().insertWidget(0, label)
        label.setVisible(entry.dirty)

    def hide(self, view):
        label = getattr(view, "modified_results_label", None)
        if label is not None:
            label.hide()

    def note_mutation(self, document, *, body=False):
        for (identity, key), entry in self.entries.items():
            if identity == id(document) and entry.records:
                entry.dirty = True
                entry.body_changed |= body
                if self.window.reading_workspace.active.document is document:
                    self.show(key, document)

    def after_save(self, document):
        try:
            version = file_version(document.path)
        except OSError:
            return
        changed = False
        for (identity, key), entry in self.entries.items():
            if identity == id(document) and entry.records and version != entry.version:
                changed = True
                entry.dirty = True
                entry.saved_change = True
                if self.window.reading_workspace.active.document is document:
                    self.show(key, document)
        if changed:
            self.request_offer(document)

    def request_offer(self, document):
        if (any(identity == id(document) and entry.dirty and entry.saved_change and not entry.prompted
                for (identity, _), entry in self.entries.items()) and id(document) not in self.scheduled):
            self.scheduled.add(id(document))
            QTimer.singleShot(0, lambda: self.offer_refresh(document))

    def offer_refresh(self, document):
        self.scheduled.discard(id(document))
        if (document.doc is None or document.doc.is_closed
                or self.window.reading_workspace.active.document is not document):
            return
        affected = [(key, entry) for (identity, key), entry in self.entries.items()
                    if identity == id(document) and entry.records and entry.dirty and not entry.prompted]
        if not affected:
            return
        if QApplication.activeModalWidget() is not None or self.operation_busy():
            self.scheduled.add(id(document))
            QTimer.singleShot(100, lambda: self.offer_refresh(document))
            return
        for _, entry in affected:
            entry.prompted = True
        answer = QMessageBox.question(
            self.window, "重新查询", "文件已经修改，是否重新查询？\n\n"
            + "、".join(TITLES[key] for key, _ in affected),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for key, entry in affected:
            if self.window.reading_workspace.active.document is not document:
                break
            if key == "freetext":
                self.run_refresh(lambda: self.window.reading_workspace.active.find_batch_freetext(**deepcopy(entry.query)))
            else:
                name = {"all": "all_annotations_controller", "text": "text_search_controller",
                        "syntax": "syntax_analysis_controller"}[key]
                controller = getattr(self.window, name)
                self.repeat_when_ready(key, entry, controller)

    def repeat_when_ready(self, key, entry, controller):
        if (self.get(key, entry.document) is not entry
                or self.window.reading_workspace.active.document is not entry.document
                or entry.document.doc is None or entry.document.doc.is_closed):
            return
        if (getattr(controller, "worker", None) is not None or getattr(controller, "job_id", None) is not None
                or self.operation_busy()):
            QTimer.singleShot(100, lambda: self.repeat_when_ready(key, entry, controller))
            return
        if key == "all":
            self.run_refresh(controller.load)
        else:
            self.run_refresh(lambda: controller.find(deepcopy(entry.query)))

    def run_refresh(self, callback):
        try:
            callback()
        except Exception as exc:
            self.window.statusBar().showMessage(f"重新查询失败，已保留原结果：{exc}", 10000)
            self.window.log_debug(f"Refresh retained search results failed: {exc}")

    def operation_busy(self):
        for name, fields in (("pdf_file_controller", ("busy",)), ("bulk_annotation_controller", ("busy",)),
                             ("index_management_controller", ("applying", "preparing"))):
            controller = getattr(self.window, name, None)
            if controller is not None and any(getattr(controller, field, False) for field in fields):
                return True
        return getattr(self.window, "reindex_thread", None) is not None

    def valid_text_location(self, key, document):
        entry = self.get(key, document)
        if entry is not None and entry.dirty and entry.body_changed:
            self.window.statusBar().showMessage("正文已修改，无法可靠定位旧文本结果，请重新查询。", 6000)
            return False
        return True

    def valid_freetext(self, document, records, *, editing=False):
        if getattr(self, "freetext_owner", document) is not document:
            self.window.statusBar().showMessage("这些 FreeText 结果属于其它文档，请重新查询当前文档。", 6000)
            return False
        entry = self.get("freetext", document)
        if entry is None or not entry.dirty:
            return True
        if editing:
            self.window.statusBar().showMessage("FreeText 查询结果已过时，请重新 Find 后再批量修改或删除。", 6000)
            return False
        try:
            for record in records:
                page = document.doc[record.page_index]
                annot = page.load_annot(record.xref)
                if annot is None or annot.type[0] != 2 or (annot.info or {}).get("content", "") != record.text:
                    raise ValueError("changed annotation")
        except Exception:
            self.window.statusBar().showMessage("目标 FreeText 已修改或删除，请重新查询。", 6000)
            return False
        return True
