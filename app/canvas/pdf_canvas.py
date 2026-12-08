from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView


class PdfCanvasView(QGraphicsView):
    def __init__(self, owner=None) -> None:
        super().__init__()
        self.owner = owner
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setBackgroundBrush(Qt.GlobalColor.darkGray)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.boundary_turn_direction: str | None = None
        self.boundary_turn_count = 0
        self.middle_pan_active = False
        self.middle_pan_last_pos = None

    def resizeEvent(self, event) -> None:
        owner = getattr(self, "owner", None)
        workspace = getattr(owner, "reading_workspace", None) if owner is not None else None
        if workspace is None or not workspace.ready:
            super().resizeEvent(event)
            return
        session = owner.session
        anchor = dict(session.view_anchor) if session is not None and session.view_anchor else None
        with workspace.sync.hold():
            super().resizeEvent(event)
            if owner.doc is not None and anchor is not None:
                owner.canvas_controller.restore_view_mode_anchor(anchor)
                owner.save_active_session_state()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.owner is not None and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self.owner.zoom_in()
            elif event.angleDelta().y() < 0:
                self.owner.zoom_out()
            event.accept()
            return
        if (
            self.owner is not None
            and getattr(self.owner, "view_mode", "single") != "continuous"
            and self.handle_boundary_turn_intent(event.angleDelta().y())
        ):
            event.accept()
            return
        self.reset_boundary_turn_state()
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.owner is not None:
            if event.button() == Qt.MouseButton.BackButton:
                self.owner.go_back_view()
                event.accept()
                return
            if event.button() == Qt.MouseButton.ForwardButton:
                self.owner.go_forward_view()
                event.accept()
                return
        if event.button() == Qt.MouseButton.MiddleButton:
            self.middle_pan_active = True
            self.middle_pan_last_pos = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.middle_pan_active and self.middle_pan_last_pos is not None:
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            current_pos = event.position().toPoint()
            delta = current_pos - self.middle_pan_last_pos
            self.middle_pan_last_pos = current_pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton and self.middle_pan_active:
            self.middle_pan_active = False
            self.middle_pan_last_pos = None
            if self.owner is not None and not self.owner.body_text_controller.enabled:
                self.owner.annotation_controller.update_tool_cursor()
            else:
                self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        multi = getattr(getattr(self.owner, "annotation_controller", None), "multi", None)
        if multi is not None and multi.active:
            if event.key() == Qt.Key.Key_Escape:
                multi.clear()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) or (
                    event.modifiers() & Qt.KeyboardModifier.ControlModifier
                    and event.key() in (Qt.Key.Key_C, Qt.Key.Key_X, Qt.Key.Key_V)):
                event.accept()
                return
        if self.owner is not None and self.owner.annotation_controller.copy_drag.clipboard_key(event):
            event.accept()
            return
        if self.owner is not None and self.owner.annotation_controller.copy_drag.key(event, True):
            event.accept()
            return
        if self.owner is not None:
            if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                if event.key() == Qt.Key.Key_Left:
                    self.owner.go_back_view()
                    event.accept()
                    return
                if event.key() == Qt.Key.Key_Right:
                    self.owner.go_forward_view()
                    event.accept()
                    return
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if event.key() == Qt.Key.Key_PageUp:
                    self.reset_boundary_turn_state()
                    self.owner.jump_pages(-self.owner.page_jump_step)
                    event.accept()
                    return
                if event.key() == Qt.Key.Key_PageDown:
                    self.reset_boundary_turn_state()
                    self.owner.jump_pages(self.owner.page_jump_step)
                    event.accept()
                    return
            if getattr(self.owner, "view_mode", "single") == "continuous":
                self.reset_boundary_turn_state()
                super().keyPressEvent(event)
                return
            if event.key() == Qt.Key.Key_PageUp and self.is_at_top():
                self.handle_boundary_turn_intent(1)
                event.accept()
                return
            if event.key() == Qt.Key.Key_PageDown and self.is_at_bottom():
                self.handle_boundary_turn_intent(-1)
                event.accept()
                return
            if event.key() in {Qt.Key.Key_PageUp, Qt.Key.Key_PageDown}:
                self.reset_boundary_turn_state()
                super().keyPressEvent(event)
                if event.key() == Qt.Key.Key_PageUp and self.is_at_top():
                    self.register_boundary_turn_intent("up")
                elif event.key() == Qt.Key.Key_PageDown and self.is_at_bottom():
                    self.register_boundary_turn_intent("down")
                event.accept()
                return
            self.reset_boundary_turn_state()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self.owner is not None and self.owner.annotation_controller.copy_drag.key(event, False):
            event.accept()
            return
        super().keyReleaseEvent(event)

    def handle_boundary_turn_intent(self, delta_y: int) -> bool:
        if delta_y == 0:
            return False
        if delta_y > 0 and self.is_at_top():
            self.register_boundary_turn_intent("up")
            return True
        if delta_y < 0 and self.is_at_bottom():
            self.register_boundary_turn_intent("down")
            return True
        return False

    def register_boundary_turn_intent(self, direction: str) -> None:
        if self.boundary_turn_direction == direction:
            self.boundary_turn_count += 1
        else:
            self.boundary_turn_direction = direction
            self.boundary_turn_count = 1

        if self.owner is not None:
            self.owner.show_scroll_boundary_status(direction)

        if self.boundary_turn_count < 2:
            return

        self.reset_boundary_turn_state(clear_status=False)
        if direction == "up":
            self.owner.prev_page()
        elif direction == "down":
            self.owner.next_page()

    def reset_boundary_turn_state(self, clear_status: bool = True) -> None:
        self.boundary_turn_direction = None
        self.boundary_turn_count = 0
        if clear_status and self.owner is not None:
            self.owner.clear_scroll_boundary_status()

    def is_at_top(self) -> bool:
        vertical_scrollbar = self.verticalScrollBar()
        return vertical_scrollbar.value() <= vertical_scrollbar.minimum()

    def is_at_bottom(self) -> bool:
        vertical_scrollbar = self.verticalScrollBar()
        return vertical_scrollbar.value() >= vertical_scrollbar.maximum()


class AnnotationScene(QGraphicsScene):
    def __init__(self, owner) -> None:
        super().__init__(owner)
        self.owner = owner

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.RightButton
                and self.owner.annotation_controller.has_pdf_text_selection()):
            # Let contextMenuEvent act on the existing text selection, without
            # allowing QGraphicsScene to select an annotation underneath it.
            event.accept()
            return
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            controller = self.owner.annotation_controller
            hit = controller.annotation_hit_at_scene_pos(event.scenePos())
            if ((hit is None or hit[0] != self.owner.selected_annotation_id)
                    and not controller.confirm_pending_props_text()):
                event.accept()
                return
        body = self.owner.body_text_controller
        body.validate_context()
        if body.enabled:
            if event.button() == Qt.MouseButton.LeftButton:
                body.mouse_press(event.scenePos(), event.modifiers())
            event.accept()
            return
        if self.owner.annotation_controller.multi.press(event):
            event.accept()
            return
        if (event.button() == Qt.MouseButton.LeftButton
                and self.owner.annotation_controller.copy_drag.begin(event.scenePos(), event.modifiers())):
            event.accept()
            return
        if getattr(self.owner, "view_mode", "single") == "continuous":
            if self.owner.on_continuous_scene_mouse_press(event.scenePos(), event.button()):
                return
            super().mousePressEvent(event)
            return
        if self.owner.on_tool_mouse_press(event.scenePos(), event.button()):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self.owner.on_scene_mouse_press(event.scenePos()):
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.owner.annotation_controller.multi.active:
            event.accept()
            return
        if self.owner.annotation_controller.copy_drag.move(event.scenePos(), event.modifiers()):
            event.accept()
            return
        if self.owner.body_text_controller.enabled:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self.owner.body_text_controller.mouse_move(event.scenePos())
            event.accept()
            return
        if getattr(self.owner, "view_mode", "single") == "continuous":
            if event.buttons() & Qt.MouseButton.LeftButton and self.owner.on_continuous_scene_mouse_move(
                event.scenePos()
            ):
                return
            super().mouseMoveEvent(event)
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self.owner.on_continuous_scene_mouse_hover(event.scenePos())
            return
        if self.owner.on_tool_mouse_move(event.scenePos()):
            return
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.owner.on_scene_mouse_move(event.scenePos())
        else:
            self.owner.on_scene_mouse_hover(event.scenePos())

    def mouseReleaseEvent(self, event) -> None:
        if self.owner.annotation_controller.multi.active:
            event.accept()
            return
        if (event.button() == Qt.MouseButton.RightButton
                and self.owner.annotation_controller.has_pdf_text_selection()):
            event.accept()
            return
        if (event.button() == Qt.MouseButton.LeftButton
                and self.owner.annotation_controller.copy_drag.finish(event.scenePos(), event.modifiers())):
            event.accept()
            return
        if self.owner.body_text_controller.enabled:
            if event.button() == Qt.MouseButton.LeftButton:
                self.owner.body_text_controller.mouse_release(event.scenePos())
            event.accept()
            return
        if getattr(self.owner, "view_mode", "single") == "continuous":
            if event.button() == Qt.MouseButton.LeftButton and self.owner.on_continuous_scene_mouse_release(
                event.scenePos()
            ):
                return
            super().mouseReleaseEvent(event)
            return
        if self.owner.on_tool_mouse_release(event.scenePos()):
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.owner.on_scene_mouse_release(event.scenePos())

    def mouseDoubleClickEvent(self, event) -> None:
        if self.owner.annotation_controller.multi.active:
            event.accept()
            return
        if not self.owner.annotation_controller.confirm_pending_props_text():
            event.accept()
            return
        if self.owner.body_text_controller.enabled:
            if event.button() == Qt.MouseButton.LeftButton:
                self.owner.body_text_controller.select_at(event.scenePos(), event.modifiers())
            event.accept()
            return
        if getattr(self.owner, "view_mode", "single") == "continuous":
            if self.owner.is_inline_freetext_editor_hit(event.scenePos()):
                super().mouseDoubleClickEvent(event)
                return
            if event.button() == Qt.MouseButton.RightButton and self.owner.on_annotation_tool_blank_right_double_click(
                event.scenePos()
            ):
                return
            if event.button() == Qt.MouseButton.LeftButton and self.owner.on_continuous_scene_mouse_double_click(
                event.scenePos()
            ):
                return
            super().mouseDoubleClickEvent(event)
            return
        if self.owner.is_inline_freetext_editor_hit(event.scenePos()):
            super().mouseDoubleClickEvent(event)
            return
        if event.button() == Qt.MouseButton.RightButton and self.owner.on_annotation_tool_blank_right_double_click(
            event.scenePos()
        ):
            return
        if event.button() == Qt.MouseButton.LeftButton and self.owner.on_scene_mouse_double_click(event.scenePos()):
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        body = self.owner.body_text_controller
        body.validate_context()
        if body.enabled:
            body.context_menu(event.scenePos(), event.screenPos())
            event.accept()
            return
        if self.owner.annotation_controller.show_text_selection_context_menu(event.screenPos()):
            event.accept()
            return
        if getattr(self.owner, "view_mode", "single") == "continuous":
            if self.owner.is_inline_freetext_editor_hit(event.scenePos()):
                if self.owner.show_inline_freetext_context_menu(event.screenPos()):
                    return
            self.owner.clear_scene_drag_state()
            self.owner.show_annotation_context_menu(event.scenePos(), event.screenPos())
            return
        if self.owner.is_inline_freetext_editor_hit(event.scenePos()):
            if self.owner.show_inline_freetext_context_menu(event.screenPos()):
                return
        self.owner.clear_scene_drag_state()
        self.owner.show_annotation_context_menu(event.scenePos(), event.screenPos())
