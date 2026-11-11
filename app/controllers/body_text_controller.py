from __future__ import annotations

import pymupdf as fitz
from time import monotonic

from PySide6.QtCore import QEventLoop, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPen
from PySide6.QtWidgets import QApplication, QDialog, QGraphicsItem, QMenu

from app.services.body_text_edit import body_text_blocks
from app.services.pdf_image_edit import BodyImage, body_images, image_thumbnail
from app.services.page_area_delete import AreaDeleteError, apply_area_deletion, plan_area_deletion
from app.services.pdf_vector_edit import BodyVector, body_vectors
from app.widgets.image_delete_dialog import AreaDeleteDialog
from app.widgets.pdf_file_dialogs import FileOperationProgressDialog


class BodyTextController:
    def __init__(self, pane):
        self.pane = pane
        self.enabled = False
        self.items = []
        self.corner_items = []
        self.blocks = []
        self.images = []
        self.vectors = []
        self.show_vectors = False
        self.drag_start = None
        self.marquee_item = None
        self.drag_base = []
        self.image_busy = False
        self.selected = []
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
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        try:
            if pane.doc[pane.page_index].rotation:
                raise ValueError("测试版暂不处理旋转页面。")
            blocks = [block for block in body_text_blocks(pane.doc[pane.page_index]) if block.horizontal]
            images = body_images(pane.doc[pane.page_index])
            vectors = body_vectors(pane.doc[pane.page_index])
            if not blocks and not images and not vectors:
                raise ValueError("当前页没有可识别的正文、图片或矢量图形。")
            if pane.inline_freetext_editor.is_active():
                pane.inline_freetext_editor.accept_current()
            pane.annotation_controller.clear_tool_interaction()
            pane.annotation_controller.select_annotation(None)
            self.enabled = True
            self.context = (pane.session, id(pane.doc), pane.page_index, pane.view_mode)
            self.blocks = blocks
            self.images = images
            self.vectors = vectors
            self.draw()
            pane.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            pane.update_actions()
            pane.statusBar().showMessage("蓝框正文、绿框图片；可开启紫框矢量图形。Ctrl 单击多选；拖框完整选择图形；右键删除。图片删除范围为全文。")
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
        self.clear_drag()
        self.context = None
        self.selected = []
        self.blocks = []
        self.images = []
        self.vectors = []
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
        self.clear_drag()
        try:
            self.blocks = [block for block in body_text_blocks(self.pane.doc[self.pane.page_index]) if block.horizontal]
            self.images = body_images(self.pane.doc[self.pane.page_index])
            self.vectors = body_vectors(self.pane.doc[self.pane.page_index])
            self.selected = [block for block in self.visible_blocks() if block in self.selected]
            self.draw()
        except Exception as exc:
            self.exit()
            self.pane.show_error("页面编辑区域识别失败", exc)

    def visible_blocks(self):
        return self.blocks + self.images + (self.vectors if self.show_vectors else [])

    def is_large_vector(self, block):
        if not isinstance(block, BodyVector):
            return False
        page = self.pane.doc[self.pane.page_index].rect
        rect = fitz.Rect(block.rect)
        return rect.width >= page.width * 0.4 or rect.height >= page.height * 0.4

    def set_vectors_visible(self, visible):
        self.validate_context()
        if not self.enabled:
            return
        self.clear_drag()
        self.show_vectors = bool(visible)
        self.selected = [block for block in self.selected if block in self.visible_blocks()]
        self.draw()
        self.pane.update_actions()

    def draw(self):
        self.clear_items()
        pane = self.pane
        for block in self.visible_blocks():
            rect = (pane.canvas_controller.continuous_scene_rect_for_pdf_rect(pane.page_index, fitz.Rect(block.rect))
                    if pane.view_mode == "continuous" else pane.scene_rect(fitz.Rect(block.rect)))
            selected = block in self.selected
            large = self.is_large_vector(block)
            color = "#8b3fc7" if isinstance(block, BodyVector) else "#00856a" if isinstance(block, BodyImage) else "#0078d4"
            if large and not selected:
                color = "#c9acd9"
            pen = QPen(QColor("#d97706" if selected else color), 2 if selected else 1)
            if large and not selected:
                pen.setStyle(Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            item = pane.scene.addRect(rect, pen, QBrush(QColor(255, 165, 0, 35) if selected else Qt.GlobalColor.transparent))
            item.setZValue(10020)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            if isinstance(block, BodyImage):
                item.setToolTip(block.problem or "图片：右键删除全文中共用的这张图片。")
            elif isinstance(block, BodyVector):
                item.setToolTip(
                    "大范围路径：仅点击边缘选中；内部可拖框选择小图形。仅删除当前页。" if large else
                    "矢量图形路径：单击或 Ctrl 多选；拖框完整选择图标路径；仅删除当前页。"
                )
            self.items.append((block, item))
            if selected:
                for corner in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                    marker = pane.scene.addRect(QRectF(-3, -3, 6, 6), QPen(Qt.PenStyle.NoPen), QBrush(Qt.GlobalColor.black))
                    marker.setPos(corner)
                    marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                    marker.setZValue(10021)
                    marker.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                    self.corner_items.append(marker)

    def hit_at(self, scene_pos):
        def near_edge(item):
            rect = item.rect()
            return min(abs(scene_pos.x() - rect.left()), abs(scene_pos.x() - rect.right()),
                       abs(scene_pos.y() - rect.top()), abs(scene_pos.y() - rect.bottom())) <= 4

        hits = [(block, item) for block, item in self.items if item.rect().contains(scene_pos)
                and (not self.is_large_vector(block) or near_edge(item))]
        # A large background can surround a smaller text box. Its border remains selectable.
        edge_hits = [(block, item) for block, item in hits if isinstance(block, (BodyImage, BodyVector))
                     and not self.is_large_vector(block) and near_edge(item)]
        hits = edge_hits or hits
        return min(hits, key=lambda entry: entry[1].rect().width() * entry[1].rect().height())[0] if hits else None

    def select_at(self, scene_pos, modifiers=Qt.KeyboardModifier.NoModifier):
        self.validate_context()
        if not self.enabled:
            return
        hit = self.hit_at(scene_pos)
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if hit is not None:
                if hit in self.selected:
                    self.selected.remove(hit)
                else:
                    self.selected.append(hit)
        else:
            self.selected = [hit] if hit is not None else []
        self.draw()

    def clear_drag(self):
        self.drag_start = None
        self.drag_base = []
        if self.marquee_item is not None:
            self.pane.canvas_controller.safe_remove_scene_item(self.marquee_item)
            self.marquee_item = None

    def mouse_press(self, scene_pos, modifiers):
        self.clear_drag()
        base = list(self.selected) if modifiers & Qt.KeyboardModifier.ControlModifier else []
        self.select_at(scene_pos, modifiers)
        if self.enabled and self.show_vectors:
            self.drag_start = QPointF(scene_pos)
            self.drag_base = base

    def mouse_move(self, scene_pos):
        self.validate_context()
        if not self.enabled or self.drag_start is None:
            return
        rect = QRectF(self.drag_start, scene_pos).normalized()
        if max(rect.width(), rect.height()) < 4:
            return
        if self.marquee_item is None:
            pen = QPen(QColor("#8b3fc7"), 1, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            self.marquee_item = self.pane.scene.addRect(rect, pen, QBrush(QColor(139, 63, 199, 20)))
            self.marquee_item.setZValue(10022)
            self.marquee_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.marquee_item.setRect(rect)
        contained = [block for block, item in self.items if isinstance(block, BodyVector) and rect.contains(item.rect())]
        self.selected = list(dict.fromkeys(self.drag_base + contained))
        self.draw()

    def mouse_release(self, scene_pos):
        self.mouse_move(scene_pos)
        self.clear_drag()

    def context_menu(self, scene_pos, screen_pos):
        self.validate_context()
        if not self.enabled:
            return
        self.clear_drag()
        hit = self.hit_at(scene_pos)
        if self.selected and isinstance(hit, BodyVector) and hit not in self.selected:
            selected_rects = [item.rect() for block, item in self.items if block in self.selected]
            if selected_rects:
                group_rect = QRectF(selected_rects[0])
                for rect in selected_rects[1:]:
                    group_rect = group_rect.united(rect)
                hit_rect = next((item.rect() for block, item in self.items if block == hit), None)
                if group_rect.contains(scene_pos) and hit_rect is not None and hit_rect.contains(group_rect):
                    hit = self.selected[0]
        if hit is None and not self.selected:
            return
        if hit is not None and hit not in self.selected:
            self.selected = [hit]
            self.draw()
        selected = tuple(self.selected)
        menu = QMenu(self.pane)
        if selected and all(isinstance(block, BodyVector) for block in selected):
            delete = menu.addAction(f"删除所选图形（{len(selected)} 条路径，仅当前页）")
        elif len(selected) > 1:
            delete = menu.addAction(f"Delete Selected Areas — 删除所选区域 ({len(selected)})")
        elif isinstance(hit, BodyImage):
            delete = menu.addAction("Delete Image from Document — 删除全文共用图片")
        else:
            delete = menu.addAction("Delete Text Block")
        problems = [block.problem for block in selected if isinstance(block, BodyImage) and block.problem]
        if problems:
            delete.setEnabled(False)
            menu.addAction(problems[0]).setEnabled(False)
        if menu.exec(screen_pos) != delete:
            return
        self.delete_areas(selected)

    def delete_areas(self, selected):
        pane = self.pane
        if self.image_busy or not self.enabled or not self.is_current() or self.blocked():
            return
        self.image_busy = True
        progress_dialog = None
        touched = False
        error = None
        try:
            progress_dialog = FileOperationProgressDialog("正在检查所选区域及图片的全文范围…", pane)
            progress_dialog.setWindowTitle("Delete Selected Areas")
            progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
            progress_dialog.show()
            last = [0.0]

            def progress(message, value, maximum):
                now = monotonic()
                if value < maximum and now - last[0] < 0.1:
                    return
                last[0] = now
                progress_dialog.setLabelText(message)
                progress_dialog.setValue(int(value * 1000 / max(1, maximum)))
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                if not self.enabled or not self.is_current() or self.blocked():
                    raise AreaDeleteError("阅读状态已改变，批量删除已取消。")

            plan = plan_area_deletion(pane.doc, pane.page_index, selected, progress)
            thumbnails = tuple(image_thumbnail(pane.doc, image_plan.image) for image_plan in plan.images)
            progress_dialog.done(QDialog.DialogCode.Accepted)
            progress_dialog.deleteLater()
            progress_dialog = None
            dialog = AreaDeleteDialog(plan, thumbnails, pane)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            if not self.enabled or not self.is_current() or self.blocked():
                return
            progress_dialog = FileOperationProgressDialog("正在复核并删除所选区域…", pane)
            progress_dialog.setWindowTitle("Delete Selected Areas")
            progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            progress_dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
            progress_dialog.show()
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            if not self.enabled or not self.is_current() or self.blocked():
                return
            apply_area_deletion(pane.doc, plan, progress)
            touched = True
        except Exception as exc:
            touched, error = getattr(exc, "touched", False), str(exc)
        finally:
            self.image_busy = False
            if progress_dialog is not None:
                progress_dialog.done(QDialog.DialogCode.Accepted)
                progress_dialog.deleteLater()
        if touched:
            error = self.refresh_document(error, "已删除所选区域；尚未保存。正文或矢量删除后请使用 File → Save Fully Rewrite。")
        if error is not None:
            pane.show_error("Delete Selected Areas", RuntimeError(error))

    def refresh_document(self, error, success_message):
        pane = self.pane
        getattr(pane, "host_window", pane).text_search_controller.body_changed(pane.document)
        getattr(pane, "host_window", pane).syntax_analysis_controller.body_changed(pane.document)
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
