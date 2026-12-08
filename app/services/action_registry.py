from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QAction

from app.controllers.freetext_ahk_controller import can_start_freetext_ahk, start_freetext_ahk
from app.controllers.segmented_shortcut_controller import start_segmented_shortcut


def can_auto_fit_freetext(window) -> bool:
    pane = window.reading_workspace.active
    if pane.doc is None or pane.doc.is_closed:
        return False
    model = pane.annotation_model_map.get(pane.selected_annotation_id)
    return bool(
        model is not None and model.is_supported and model.app_type == "freetext"
        and not pane.body_text_controller.enabled
        and not getattr(getattr(getattr(pane, "annotation_controller", None), "multi", None), "active", False)
        and not pane.inline_freetext_editor.is_active()
        and not window.index_management_controller.applying
        and not window.index_management_controller.preparing
        and window.reindex_thread is None
        and not window.bulk_annotation_controller.busy
        and not window.pdf_file_controller.busy
    )


def auto_fit_freetext(window) -> None:
    window.reading_workspace.active.annotation_controller.auto_fit_selected_freetext()


def auto_fit_freetext_one_line(window) -> None:
    window.reading_workspace.active.annotation_controller.auto_fit_selected_freetext(allow_left_expansion=True)


def can_edit_freetext(window) -> bool:
    pane = window.reading_workspace.active
    if (pane.doc is None or pane.doc.is_closed or pane.body_text_controller.enabled
            or getattr(getattr(getattr(pane, "annotation_controller", None), "multi", None), "active", False)
            or window.index_management_controller.applying or window.index_management_controller.preparing
            or window.reindex_thread is not None or window.bulk_annotation_controller.busy
            or window.pdf_file_controller.busy):
        return False
    if pane.inline_freetext_editor.is_active():
        # This action applies edits to existing annotations only, never a new draft.
        return pane.inline_freetext_edit_annotation_id is not None
    model = pane.annotation_model_map.get(pane.selected_annotation_id)
    return bool(model is not None and model.is_supported and model.app_type == "freetext")


def edit_freetext(window) -> None:
    window.reading_workspace.active.annotation_controller.toggle_selected_freetext_edit()


@dataclass(frozen=True)
class ActionDefinition:
    text: str
    settings_label: str
    default_shortcut: str
    attribute: str
    execute: Callable[[object], None]
    enabled: Callable[[object], bool]
    checkable: bool = False


ACTION_REGISTRY = {
    "toggle_sync_vertical": ActionDefinition(
        text="Sync Vertical Scrolling",
        settings_label="Sync Vertical Scrolling",
        default_shortcut="Ctrl+N",
        attribute="sync_vertical_action",
        execute=lambda window: window.reading_workspace.sync.set_enabled(window.sync_vertical_action.isChecked()),
        enabled=lambda window: window.reading_workspace.sync.available(),
        checkable=True,
    ),
    "freetext_edit_apply": ActionDefinition(
        text="FreeText Edit / Apply",
        settings_label="FreeText Edit / Apply",
        default_shortcut="F2",
        attribute="freetext_edit_apply_action",
        execute=edit_freetext,
        enabled=can_edit_freetext,
    ),
    "freetext_segmented_prefix": ActionDefinition(
        text="FreeText 分段快捷键",
        settings_label="分段快捷键：第一段",
        default_shortcut="Ctrl+B",
        attribute="freetext_segmented_prefix_action",
        execute=start_segmented_shortcut,
        enabled=can_start_freetext_ahk,
    ),
    "freetext_ahk_1": ActionDefinition(
        text="FreeText + AHK 1（试验）",
        settings_label="FreeText + AHK 1（试验）",
        default_shortcut="Ctrl+Alt+F1",
        attribute="freetext_ahk_1_action",
        execute=start_freetext_ahk,
        enabled=can_start_freetext_ahk,
    ),
    "freetext_auto_fit": ActionDefinition(
        text="Auto Fit",
        settings_label="FreeText Auto Fit",
        default_shortcut="Alt+A",
        attribute="freetext_auto_fit_action",
        execute=auto_fit_freetext,
        enabled=can_auto_fit_freetext,
    ),
    "freetext_auto_fit_one_line": ActionDefinition(
        text="Auto Fit into one line",
        settings_label="FreeText Auto Fit into one line",
        default_shortcut="",
        attribute="freetext_auto_fit_one_line_action",
        execute=auto_fit_freetext_one_line,
        enabled=can_auto_fit_freetext,
    ),
}


def execute_registered_action(window, key: str) -> None:
    definition = ACTION_REGISTRY[key]
    # Recheck at invocation, including when focus or the document changed after
    # the most recent action-state update.
    if definition.enabled(window):
        definition.execute(window)


def create_registered_actions(window) -> None:
    window.action_registry = {}
    for key, definition in ACTION_REGISTRY.items():
        action = QAction(definition.text, window)
        action.setObjectName(key)
        action.setCheckable(definition.checkable)
        if key in ("freetext_edit_apply", "toggle_sync_vertical"):
            action.setAutoRepeat(False)
        action.setEnabled(False)
        action.triggered.connect(
            lambda checked=False, action_key=key: execute_registered_action(window, action_key)
        )
        window.action_registry[key] = action
        setattr(window, definition.attribute, action)
        window.addAction(action)


def update_registered_action_states(window) -> None:
    for key, definition in ACTION_REGISTRY.items():
        window.action_registry[key].setEnabled(definition.enabled(window))
