from __future__ import annotations
from app.services.save_performance import save_stage

from app.main_window import dialogs as main_window_dialogs
from app.main_window import docks as main_window_docks
from app.anchors import (
    add_serial_prefix,
    is_anchor_text,
    remove_serial_prefix,
    resolve_anchor_reference,
    scan_document_anchor_data,
    serial_number,
)


class NavigationController:
    def __init__(self, window) -> None:
        self.window = window

    def show_navigation(self) -> None:
        window = self.window
        main_window_docks.show_navigation(window)
        self.refresh_navigation()

    def refresh_navigation(self) -> None:
        window = self.window
        if window.navigation_widget is None:
            return
        window.navigation_widget.set_anchoring_enabled(getattr(window, "enable_anchoring", False))
        if window.doc is None:
            window.navigation_widget.clear_bookmarks()
            window.navigation_widget.clear_anchors()
            window.navigation_widget.set_anchor_page_basis(window.anchor_page_basis)
            window.navigation_widget.set_anchor_insert_enabled(False)
            window.navigation_anchor_doc_id = None
            window.navigation_anchor_dirty = True
            window.navigation_widget.set_anchor_dirty(False)
            return
        try:
            with save_stage("navigation_bookmarks"):
                window.navigation_widget.set_bookmarks(window.doc.get_toc(simple=True))
            window.navigation_widget.set_anchor_page_basis(window.anchor_page_basis)
            if not getattr(window, "enable_anchoring", False):
                window.navigation_anchor_doc_id = None
                window.navigation_anchor_dirty = False
                return
            doc_id = id(window.doc)
            anchor_data = window.state.navigation.anchor_cache.get(doc_id)
            manual_refresh_required = (
                bool(getattr(window, "navigation_anchor_manual_refresh_required", False))
                and getattr(window, "navigation_anchor_manual_refresh_doc_id", None) == doc_id
            )
            if manual_refresh_required and anchor_data is None:
                window.navigation_anchor_dirty = True
                window.navigation_widget.clear_anchors()
                window.navigation_widget.set_anchor_dirty(True)
                window.navigation_widget.set_anchor_insert_enabled(self.can_insert_anchor_reference())
                return
            if anchor_data is None:
                with save_stage("navigation_anchor_scan", pages=len(window.doc)):
                    anchor_data = scan_document_anchor_data(window.doc, window.anchor_page_basis)
                window.state.navigation.anchor_cache[doc_id] = anchor_data
                window.log_debug(
                    f"Navigation anchors scanned: file={window.pdf_path} anchors={len(anchor_data.anchors)}"
                )
                window.navigation_anchor_dirty = False
                window.navigation_anchor_manual_refresh_required = False
                window.navigation_anchor_manual_refresh_doc_id = None
            # A cached list is stale only after a real anchor/reference edit in
            # this document. Render/save invalidation alone is not a user edit.
            window.navigation_anchor_dirty = manual_refresh_required
            if window.navigation_anchor_doc_id != doc_id:
                with save_stage("navigation_anchor_ui", anchors=len(anchor_data.anchors)):
                    window.navigation_widget.set_anchors(anchor_data.anchors, anchor_data.references_by_anchor)
                window.navigation_anchor_doc_id = doc_id
            window.navigation_widget.set_anchor_dirty(window.navigation_anchor_dirty)
            window.navigation_widget.set_anchor_insert_enabled(self.can_insert_anchor_reference())
        except Exception as exc:
            window.navigation_widget.clear_bookmarks()
            window.navigation_widget.clear_anchors()
            window.navigation_anchor_doc_id = None
            window.navigation_anchor_dirty = True
            window.navigation_widget.set_anchor_dirty(False)
            window.log_debug(f"Refresh navigation failed: {exc}")

    def refresh_navigation_anchors(self) -> None:
        window = self.window
        if not getattr(window, "enable_anchoring", False) or window.doc is None:
            return
        doc_id = id(window.doc)
        window.state.navigation.anchor_cache.pop(doc_id, None)
        window.navigation_anchor_doc_id = None
        anchor_data = scan_document_anchor_data(window.doc, window.anchor_page_basis)
        window.state.navigation.anchor_cache[doc_id] = anchor_data
        window.navigation_widget.set_anchors(anchor_data.anchors, anchor_data.references_by_anchor)
        window.navigation_anchor_doc_id = doc_id
        window.navigation_anchor_dirty = False
        window.navigation_anchor_manual_refresh_required = False
        window.navigation_anchor_manual_refresh_doc_id = None
        window.navigation_widget.set_anchor_dirty(False)
        window.navigation_widget.set_anchor_insert_enabled(self.can_insert_anchor_reference())
        window.log_debug(f"Navigation anchors refreshed: file={window.pdf_path} anchors={len(anchor_data.anchors)}")
        label = "Book page" if window.anchor_page_basis == "book" else "Physical page"
        window.statusBar().showMessage(f"Anchors refreshed: {label} basis.", 1000)

    def go_to_bookmark(self, page_index: int) -> None:
        window = self.window
        if window.doc is None:
            return
        target_index = max(0, min(int(page_index), len(window.doc) - 1))
        if target_index == window.page_index:
            return
        if not window.annotation_controller.confirm_pending_props_text():
            return
        window.record_view_location_before_navigation()
        window.page_index = target_index
        window.annotation_controller.clear_tool_interaction()
        if window.view_mode == "continuous":
            window.scroll_continuous_to_page(target_index)
            window.update_current_recent_page()
            window.save_active_session_state()
            return
        window.render_page()
        window.defer_scroll_to_page_top_left()
        window.update_current_recent_page()
        window.save_active_session_state()

    def go_to_anchor_reference_source(self, page_index: int, xref: int) -> None:
        self.go_to_anchor(page_index, xref)

    def go_to_anchor(self, page_index: int, xref: int) -> None:
        window = self.window
        if not getattr(window, "enable_anchoring", False) or window.doc is None:
            return
        if not window.annotation_controller.confirm_pending_props_text():
            return
        target_index = max(0, min(int(page_index), len(window.doc) - 1))
        window.record_view_location_before_navigation()
        window.page_index = target_index
        window.annotation_controller.clear_tool_interaction()
        if window.view_mode == "continuous":
            found = window.scroll_continuous_to_xref(target_index, int(xref))
            window.update_current_recent_page()
            window.save_active_session_state()
            if found:
                window.statusBar().showMessage(f"Jumped to anchor on page {window.page_index + 1}.")
            else:
                window.statusBar().showMessage(
                    f"Anchor page opened, but annotation xref={xref} was not found."
                )
            return
        window.render_page()
        selected = window.select_annotation_by_xref(int(xref), render_page=False)
        if not selected:
            window.defer_scroll_to_page_top_left()
        window.update_current_recent_page()
        window.save_active_session_state()

    def can_insert_anchor_reference(self) -> bool:
        if not getattr(self.window, "enable_anchoring", False):
            return False
        model = self.selected_freetext_model()
        return model is not None

    def insert_anchor_reference(self, reference: str) -> None:
        window = self.window
        if not getattr(window, "enable_anchoring", False):
            return
        if getattr(window, "view_mode", "single") == "continuous":
            main_window_dialogs.show_information(window, "Insert Ref", "Switch to Single Page to edit annotations.")
            return
        if not self.can_insert_anchor_reference():
            main_window_dialogs.show_information(window, "Insert Ref", "Select a FreeText annotation first.")
            return
        inserted = False
        if window.properties_page is not None:
            inserted = window.properties_page.insert_text_into_freetext_editor(reference)
        if not inserted:
            window.show_annotation_properties()
            if window.properties_page is not None:
                inserted = window.properties_page.insert_text_into_freetext_editor(reference)
        if not inserted:
            main_window_dialogs.show_information(window, "Insert Ref", "FreeText properties editor is not available.")

    def selected_freetext_model(self):
        window = self.window
        if window.selected_annotation_id is None:
            return None
        model = window.annotation_model_map.get(window.selected_annotation_id)
        if model is None or model.app_type != "freetext":
            return None
        return model

    def add_serial_number_to_selected_freetext(self) -> None:
        if not getattr(self.window, "enable_anchoring", False):
            return
        model = self.selected_freetext_model()
        if model is None:
            main_window_dialogs.show_information(self.window, "Add Serial Number", "Select a FreeText annotation first.")
            return
        if is_anchor_text(model.text):
            return

        number = self.next_serial_number_for_page(model.page_index)
        text = add_serial_prefix(model.text, number)
        self.update_selected_freetext_text(model, text, "Added serial number")

    def remove_serial_number_from_selected_freetext(self) -> None:
        if not getattr(self.window, "enable_anchoring", False):
            return
        model = self.selected_freetext_model()
        if model is None:
            main_window_dialogs.show_information(self.window, "Remove Serial Number", "Select a FreeText annotation first.")
            return
        if not is_anchor_text(model.text):
            return

        text = remove_serial_prefix(model.text)
        if not text.strip():
            main_window_dialogs.show_warning(self.window, "Remove Serial Number", "FreeText annotation text cannot be empty.")
            return
        self.update_selected_freetext_text(model, text, "Removed serial number")

    def next_serial_number_for_current_page(self) -> int:
        return self.next_serial_number_for_page(self.window.page_index)

    def next_serial_number_for_page(self, page_index: int) -> int:
        window = self.window
        if getattr(window, "view_mode", "single") == "continuous":
            models = window.canvas_controller.continuous_load_page_annotations(page_index)
        elif page_index == window.page_index:
            models = window.current_annotations
        else:
            models = window.load_page_annotations(page_index)
        used = {
            value
            for value in (
                serial_number(model.text)
                for model in models
                if model.app_type == "freetext"
            )
            if value is not None
        }
        for number in range(1, 21):
            if number not in used:
                return number
        return max(used, default=20) + 1

    def update_selected_freetext_text(self, model, text: str, status: str) -> None:
        window = self.window
        try:
            window.update_freetext_annotation(
                model,
                text,
                int(round(model.font_size or window.document_freetext_font_size)),
                model.color or (1, 0, 0),
            )
            window.mark_dirty()
            if getattr(window, "view_mode", "single") == "continuous":
                window.annotation_controller.refresh_continuous_page_after_geometry_edit(model.page_index, model.xref)
            else:
                window.render_page(preserve_selection=True, keep_view_position=True)
            window.statusBar().showMessage(f"{status} xref={model.xref}. Use Save to persist.")
        except Exception as exc:
            if getattr(window, "view_mode", "single") == "continuous":
                window.annotation_controller.refresh_continuous_page_after_geometry_edit(model.page_index, model.xref)
            else:
                window.render_page(preserve_selection=True, keep_view_position=True)
            window.show_error(f"{status} failed", exc)

    def go_to_anchor_reference_by_name(self, reference: str) -> None:
        window = self.window
        if not getattr(window, "enable_anchoring", False) or window.doc is None:
            return
        result = resolve_anchor_reference(window.doc, reference, window.anchor_page_basis)
        if result is not None:
            if result.fallback_used:
                label = "Book page" if result.matched_basis == "book" else "Physical page"
                window.statusBar().showMessage(f"Switched to {label} basis.", 1000)
                window.log_debug(f"Anchor ref fallback: {reference} -> {result.anchor.reference}")
            self.go_to_anchor(result.anchor.page_index, result.anchor.xref)
            return
        main_window_dialogs.show_warning(window, "Go to Ref", f"Anchor not found: {reference}")

    def anchoring_setting_changed(self) -> None:
        host = getattr(self.window, "host_window", self.window)
        for pane in host.reading_workspace.panes:
            pane.state.navigation.anchor_cache.clear()
            pane.navigation_anchor_doc_id = None
            pane.navigation_anchor_dirty = False
            pane.navigation_anchor_manual_refresh_required = False
            pane.navigation_anchor_manual_refresh_doc_id = None
        self.refresh_navigation()
