from __future__ import annotations

import pymupdf as fitz
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QCursor, QImage, QKeySequence, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QGraphicsPixmapItem

from app.anchors import text_affects_anchor_data
from app.services.freetext_copy import FREETEXT_MIME, copy_freetext, paste_freetext, serialize_freetext


class FreeTextCopyController:
    def __init__(self, pane):
        self.pane = pane
        self.gesture = None
        self.preview = None

    def clipboard_available(self):
        pane = self.pane
        return (pane.doc is not None and not pane.doc.is_closed
                and not getattr(getattr(getattr(pane, "annotation_controller", None), "multi", None), "active", False)
                and pane.reading_workspace.active is pane
                and not pane.inline_freetext_editor.is_active()
                and not pane.body_text_controller.enabled and self.gesture is None
                and not pane.index_management_controller.applying
                and not pane.index_management_controller.preparing
                and pane.reindex_thread is None and not pane.bulk_annotation_controller.busy
                and not pane.pdf_file_controller.busy)

    def clipboard_key(self, event):
        if not self.clipboard_available():
            return False
        if event.matches(QKeySequence.StandardKey.Copy):
            model = self.pane.annotation_model_map.get(self.pane.selected_annotation_id)
            if model is None or model.app_type != "freetext":
                return False
            if not event.isAutoRepeat():
                self.copy_to_clipboard()
            return True
        if event.matches(QKeySequence.StandardKey.Paste):
            mime = QApplication.clipboard().mimeData()
            if mime is None or not mime.hasFormat(FREETEXT_MIME):
                return False
            if not event.isAutoRepeat():
                self.paste_from_clipboard()
            return True
        return False

    def copy_to_clipboard(self):
        if not self.clipboard_available():
            return
        pane = self.pane
        document, session = pane.doc, pane.session
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        if not self.clipboard_available() or pane.doc is not document or pane.session is not session:
            return
        model = pane.annotation_model_map.get(pane.selected_annotation_id)
        if model is None or model.app_type != "freetext":
            return
        try:
            data = serialize_freetext(document, model.page_index, model.xref)
            mime = QMimeData()
            mime.setData(FREETEXT_MIME, data)
            mime.setText(model.text)
            QApplication.clipboard().setMimeData(mime)
            pane.statusBar().showMessage("FreeText copied. Use Ctrl+V in a PDF page to paste.", 10000)
        except Exception as exc:
            pane.show_error("Copy FreeText failed", exc)

    def page_at_scene_pos(self, pos):
        pane = self.pane
        if pane.view_mode == "continuous":
            return pane.annotation_controller.continuous_page_index_at_scene_pos(pos)
        return pane.page_index if pane.page_item.sceneBoundingRect().contains(pos) else None

    def paste_target(self):
        pane = self.pane
        view = pane.view
        local = view.viewport().mapFromGlobal(QCursor.pos())
        pos = view.mapToScene(local)
        page_index = self.page_at_scene_pos(pos) if view.viewport().rect().contains(local) else None
        centered = page_index is None
        if centered:
            visible = view.mapToScene(view.viewport().rect()).boundingRect()
            if pane.view_mode == "continuous":
                candidates = [(layout.page_index, visible.intersected(layout.scene_rect))
                              for layout in pane.continuous_page_layouts]
            else:
                candidates = [(pane.page_index, visible.intersected(pane.page_item.sceneBoundingRect()))]
            candidates = [(index, rect) for index, rect in candidates if not rect.isEmpty()]
            if not candidates:
                return None
            page_index, area = max(candidates, key=lambda item: item[1].width() * item[1].height())
            pos = area.center()
        point = (pane.annotation_controller.continuous_pdf_point_from_scene_point(page_index, pos)
                 if pane.view_mode == "continuous" else pane.canvas_controller.pdf_point_from_scene_point(pos))
        return page_index, point, centered

    def paste_from_clipboard(self):
        if not self.clipboard_available():
            return
        pane = self.pane
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(FREETEXT_MIME):
            return
        # Snapshot both payload and destination before any Props confirmation.
        data = bytes(mime.data(FREETEXT_MIME))
        target = self.paste_target()
        if target is None:
            return
        document, session, mode = pane.doc, pane.session, pane.view_mode
        if not pane.annotation_controller.confirm_pending_props_text():
            return
        if (not self.clipboard_available() or pane.doc is not document
                or pane.session is not session or pane.view_mode != mode):
            return
        page_index, point, centered = target
        try:
            pane.annotation_controller.clear_tool_interaction()
            xref, text = paste_freetext(document, page_index, data, point, centered=centered)
            pane.mark_dirty()
            pane.annotation_controller.record_add_undo("Paste FreeText", page_index, xref)
            if text_affects_anchor_data("", text):
                pane.mark_navigation_anchors_dirty()
            pane.update_freetext_snapshot_text(page_index, xref, text)
            if mode == "continuous":
                pane.annotation_controller.refresh_continuous_page_after_geometry_edit(page_index, xref)
            else:
                pane.refresh_annotation_overlay(preserve_selection=True)
                pane.select_annotation_by_xref(xref, render_page=False)
            pane.statusBar().showMessage("FreeText pasted. Use Save to persist.", 10000)
        except Exception as exc:
            pane.show_error("Paste FreeText failed", exc)

    def reset(self):
        if self.preview is not None:
            self.pane.canvas_controller.safe_remove_scene_item(self.preview)
        self.preview = None
        self.gesture = None

    def cancel(self):
        if self.preview is not None:
            self.pane.canvas_controller.safe_remove_scene_item(self.preview)
            self.preview = None
        if self.gesture is not None:
            self.gesture["cancelled"] = True
            self.pane.statusBar().showMessage("FreeText copy cancelled.")

    def current(self):
        g = self.gesture
        pane = self.pane
        return (g is not None and pane.reading_workspace.active is pane
                and pane.session is g["session"] and pane.doc is g["doc"]
                and pane.doc is not None and not pane.doc.is_closed
                and pane.view_mode == g["mode"] and pane.selected_annotation_id == g["id"])

    def begin(self, pos, modifiers):
        pane = self.pane
        if not modifiers & Qt.KeyboardModifier.ControlModifier or pane.doc is None:
            return False
        hit = pane.annotation_controller.annotation_hit_at_scene_pos(pos)
        model = pane.annotation_model_map.get(pane.selected_annotation_id)
        if model is None or model.app_type != "freetext" or hit is None or hit[0] != model.id:
            return False
        if pane.is_inline_freetext_editor_hit(pos):
            return False
        if not pane.annotation_controller.confirm_pending_props_text():
            return True
        model = pane.annotation_model_map.get(pane.selected_annotation_id)
        if model is None or model.app_type != "freetext":
            return True
        pane.annotation_controller.clear_tool_interaction()
        self.gesture = dict(session=pane.session, doc=pane.doc, mode=pane.view_mode,
                            id=model.id, xref=model.xref, page=model.page_index,
                            rect=fitz.Rect(model.rect), start=QPointF(pos), cancelled=False)
        pane.statusBar().showMessage("Ctrl+drag to copy FreeText; keep Ctrl pressed when releasing the mouse. Esc cancels.")
        return True

    def delta(self, pos):
        pane, g = self.pane, self.gesture
        delta = (pos - g["start"]) / pane.zoom
        source_page = pane.doc[g["page"]]
        rect, page = g["rect"], source_page.rect * source_page.derotation_matrix
        # Keep the complete copy inside its original page.
        dx = max(page.x0 - rect.x0, min(delta.x(), page.x1 - rect.x1))
        dy = max(page.y0 - rect.y0, min(delta.y(), page.y1 - rect.y1))
        return QPointF(dx, dy)

    def moved(self, pos):
        delta = self.delta(pos) * self.pane.zoom
        return abs(delta.x()) >= 3 or abs(delta.y()) >= 3

    def move(self, pos, modifiers):
        if self.gesture is None:
            return False
        if not self.current() or not modifiers & Qt.KeyboardModifier.ControlModifier:
            self.cancel()
        if self.gesture["cancelled"]:
            return True
        pane, g = self.pane, self.gesture
        try:
            if not self.moved(pos):
                if self.preview is not None:
                    self.preview.hide()
                return True
            if self.preview is None:
                page = pane.doc[g["page"]]
                annot = page.load_annot(g["xref"])
                pix = annot.get_pixmap(matrix=fitz.Matrix(pane.zoom, pane.zoom), alpha=True)
                image = QImage(pix.samples, pix.width, pix.height, pix.stride,
                               QImage.Format.Format_RGBA8888).copy()
                self.preview = QGraphicsPixmapItem(QPixmap.fromImage(image))
                self.preview.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                self.preview.setOpacity(0.8)
                self.preview.setZValue(10030)
                scene_rect = (pane.canvas_controller.continuous_scene_rect_for_pdf_rect(g["page"], g["rect"])
                              if pane.view_mode == "continuous" else pane.scene_rect(g["rect"]))
                self.preview.setTransform(QTransform.fromScale(scene_rect.width() / pix.width,
                                                               scene_rect.height() / pix.height))
                g["origin"] = scene_rect.topLeft()
                pane.scene.addItem(self.preview)
            self.preview.setPos(g["origin"] + self.delta(pos) * pane.zoom)
            self.preview.show()
        except Exception as exc:
            self.cancel()
            pane.show_error("Copy FreeText preview failed", exc)
        return True

    def finish(self, pos, modifiers):
        if self.gesture is None:
            return False
        pane, g = self.pane, self.gesture
        try:
            if (g["cancelled"] or not self.current()
                    or not modifiers & Qt.KeyboardModifier.ControlModifier or not self.moved(pos)):
                return True
            delta = self.delta(pos)
            rect = g["rect"] + (delta.x(), delta.y(), delta.x(), delta.y())
            self.reset()
            xref = copy_freetext(pane.doc, g["page"], g["xref"], rect)
            pane.annotation_controller.record_add_undo("Copy FreeText", g["page"], xref)
            pane.mark_dirty()
            if pane.view_mode == "continuous":
                pane.annotation_controller.refresh_continuous_page_after_geometry_edit(g["page"], xref)
            else:
                pane.refresh_annotation_overlay(preserve_selection=True)
                pane.select_annotation_by_xref(xref, render_page=False)
            pane.statusBar().showMessage("FreeText copied. Use Save to persist. 按下Ctrl 拖动可以复制")
        except Exception as exc:
            pane.show_error("Copy FreeText failed", exc)
        finally:
            self.reset()
        return True

    def key(self, event, pressed):
        if self.gesture is None:
            return False
        if ((pressed and event.key() == Qt.Key.Key_Escape)
                or (not pressed and event.key() == Qt.Key.Key_Control)):
            self.cancel()
            return True
        return False
