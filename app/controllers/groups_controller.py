from copy import deepcopy
from datetime import datetime
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QDockWidget, QFileDialog, QMessageBox
from PySide6.QtCore import Qt

from app.repositories.annotation_repository import AnnotationRepository
from app.services.annotation_groups import AnnotationGroups
from app.services.pdf_text_extract import highlight_selected_text
from app.services.groups_filter import compile_group_conditions, group_matches
from app.services.groups_export import render_export
from app.widgets.groups_export import GroupsExportDialog
from app.widgets.groups import GroupsWidget
from app.widgets.dock_scroll import set_scrollable_dock_content


class GroupsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.widget = None
        self.owner = None
        self.signature = None
        self.page_key = None
        self.doc_loaded = False
        self.snapshot = []
        self.displayed = []
        self.applied_query = self.default_query()
        self.filter_job = None
        self.doc_stale = False
        self.snapshot_path = ""
        self.snapshot_unsaved = False

    @staticmethod
    def default_query():
        return dict(conditions=[], mode="and", scope="current_document", page_index=None)

    def show(self):
        w = self.window
        if self.widget is None:
            dock = w.groups_dock = QDockWidget("Groups", w)
            dock.setObjectName("groups_dock")
            dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
            self.widget = GroupsWidget(w)
            set_scrollable_dock_content(dock, self.widget)
            for page in (self.widget.page, self.widget.doc):
                page.jump_requested.connect(self.jump)
                page.delete_requested.connect(self.delete)
            self.widget.page.create_requested.connect(self.create)
            self.widget.doc.load_requested.connect(self.load)
            self.widget.doc.search_requested.connect(self.find)
            self.widget.doc.cancel_requested.connect(self.cancel_filter)
            self.widget.doc.export_requested.connect(self.export)
            dock.visibilityChanged.connect(w.show_groups_action.setChecked)
            w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            if w.annotations_dock is not None and not w.annotations_dock.isFloating():
                w.tabifyDockWidget(w.annotations_dock, dock)
            w.apply_ui_contrast()
        w.show_dock(w.groups_dock)
        self.refresh_context()

    def blocked(self):
        w = self.window
        return (w.pdf_file_controller.busy or w.bulk_annotation_controller.busy
                or w.index_management_controller.applying or w.index_management_controller.preparing
                or w.reindex_thread is not None)

    def selection(self):
        return self.window.reading_workspace.active.annotation_controller.multi.models()

    def can_create(self):
        p = self.window.reading_workspace.active
        p.annotation_controller.multi.validate()
        models = self.selection()
        return (not self.blocked() and p.doc is not None and not p.doc.is_closed
                and not p.body_text_controller.enabled and len(models) == 2
                and sorted(m.app_type for m in models) == ["freetext", "highlight"]
                and models[0].page_index == models[1].page_index)

    def create(self):
        if not self.can_create():
            QMessageBox.information(self.window, "Groups", "先选中一个 FreeText，再 Ctrl 单击同页一个高亮。验证版仅支持这两个成员。")
            return
        p = self.window.reading_workspace.active
        try:
            models = self.selection()
            root = next(m for m in models if m.app_type == "freetext")
            highlight = next(m for m in models if m.app_type == "highlight")
            AnnotationGroups(p.doc).create(root.page_index, root.xref, highlight.xref)
            p.annotation_controller.multi.clear()
            p.mark_dirty()
            self.refresh_context()
            p.statusBar().showMessage("Group created. Use Save to persist.", 6000)
        except Exception as exc:
            self.window.show_error("Create Group", exc)

    def records(self, repo):
        result = []
        for group in repo.groups():
            page_index = repo.page_index(group)
            record = dict(group=group.id, member=None, uid=None, page=page_index, title="Group", members=[],
                          root_text="", root_available=False)
            for xref in group.members:
                is_root = xref == group.root
                text, extraction_error = "", ""
                try:
                    page, annot = repo.resolve(group, xref)
                    is_root = xref == group.root
                    text = (annot.info or {}).get("content", "")
                    kind = "FreeText" if annot.type[0] == 2 else "Highlight"
                    app_type = "freetext" if annot.type[0] == 2 else "highlight"
                    uid = annot.info.get("id", "")
                    extraction_error = ""
                    if app_type == "highlight":
                        try:
                            model = AnnotationRepository(repo.doc).annotation_to_model(page.number, annot)
                            text = highlight_selected_text(page, model)
                        except Exception as exc:
                            text, extraction_error = "", f"\nText extraction failed: {exc}"
                    fallback = "[No highlighted text]" if app_type == "highlight" else f"xref {xref}"
                    title = ("[root] " if is_root else "") + (" ".join(text.split())[:90] or fallback)
                    info = (f"Type: {kind}\nPage: {page_index + 1}\nContent: {text}\n"
                            f"Created: {annot.info.get('creationDate', '')}\nModified: {annot.info.get('modDate', '')}"
                            f"{extraction_error}")
                    if is_root:
                        record["title"] = " ".join(text.split())[:90] or "Group"
                        record["root_text"], record["root_available"] = text, True
                except Exception as exc:
                    title, uid, info, app_type = f"Missing member {xref}", "", str(exc), None
                record["members"].append(dict(group=group.id, member=xref, uid=uid, page=page_index,
                                             title=title, info=info, app_type=app_type, text=text,
                                             text_error=extraction_error.strip(), is_root=is_root))
            record["info"] = (f"GroupID: {group.id}\nRoot xref: {group.root}\nMembers: {len(group.members)}\n"
                              f"Page: {page_index + 1 if page_index is not None else 'Missing'}\n"
                              f"Created: {group.created}\nModified: {group.modified}")
            result.append(record)
        return result

    def refresh_context(self):
        if self.widget is None:
            return
        p = self.window.reading_workspace.active
        owner = p.document if p.doc is not None and not p.doc.is_closed else None
        if owner is not self.owner:
            self.cancel_filter()
            self.snapshot, self.displayed = [], []
            self.applied_query = self.default_query()
            self.doc_stale = False
            self.snapshot_path, self.snapshot_unsaved = "", False
            self.owner, self.signature, self.page_key, self.doc_loaded = owner, None, None, False
            self.widget.page.set_records([])
            self.widget.doc.set_records([])
            self.widget.doc.stale.hide()
            self.widget.doc.status.setText("Click Load Groups to read this document's groups.")
            self.widget.doc.set_filter_busy(False, False, False)
        if owner is None:
            self.widget.page.set_records([])
            self.widget.page.status.setText("No PDF open.")
            return
        try:
            records = self.records(AnnotationGroups(p.doc))
            signature = repr(records)
            if signature != self.signature:
                if self.doc_loaded:
                    self.doc_stale = True
                    self.widget.doc.stale.show()
                self.signature = signature
            key = (id(owner), signature, p.page_index)
            if key != self.page_key:
                self.widget.page.set_records([r for r in records if r["page"] == p.page_index])
                self.widget.page.status.setText(f"Page {p.page_index + 1}: select FreeText + Highlight; right-click Create Group.")
                self.page_key = key
        except Exception as exc:
            self.widget.page.set_records([])
            self.page_key = None
            self.widget.page.status.setText(f"Unable to read Groups: {exc}")
            if self.doc_loaded:
                self.doc_stale = True
                self.widget.doc.stale.show()

    def load(self):
        self.refresh_context()
        if self.owner is None or self.blocked():
            return
        try:
            records = self.records(AnnotationGroups(self.owner.doc))
            self.cancel_filter()
            self.snapshot = records
            self.snapshot_path = str(self.owner.path)
            self.snapshot_unsaved = self.owner.is_dirty
            self.doc_stale = False
            self.widget.doc.stale.hide()
            self.doc_loaded = True
            self.start_filter(deepcopy(self.applied_query))
        except Exception as exc:
            self.window.show_error("Load Groups", exc)

    def note_mutation(self, source):
        if self.widget is not None and self.doc_loaded and source.document is self.owner:
            self.doc_stale = True
            self.widget.doc.stale.show()

    def find(self):
        if not self.has_active_snapshot() or self.filter_job is not None or self.blocked():
            return
        view = self.widget.doc
        query = dict(conditions=view.conditions(), mode=view.include_mode_combo.currentData(),
                     scope=view.scope.currentData(), page_index=self.window.reading_workspace.active.page_index)
        try:
            compile_group_conditions(query)
        except Exception as exc:
            QMessageBox.warning(self.window, "Groups Filter", str(exc))
            return
        self.window.record_recent_search_terms([condition["text"] for condition in query["conditions"]])
        self.start_filter(query)

    def has_active_snapshot(self):
        pane = self.window.reading_workspace.active
        # Saving temporarily closes/reopens the native PDF, but not its shared document.
        # Filtering/export only need the plain-data snapshot, never an open PDF handle.
        if pane.document is not self.owner or self.owner is None:
            self.refresh_context()
            return False
        return self.doc_loaded

    def start_filter(self, query):
        self.cancel_filter()
        compiled = compile_group_conditions(query)
        job = dict(owner=self.owner, source=self.snapshot, query=query, compiled=compiled, cursor=0, results=[])
        self.filter_job = job
        self.widget.doc.set_filter_busy(True, self.doc_loaded, bool(self.displayed))
        self.widget.doc.status.setText(f"Filtering {len(self.snapshot)} loaded groups...")
        QTimer.singleShot(0, self, lambda: self.filter_step(job))

    def filter_step(self, job):
        if self.filter_job is not job or job["owner"] is not self.owner or job["source"] is not self.snapshot:
            return
        if not self.has_active_snapshot():
            self.cancel_filter()
            return
        view = self.widget.doc
        deadline = monotonic() + 0.012
        stop = min(len(job["source"]), job["cursor"] + 100)
        try:
            while job["cursor"] < stop and monotonic() < deadline:
                record = job["source"][job["cursor"]]
                job["cursor"] += 1
                if group_matches(record, job["query"], job["compiled"]):
                    job["results"].append(record)
            if job["cursor"] < len(job["source"]):
                view.progress.setRange(0, len(job["source"]))
                view.progress.setValue(job["cursor"])
                QTimer.singleShot(0, self, lambda: self.filter_step(job))
                return
            self.filter_job = None
            self.displayed, self.applied_query = job["results"], deepcopy(job["query"])
            view.set_records(self.displayed)
            scope = "Document" if self.applied_query["scope"] != "current_page" else f"Page {self.applied_query['page_index'] + 1}"
            view.status.setText(f"Loaded: {len(self.snapshot)} groups · Showing: {len(self.displayed)} groups · {scope}")
            view.set_filter_busy(False, True, bool(self.displayed))
        except Exception as exc:
            self.cancel_filter()
            self.window.show_error("Groups Filter", exc)

    def cancel_filter(self):
        if self.filter_job is None:
            return
        self.filter_job = None
        if self.widget is not None:
            self.widget.doc.set_filter_busy(False, self.doc_loaded, bool(self.displayed))
            self.widget.doc.status.setText("Filtering cancelled. Previous results retained.")

    def export(self):
        if not self.doc_loaded or not self.displayed or self.filter_job is not None:
            return
        if not self.has_active_snapshot():
            return
        # Capture exactly what is shown, independent of pending query edits or a modal dialog.
        records, query = deepcopy(self.displayed), deepcopy(self.applied_query)
        pdf_path, unsaved, owner = self.snapshot_path, self.snapshot_unsaved, self.owner
        stale = self.doc_stale
        now = datetime.now().astimezone()
        default_name = f"{Path(pdf_path).stem}-Groups-{now.strftime('%Y%m%d-%H%M%S')}"
        options = GroupsExportDialog.choose(self.window, default_name)
        if options is None:
            return
        format = options["format"]
        filters = dict(md="Markdown (*.md)", json="JSON (*.json)", txt="Text (*.txt)")
        path, _ = QFileDialog.getSaveFileName(self.window, "Export Groups", options["filename"], filters[format])
        if not path:
            return
        try:
            target = Path(path)
            if target.suffix.lower() != "." + format:
                target = target.with_name(target.name + "." + format)
            text, count = render_export(records, pdf_path, query, format, options["content"],
                                        stale=stale or self.doc_stale or owner is not self.owner,
                                        unsaved=unsaved, exported_at=now)
            target.write_text(text, encoding="utf-8")
            self.widget.doc.status.setText(f"Exported {count} groups: {target.name}")
        except Exception as exc:
            self.window.show_error("Export Groups", exc)

    def resolve_record(self, record):
        p = self.window.reading_workspace.active
        if p.document is not self.owner or p.doc is None or p.doc.is_closed:
            raise ValueError("The active document changed. Reload Groups")
        repo = AnnotationGroups(p.doc)
        group = next((g for g in repo.groups() if g.id == record["group"]), None)
        if group is None:
            raise ValueError("This group no longer exists. Click Load Groups to refresh")
        target = group.root
        if record["member"] is not None:
            matches = []
            for xref in group.members:
                page, annot = repo.resolve(group, xref)
                if record["uid"] and annot.info.get("id") == record["uid"]:
                    matches.append(xref)
            if len(matches) != 1:
                raise ValueError("This member changed or is missing. Click Load Groups to refresh")
            target = matches[0]
        page, annot = repo.resolve(group, target)
        return repo, group, page, annot

    def jump(self, record):
        if not record or self.blocked():
            return
        p = self.window.reading_workspace.active
        if p.body_text_controller.enabled or not p.annotation_controller.confirm_pending_props_text():
            return
        if p.inline_freetext_editor.is_active():
            p.inline_freetext_editor.accept_current()
            if p.inline_freetext_editor.is_active():
                return
        try:
            repo, group, page, annot = self.resolve_record(record)
            model = AnnotationRepository(p.doc).annotation_to_model(page.number, annot)
            p.annotation_controller.multi.clear()
            current = p.annotation_model_map.get(p.selected_annotation_id)
            if (current is not None and current.xref == model.xref and current.page_index == model.page_index
                    and (p.view_mode == "continuous" or p.page_index == model.page_index)):
                p.canvas_controller.annotation_locator.show(current)
                return
            p.record_view_location_before_navigation()
            p.annotation_controller.clear_tool_interaction()
            if p.view_mode == "continuous":
                p.canvas_controller.scroll_continuous_rect_into_view(model.page_index, model.rect)
                p.annotation_model_map[model.id] = model
                p.annotation_controller.select_annotation(model.id, center_on=False)
            else:
                if p.page_index != model.page_index:
                    p.page_index = model.page_index
                    p.render_page(preserve_selection=False)
                    p.sync_page_spin()
                p.select_annotation_by_xref(model.xref, render_page=False)
                p.annotation_controller.center_on_annotation(model)
            p.canvas_controller.annotation_locator.show(model)
            p.update_current_recent_page()
        except Exception as exc:
            self.window.show_error("Groups: 跳转到", exc)

    def delete(self, record):
        if not record or self.blocked():
            return
        try:
            repo, group, page, annot = self.resolve_record(record)
            member = annot.xref if record["member"] is not None else None
            entire = member is None or member == group.root
            text = ("删除整个组关系？" if entire else "删除此成员与组的关系？") + "\n仅删除关系，不删除任何 PDF 注释实例。"
            if QMessageBox.question(self.window, "删除", text,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            # Re-resolve after the modal dialog; a stale Doc snapshot is never authoritative.
            repo, group, page, annot = self.resolve_record(record)
            repo.remove_relation(group.id, annot.xref if record["member"] is not None else None)
            self.window.reading_workspace.active.mark_dirty()
            self.refresh_context()
        except Exception as exc:
            self.window.show_error("Groups: 删除关系", exc)
