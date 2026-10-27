from __future__ import annotations

import pymupdf as fitz
from time import monotonic

from PySide6.QtCore import QEventLoop, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPen
from PySide6.QtWidgets import QApplication, QDialog, QGraphicsItem, QMenu, QMessageBox

from app.services.body_text_edit import BodyTextDeleteError, body_text_blocks, delete_body_text_block
from app.services.pdf_image_edit import BodyImage, ImageDeleteError, body_images, delete_document_image, image_thumbnail, plan_image_deletion
from app.widgets.image_delete_dialog import ImageDeleteDialog
from app.widgets.pdf_file_dialogs import FileOperationProgressDialog


class BodyTextController:
    def __init__(self, pane):
        self.pane = pane
        self.enabled = False
        self.items = []
        self.corner_items = []
        self.blocks = []
        self.images = []
        self.image_busy = False
        self.selected = None
        self.context = None

    def is_current(self):
        pane = self.pane
        return self.context == (pane.session, id(pane.doc), pane.page_index, pane.view_mode) and pane.reading_workspace.active is pane

    def blocked(self):
        pane = self.pane
        return (pane.doc is None or pane.doc.is_closed or pane.index_management_controller.applying
                or pane.index_management_controller.preparing or pane.reindex_thread is not None
                or pane.bulk_annotation_controller.dialog is not None or pane.pdf_file_controller.busy)

    def toggle(self):
        if self.enabled:
            self.exit()
            return
        pane = self.pane
        if self.blocked():
            return
        try:
            if pane.doc[pane.page_index].rotation:
                raise ValueError("测试版暂不处理旋转页面。")
            blocks = [block for block in body_text_blocks(pane.doc[pane.page_index]) if block.horizontal]
            images = body_images(pane.doc[pane.page_index])
            if not blocks and not images:
                raise ValueError("当前页没有可识别的横排正文区域或图片。")
            if pane.inline_freetext_editor.is_active():
                pane.inline_freetext_editor.accept_current()
            pane.annotation_controller.clear_tool_interaction()
            pane.annotation_controller.select_annotation(None)
            self.enabled = True
            self.context = (pane.session, id(pane.doc), pane.page_index, pane.view_mode)
            self.blocks = blocks
            self.images = images
            self.draw()
            pane.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            pane.update_actions()
            pane.statusBar().showMessage("编辑测试：蓝框为正文、绿框为图片；图片右键仅支持删除全文共用对象；Exit Editing 退出。")
        except Exception as exc:
            self.exit()
            pane.show_error("Enter Editing", exc)

    def clear_items(self):
        for _, item in self.items:
            self.pane.canvas_controller.safe_remove_scene_item(item)
        self.items.clear()
        for item in self.corner_items:
            self.pane.canvas_controller.safe_remove_scene_item(item)
        self.corner_items.clear()

    def exit(self):
        if not self.enabled and not self.items and not self.corner_items:
            return
        self.enabled = False
        self.context = None
        self.selected = None
        self.blocks = []
        self.images = []
        self.clear_items()
        if self.pane.reading_workspace.active is self.pane:
            self.pane.update_actions()
            message = "已退出编辑。"
            if getattr(self.pane, "is_dirty", False):
                message += "未保存的修改仍保留，请手动保存。"
            self.pane.statusBar().showMessage(message)

    def validate_context(self):
        if self.enabled and not self.is_current():
            self.exit()

    def after_render(self):
        self.validate_context()
        if not self.enabled:
            return
        try:
            self.blocks = [block for block in body_text_blocks(self.pane.doc[self.pane.page_index]) if block.horizontal]
            self.images = body_images(self.pane.doc[self.pane.page_index])
            self.selected = None
            self.draw()
        except Exception as exc:
            self.exit()
            self.pane.show_error("页面编辑区域识别失败", exc)

    def draw(self):
        self.clear_items()
        pane = self.pane
        for block in self.blocks + self.images:
            rect = (pane.canvas_controller.continuous_scene_rect_for_pdf_rect(pane.page_index, fitz.Rect(block.rect))
                    if pane.view_mode == "continuous" else pane.scene_rect(fitz.Rect(block.rect)))
            selected = block is self.selected
            color = "#00856a" if isinstance(block, BodyImage) else "#0078d4"
            pen = QPen(QColor("#d97706" if selected else color), 2 if selected else 1)
            pen.setCosmetic(True)
            item = pane.scene.addRect(rect, pen, QBrush(QColor(255, 165, 0, 35) if selected else Qt.GlobalColor.transparent))
            item.setZValue(10020)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            if isinstance(block, BodyImage):
                item.setToolTip(block.problem or "图片：右键删除全文中共用的这张图片。")
            self.items.append((block, item))
            if selected:
                for corner in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                    marker = pane.scene.addRect(QRectF(-3, -3, 6, 6), QPen(Qt.PenStyle.NoPen), QBrush(Qt.GlobalColor.black))
                    marker.setPos(corner)
                    marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                    marker.setZValue(10021)
                    marker.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                    self.corner_items.append(marker)

    def select_at(self, scene_pos):
        self.validate_context()
        if not self.enabled:
            return
        hits = [(block, item) for block, item in self.items if item.rect().contains(scene_pos)]
        # A large background can surround a smaller text box. Its border remains selectable.
        edge_hits = [(block, item) for block, item in hits if isinstance(block, BodyImage)
                     and min(abs(scene_pos.x() - item.rect().left()), abs(scene_pos.x() - item.rect().right()),
                             abs(scene_pos.y() - item.rect().top()), abs(scene_pos.y() - item.rect().bottom())) <= 4]
        hits = edge_hits or hits
        self.selected = min(hits, key=lambda entry: entry[1].rect().width() * entry[1].rect().height())[0] if hits else None
        self.draw()

    def context_menu(self, scene_pos, screen_pos):
        self.select_at(scene_pos)
        if self.selected is None:
            return
        block = self.selected
        menu = QMenu(self.pane)
        if isinstance(block, BodyImage):
            delete = menu.addAction("Delete Image from Document — 删除全文共用图片")
            if block.problem:
                delete.setEnabled(False)
                menu.addAction(block.problem).setEnabled(False)
        else:
            delete = menu.addAction("Delete Text Block")
        if menu.exec(screen_pos) != delete:
            return
        if isinstance(block, BodyImage):
            self.delete_image(block)
        else:
            self.delete(block)

    def delete_image(self, image):
        pane = self.pane
        if self.image_busy or not self.enabled or not self.is_current() or self.blocked():
            return
        self.image_busy = True
        progress_dialog = None
        touched = False
        error = None
        try:
            progress_dialog = FileOperationProgressDialog("正在检查全文中使用此图片的页面…", pane)
            progress_dialog.setWindowTitle("Delete Image from Document")
            progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
            progress_dialog.show()
            last = [0.0]

            def progress(value, maximum):
                now = monotonic()
                if value < maximum and now - last[0] < 0.1:
                    return
                last[0] = now
                progress_dialog.setLabelText(f"正在检查第 {value} / {maximum} 页…")
                progress_dialog.setValue(int(value * 1000 / max(1, maximum)))
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                if not self.enabled or not self.is_current() or self.blocked():
                    raise ImageDeleteError("阅读状态已改变，图片删除已取消。")

            plan = plan_image_deletion(pane.doc, pane.page_index, image, progress)
            thumbnail = image_thumbnail(pane.doc, image)
            progress_dialog.done(QDialog.DialogCode.Accepted)
            progress_dialog.deleteLater()
            progress_dialog = None
            dialog = ImageDeleteDialog(plan, thumbnail, pane)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            if not self.enabled or not self.is_current() or self.blocked():
                return
            progress_dialog = FileOperationProgressDialog("正在复核并删除全文中的共用图片…", pane)
            progress_dialog.setWindowTitle("Delete Image from Document")
            progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
            progress_dialog.show()
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            if not self.enabled or not self.is_current() or self.blocked():
                return
            delete_document_image(pane.doc, plan)
            touched = True
        except ImageDeleteError as exc:
            touched, error = exc.touched, str(exc)
        except Exception as exc:
            error = str(exc)
        finally:
            self.image_busy = False
            if progress_dialog is not None:
                progress_dialog.done(QDialog.DialogCode.Accepted)
                progress_dialog.deleteLater()
        if touched:
            error = self.refresh_document(error, "已删除全文中共用的图片；尚未保存，请手动保存。")
        if error is not None:
            pane.show_error("Delete Image from Document", RuntimeError(error))

    def delete(self, block):
        pane = self.pane
        if not self.enabled or not self.is_current() or self.blocked():
            return
        box = QMessageBox(pane)
        box.setWindowTitle("Delete Text Block")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("删除选中的 PDF 正文区域？")
        box.setInformativeText("本操作不支持 Undo，并清空原有撤销记录。修改先保留在内存中，手动保存后写入文件。退出编辑模式不会撤销删除。")
        box.setDetailedText(block.text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        if not self.enabled or not self.is_current() or self.blocked():
            return
        touched = False
        error = None
        try:
            delete_body_text_block(pane.doc, pane.page_index, block)
            touched = True
        except BodyTextDeleteError as exc:
            touched, error = exc.touched, str(exc)
        except Exception as exc:
            error = str(exc)
        if touched:
            error = self.refresh_document(error, "已删除正文区域；尚未保存，请手动保存。")
        if error is not None:
            pane.show_error("Delete Text Block", RuntimeError(error))

    def refresh_document(self, error, success_message):
        pane = self.pane
        pane.mark_dirty()
        pane.clear_undo()
        workspace = pane.reading_workspace
        document = pane.document
        try:
            with workspace.sync.hold():
                for view in workspace.panes:
                    if view.document is document:
                        view.text_lines_cache = None
                        view.text_lines_cache_page_index = None
                        view.clear_continuous_pixmap_cache()
                        view.clear_continuous_annotation_cache()
                        view.canvas_controller.render_page(preserve_selection=False, keep_view_position=True)
                workspace.pending_documents.pop(id(document), None)
        except Exception as exc:
            error = (error + "\n" if error else "") + f"PDF 已修改，但阅读视图刷新失败：{exc}"
            self.exit()
        pane.statusBar().showMessage(success_message if error is None else "PDF 操作失败，内存可能已有修改；尚未保存。")
        return error
