"""Temporary, pane-local annotation multi-selection, separate from grouping data."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QMenu

from app.canvas.annotation_selection import AnnotationSelectionRenderer


class GroupSelection:
    def __init__(self, pane):
        self.pane = pane
        self.ids = []
        self.token = None

    @property
    def active(self):
        return len(self.ids) > 1

    def current_token(self):
        p = self.pane
        return id(p.doc), id(p.session), p.page_index, p.view_mode, p.zoom

    def models(self):
        return [self.pane.annotation_model_map[i] for i in self.ids if i in self.pane.annotation_model_map]

    def clear(self, restore=True):
        if not self.ids:
            return
        self.ids, self.token = [], None
        p = self.pane
        p.clear_selection_items()
        if restore and p.doc is not None and not p.doc.is_closed:
            model = p.annotation_model_map.get(p.selected_annotation_id)
            if model is not None:
                p.annotation_controller.draw_selection_for_model(model)
        p.update_actions()
        p.refresh_properties_panel()

    def validate(self):
        if self.ids and (self.token != self.current_token()
                         or self.pane.reading_workspace.active is not self.pane
                         or len(self.models()) != len(self.ids)):
            self.clear()

    def press(self, event):
        p = self.pane
        self.validate()
        if event.button() == Qt.MouseButton.RightButton:
            return self.active
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if (p.is_inline_freetext_editor_hit(event.scenePos()) or p.body_text_controller.enabled
                or p.inline_freetext_editor.is_active()):
            self.clear()
            return False
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.clear()
            return False
        controller = p.annotation_controller
        hit = controller.annotation_hit_at_scene_pos(event.scenePos())
        model = p.annotation_model_map.get(hit[0]) if hit else None
        root = p.annotation_model_map.get(p.selected_annotation_id)
        if not self.active and (root is None or root.app_type != "freetext" or model is None or model.id == root.id):
            return False  # Single FreeText Ctrl+drag still belongs to the copy controller.
        if model is None or not model.is_supported:
            return self.active
        if not controller.confirm_pending_props_text():
            return True
        if p.host_window.groups_controller.blocked():
            return True
        if (p.annotation_model_map.get(model.id) is not model
                or (not self.active and p.annotation_model_map.get(root.id) is not root)):
            return True  # Applying pending text may reload the document and its models.
        page = self.models()[0].page_index if self.active else root.page_index
        if model.page_index != page:
            p.statusBar().showMessage("多选验证版仅支持同一页的注释。", 5000)
            return True
        if not self.ids:
            controller.clear_tool_interaction()
            controller.clear_text_selection()
            self.ids = [root.id]
        if model.id in self.ids:
            self.ids.remove(model.id)
        else:
            self.ids.append(model.id)
        self.token = self.current_token()
        if not self.active:
            remaining = self.ids[0] if self.ids else None
            self.clear(False)
            controller.select_annotation(remaining)
        else:
            if p.selected_annotation_id not in self.ids:
                p.selected_annotation_id = self.ids[0]
            self.draw()
            p.update_actions()
            p.refresh_properties_panel()
        return True

    def draw(self):
        p = self.pane
        p.clear_selection_items()
        for model in self.models():
            offset = QPointF(0, 0)
            if p.view_mode == "continuous":
                layout = p.canvas_controller.continuous_layout_for_page(model.page_index)
                if layout is None:
                    continue
                offset = layout.scene_rect.topLeft()
            renderer = AnnotationSelectionRenderer(p.scene, p.zoom, scene_offset=offset, read_only=True)
            p.selection_items.extend(renderer.draw(model))

    def menu(self, screen_pos):
        menu = QMenu(self.pane)
        create = menu.addAction("Create Group")
        host = self.pane.host_window
        create.setEnabled(host.groups_controller.can_create())
        if menu.exec(screen_pos) == create:
            host.groups_controller.create()
