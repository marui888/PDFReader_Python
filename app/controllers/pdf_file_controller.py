from __future__ import annotations

import gc
from pathlib import Path
import subprocess
from time import monotonic

import pymupdf as fitz
from PySide6.QtCore import QEventLoop, QObject, Qt, Slot
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from app.services.pdf_file_operations import check_relocation, read_move_paths, relocate_pdf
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
        copy = menu.addAction("Copy Filename")
        folder = menu.addAction("Open Folder")
        rename = menu.addAction("Rename")
        move = menu.addAction("MoveTo")
        blocked = self.operations_blocked()
        rename.setEnabled(path.is_file() and not blocked)
        move.setEnabled(path.is_file() and not blocked)
        action = menu.exec(listing.viewport().mapToGlobal(pos))
        if action == copy:
            QApplication.clipboard().setText(path.name)
        elif action == folder:
            try:
                subprocess.Popen(["explorer.exe", "/select,", str(path.resolve())])
            except OSError as exc:
                QMessageBox.warning(self.window, "Open Folder", str(exc))
        elif action == rename:
            self.choose_rename(path)
        elif action == move:
            self.choose_move(path)

    def operations_blocked(self):
        window = self.window
        return (self.busy or window.index_management_controller.applying
                or window.index_management_controller.preparing or window.reindex_thread is not None
                or window.bulk_annotation_controller.dialog is not None)

    def choose_rename(self, path):
        dialog = RenamePdfDialog(path, self.window)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            target = path.with_name(dialog.name.text())
            if target == path:
                return
            try:
                check_relocation(path, target)
            except Exception as exc:
                QMessageBox.warning(dialog, "Rename", str(exc))
                continue
            answer = QMessageBox.question(dialog, "Confirm Rename", f"原文件名：\n{path.name}\n\n新文件名：\n{target.name}",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self.change_path(path, target, "Rename")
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

    def change_path(self, source, target, operation):
        window = self.window
        if self.operations_blocked():
            return
        source, target = source.resolve(), target.resolve()
        try:
            check_relocation(source, target)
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
                    window.recent_files = [record for record in window.recent_files
                                           if workspace.path_key(record["path"]) != workspace.path_key(source)]
                    controller.update_recent_file(target, next((s.page_index for _, _, s in snapshots), recent_page))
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
            QMessageBox.information(window, operation, f"已完成：\n{target}\n\n如该文件已建立索引，请在 Index Management 调整来源并更新索引。")
