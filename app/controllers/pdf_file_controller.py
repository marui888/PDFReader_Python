from __future__ import annotations

import gc
from pathlib import Path
import subprocess
from time import monotonic

import pymupdf as fitz
from PySide6.QtCore import QEventLoop, QObject, Qt, Slot
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from app.services.pdf_file_operations import (
    check_markdown_relocation, check_relocation, read_move_paths, relocate_pdf,
    rename_pdf_with_markdown,
)
from app.widgets.pdf_file_dialogs import FileOperationProgressDialog, MovePdfDialog, RenamePdfDialog


class PdfFileController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.busy = False

    @Slot(object, object)
    def show_context_menu(self, listing, pos):
        item = listing.itemAt(pos)
        if item is None or self.busy:
            return
        listing.setCurrentItem(item)
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self.window)
        self.add_file_actions(menu, path)
        menu.addSeparator()
        remove_action = menu.addAction("Remove from list")
        remove_action.triggered.connect(lambda checked=False: self.remove_file_from_list(listing, path))
        menu.exec(listing.viewport().mapToGlobal(pos))

    def remove_file_from_list(self, listing, path):
        window = self.window
        widget = window.navigation_widget.files_widget
        key = window.reading_workspace.path_key(path)
        if listing is widget.recent_files:
            window.recent_files = [
                record for record in window.recent_files
                if window.reading_workspace.path_key(record["path"]) != key
            ]
            window.save_app_settings()
            window.refresh_recent_files_menu()
        elif listing is widget.current_files:
            # Only edit the visible list. A later directory reload scans the
            # disk again; no session or on-disk file is changed here.
            for row in range(listing.count() - 1, -1, -1):
                if window.reading_workspace.path_key(listing.item(row).data(Qt.ItemDataRole.UserRole)) == key:
                    listing.takeItem(row)
            widget.count_label.setText(f"{listing.count()} 个 PDF 文件（不包含子目录）")

    def add_file_actions(self, menu, path):
        path = Path(path)
        blocked = self.operations_blocked()
        for name in ("Copy Filename", "Open Folder", "Rename", "MoveTo"):
            action = menu.addAction(name)
            action.setEnabled(not self.busy and
                              (name not in ("Rename", "MoveTo") or (path.is_file() and not blocked)))
            action.triggered.connect(
                lambda checked=False, operation=name, target=path: self.run_file_action(operation, target)
            )

    @Slot(object, object)
    def show_directory_context_menu(self, listing, pos):
        item = listing.itemAt(pos)
        if item is None:
            return
        listing.setCurrentItem(item)
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self.window)
        for name in ("Copy Foldername", "Open", "Remove from list"):
            action = menu.addAction(name)
            action.triggered.connect(
                lambda checked=False, operation=name, target=path: self.run_directory_action(operation, target)
            )
        menu.exec(listing.viewport().mapToGlobal(pos))

    def run_directory_action(self, operation, path):
        path = Path(path)
        if operation == "Copy Foldername":
            QApplication.clipboard().setText(path.name or str(path))
        elif operation == "Open":
            try:
                if not path.is_dir():
                    raise FileNotFoundError(f"Directory not found:\n{path}")
                subprocess.Popen(["explorer.exe", str(path.resolve())])
            except OSError as exc:
                QMessageBox.warning(self.window, "Open Folder", str(exc))
        elif operation == "Remove from list":
            window = self.window
            key = window.reading_workspace.path_key(path)
            window.recent_directories = [
                item for item in window.recent_directories
                if window.reading_workspace.path_key(item) != key
            ]
            window.save_app_settings()
            window.refresh_recent_files_menu()

    def run_file_action(self, operation, path):
        if self.busy or (operation in ("Rename", "MoveTo") and self.operations_blocked()):
            return
        if (operation in ("Rename", "MoveTo") and not
                self.window.reading_workspace.active.annotation_controller.confirm_pending_props_text()):
            return
        if operation == "Copy Filename":
            QApplication.clipboard().setText(path.name)
        elif operation == "Open Folder":
            try:
                subprocess.Popen(["explorer.exe", "/select,", str(path.resolve())])
            except OSError as exc:
                QMessageBox.warning(self.window, "Open Folder", str(exc))
        elif operation == "Rename":
            self.choose_rename(path)
        elif operation == "MoveTo":
            self.choose_move(path)

    def operations_blocked(self):
        window = self.window
        return (self.busy or window.index_management_controller.applying
                or window.index_management_controller.preparing or window.reindex_thread is not None
                or window.bulk_annotation_controller.dialog is not None)

    def choose_rename(self, path):
        try:
            dialog = RenamePdfDialog(path, self.window)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, "Rename", str(exc))
            return
        while dialog.exec() == QDialog.DialogCode.Accepted:
            target = path.with_name(dialog.name.text())
            if target == path:
                return
            try:
                check_relocation(path, target)
                markdown = dialog.markdown_path if dialog.md_file.isChecked() else None
                markdown_target = check_markdown_relocation(path, target, markdown)
            except Exception as exc:
                QMessageBox.warning(dialog, "Rename", str(exc))
                continue
            message = f"原文件名：\n{path.name}\n\n新文件名：\n{target.name}"
            if markdown_target is not None:
                message += f"\n\nMD File：\n{markdown.name}\n→ {markdown_target.name}"
            answer = QMessageBox.question(dialog, "Confirm Rename", message,
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.Yes)
            if answer == QMessageBox.StandardButton.Yes:
                self.change_path(path, target, "Rename", markdown=markdown)
                return

    def choose_move(self, path):
        try:
            entries = read_move_paths(self.window.move_to_path_list)
            dialog = MovePdfDialog(path, entries, self.window)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.change_path(path, dialog.target_folder() / path.name, "MoveTo")
        except Exception as exc:
            QMessageBox.warning(self.window, "MoveTo", str(exc))

    def _restore_active(self, active_pane, active_sessions):
        workspace = self.window.reading_workspace
        for pane, session in active_sessions:
            if session in pane.sessions:
                pane.document_controller.set_active_session(pane.sessions.index(session), preserve_selection=True)
        workspace.activate(active_pane)
        workspace.refresh_active()

    def _restore_sessions(self, snapshots, path):
        errors = []
        documents = {id(session.document): session.document for _, _, session in snapshots}
        for document in documents.values():
            if document.doc is not None and not document.doc.is_closed:
                continue
            try:
                document.doc = fitz.open(path)
                document.path = path
                document.is_dirty = False
                document.undo_action = None
                document.freetext_snapshot = None
            except Exception as exc:
                document.doc = None
                errors.append(f"无法重新打开 {path}：{exc}")
        for pane, index, session in snapshots:
            if session.doc is None:
                continue
            try:
                if session in pane.sessions:
                    continue
                index = min(index, len(pane.sessions))
                if pane.active_session_index is not None and pane.active_session_index >= index:
                    pane.active_session_index += 1
                pane.sessions.insert(index, session)
                pane.updating_document_tabs = True
                try:
                    pane.document_tabs.insertTab(index, pane.document_controller.document_tab_title(session))
                    pane.document_controller.update_document_tab_title(index)
                    pane.document_tabs.show()
                finally:
                    pane.updating_document_tabs = False
            except Exception as exc:
                errors.append(f"无法恢复阅读 TAB：{exc}")
        return errors

    def change_path(self, source, target, operation, markdown=None):
        window = self.window
        if self.operations_blocked():
            return
        source, target = source.resolve(), target.resolve()
        source_font_size = next((record.get("freetext_font_size") for record in window.recent_files
                                 if window.reading_workspace.path_key(record["path"])
                                 == window.reading_workspace.path_key(source)), None)
        all_annotations = window.all_annotations_controller
        if all_annotations.job_owner is not None and all_annotations.job_owner.path.resolve() == source:
            all_annotations.before_save(all_annotations.job_owner)
        text_search = window.text_search_controller
        if text_search.job_owner is not None and text_search.job_owner.path.resolve() == source:
            text_search.before_save(text_search.job_owner)
        syntax = window.syntax_analysis_controller
        if syntax.job_owner is not None and syntax.job_owner.path.resolve() == source:
            syntax.before_save(syntax.job_owner)
        try:
            check_relocation(source, target)
            markdown_target = check_markdown_relocation(source, target, markdown)
        except Exception as exc:
            QMessageBox.warning(window, operation, str(exc))
            return
        workspace = window.reading_workspace
        original_pane = workspace.active
        sync_enabled = workspace.sync.enabled
        active_sessions = [(pane, pane.session) for pane in workspace.panes]
        recent_page = workspace.active.document_controller.recent_page_index(source)
        snapshots = []
        detached = False
        succeeded = False
        error = ""
        restore_errors = []
        progress_dialog = None
        self.busy = True
        try:
            with workspace.sync.hold(), workspace.preserve_tool_mode():
                # Commit editors before checking shared dirty state; keep only plain/session state.
                for pane in workspace.panes:
                    if pane.pdf_path is not None and workspace.path_key(pane.pdf_path) == workspace.path_key(source):
                        if pane.inline_freetext_editor.is_active():
                            pane.inline_freetext_editor.accept_current()
                        pane.document_controller.save_active_session_state()
                snapshots = [(pane, index, session) for pane in workspace.panes
                             for index, session in enumerate(pane.sessions)
                             if workspace.path_key(session.path) == workspace.path_key(source)]
                documents = {}
                for pane, index, session in snapshots:
                    if id(session.document) in documents:
                        continue
                    documents[id(session.document)] = session.document
                    if not pane.document_controller.confirm_unsaved_session(index, operation):
                        return
                # Save can reopen the document. Release its new references before touching disk.
                for document in documents.values():
                    pane = next(p for p, _, s in snapshots if s.document is document)
                    if pane.document is document:
                        workspace.prepare_document_save(pane)
                progress_dialog = FileOperationProgressDialog(f"{operation}：正在关闭阅读窗口…", window)
                progress_dialog.setWindowTitle(operation)
                progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
                progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
                progress_dialog.show()
                last_progress = [0.0]

                def progress(label, value=0, maximum=1):
                    now = monotonic()
                    if value < maximum and now - last_progress[0] < 0.1:
                        return
                    last_progress[0] = now
                    progress_dialog.setLabelText(f"{operation}：{label}")
                    progress_dialog.setValue(int(value * 1000 / max(1, maximum)))
                    QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

                # Mark before removing any session, so even an interrupted close is restored.
                detached = True
                for pane in workspace.panes:
                    for _, _, session in reversed([entry for entry in snapshots if entry[0] is pane]):
                        if session in pane.sessions:
                            pane.document_controller.close_session(pane.sessions.index(session))
                for document in documents.values():
                    if document.doc is not None and not document.doc.is_closed:
                        document.doc.close()
                    document.doc = None
                    document.undo_action = None
                    document.freetext_snapshot = None
                    workspace.pending_documents.pop(id(document), None)
                gc.collect()
                progress("正在处理文件")
                if operation == "Rename":
                    rename_pdf_with_markdown(source, target, markdown, progress)
                else:
                    relocate_pdf(source, target, progress)
                succeeded = True
                progress("文件操作完成，正在恢复阅读窗口")
        except Exception as exc:
            error = str(exc)
        finally:
            if detached:
                actual_path = target if succeeded else source
                if not actual_path.exists() and target.exists():
                    actual_path = target
                restore_errors = self._restore_sessions(snapshots, actual_path)
            try:
                self._restore_active(original_pane, active_sessions)
                workspace.sync.set_enabled(sync_enabled)
                if succeeded:
                    controller = workspace.active.document_controller
                    # Move the whole recent record, including its document font default.
                    for record in window.recent_files:
                        if workspace.path_key(record["path"]) == workspace.path_key(source):
                            record["path"] = str(target)
                    window.recent_files = [record for record in window.recent_files
                                           if workspace.path_key(record["path"]) != workspace.path_key(source)]
                    controller.update_recent_file(target, next((s.page_index for _, _, s in snapshots), recent_page))
                    if source_font_size is not None:
                        index = controller.recent_file_index(target)
                        window.recent_files[index]["freetext_font_size"] = source_font_size
                        window.save_app_settings()
                    widget = window.navigation_widget.files_widget if window.navigation_widget is not None else None
                    if widget is not None and widget.current_directory is not None:
                        widget.load_directory(widget.current_directory)
                    if window.annotation_search_widget is not None:
                        window.annotation_search_widget.clear_results()
                        window.annotation_search_widget.set_index_status("文件路径已改变，请调整索引来源并更新索引。", stale=True)
            except Exception as exc:
                restore_errors.append(str(exc))
            self.busy = False
            if progress_dialog is not None:
                progress_dialog.done(QDialog.DialogCode.Accepted)
                progress_dialog.deleteLater()
        if error or restore_errors:
            QMessageBox.warning(window, operation, "\n".join(([error] if error else []) + restore_errors))
        if succeeded:
            window.log_debug(f"{operation} completed: source={source} -> target={target}")
            if markdown_target is not None:
                window.log_debug(f"MD rename completed: source={markdown} -> target={markdown_target}")
            window.statusBar().showMessage(
                f"{operation} 已完成：{target}。如已建立索引，请在 Index Management 调整来源并更新索引。", 10000
            )
            if operation != "Rename" or window.confirm_before_save_incrementally:
                QMessageBox.information(window, operation, f"已完成：\n{target}\n\n如该文件已建立索引，请在 Index Management 调整来源并更新索引。")
