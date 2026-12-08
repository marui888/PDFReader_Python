from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence

from app.models.annotation_model import QUICK_HIGHLIGHT_COLORS
from app.services.action_registry import ACTION_REGISTRY


DEFAULT_SHORTCUTS: dict[str, str] = {
    "highlight_color_1": "Alt+Shift+A",
    "highlight_color_2": "Alt+Shift+S",
    "highlight_color_3": "Alt+Shift+D",
    "highlight_color_4": "Alt+Shift+F",
    "highlight_color_5": "Alt+Shift+Q",
    "highlight_color_6": "Alt+Shift+W",
    "highlight_color_7": "Alt+Shift+E",
    "highlight_color_8": "Alt+Shift+R",
    "tool_square": "Alt+G",
    "tool_arrow": "Alt+R",
    "tool_highlight": "Alt+S",
    "tool_freetext": "Alt+O",
    "tool_text": "Alt+T",
    **{key: definition.default_shortcut for key, definition in ACTION_REGISTRY.items()},
    "zoom_in": "Ctrl+=",
    "zoom_out": "Ctrl+-",
    "toggle_continuous_view": "Alt+V",
    "close_pdf": "Ctrl+W",
    "save_incremental": "Ctrl+S",
}


SHORTCUT_LABELS: dict[str, str] = {
    "highlight_color_1": "Highlight Color 1",
    "highlight_color_2": "Highlight Color 2",
    "highlight_color_3": "Highlight Color 3",
    "highlight_color_4": "Highlight Color 4",
    "highlight_color_5": "Highlight Color 5",
    "highlight_color_6": "Highlight Color 6",
    "highlight_color_7": "Highlight Color 7",
    "highlight_color_8": "Highlight Color 8",
    "tool_square": "Square Mode",
    "tool_arrow": "Arrow Mode",
    "tool_highlight": "Highlight Mode",
    "tool_freetext": "FreeText Mode",
    "tool_text": "Text Mode",
    **{key: definition.settings_label for key, definition in ACTION_REGISTRY.items()},
    "zoom_in": "Zoom +",
    "zoom_out": "Zoom -",
    "toggle_continuous_view": "Continuous View",
    "close_pdf": "Close Current PDF",
    "save_incremental": "Save Incremental",
}


def normalized_shortcut(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    return QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText)


def merged_shortcuts(value: Mapping[str, object] | None) -> dict[str, str]:
    shortcuts = dict(DEFAULT_SHORTCUTS)
    if not isinstance(value, Mapping):
        return shortcuts

    for key in DEFAULT_SHORTCUTS:
        if key in value:
            shortcuts[key] = normalized_shortcut(value[key])
    return shortcuts


def find_shortcut_conflicts(shortcuts: Mapping[str, object]) -> list[tuple[str, str, str]]:
    seen: dict[str, str] = {}
    conflicts: list[tuple[str, str, str]] = []
    for key in DEFAULT_SHORTCUTS:
        shortcut_text = normalized_shortcut(shortcuts.get(key, ""))
        if not shortcut_text:
            continue
        normalized_key = shortcut_text.lower()
        if normalized_key in seen:
            conflicts.append((shortcut_text, seen[normalized_key], key))
            continue
        seen[normalized_key] = key
    prefix = normalized_shortcut(shortcuts.get("freetext_segmented_prefix", ""))
    if prefix:
        for key, value in shortcuts.items():
            text = normalized_shortcut(value)
            if key != "freetext_segmented_prefix" and text and text.casefold() != prefix.casefold():
                if (QKeySequence(prefix).matches(QKeySequence(text)) == QKeySequence.SequenceMatch.PartialMatch
                        or QKeySequence(text).matches(QKeySequence(prefix)) == QKeySequence.SequenceMatch.PartialMatch):
                    conflicts.append((prefix, "freetext_segmented_prefix", key))
    return conflicts


def apply_shortcuts(window) -> None:
    # Install first so the segmented-shortcut filter keeps priority.
    if getattr(window, "alt_shortcut_controller", None) is None:
        from app.controllers.alt_shortcut_controller import AltShortcutController

        window.alt_shortcut_controller = AltShortcutController(window)
    segmented = getattr(window, "segmented_shortcut_controller", None)
    if segmented is None:
        from app.controllers.segmented_shortcut_controller import SegmentedShortcutController

        window.segmented_shortcut_controller = SegmentedShortcutController(window)
    else:
        segmented.cancel()
    shortcuts = merged_shortcuts(getattr(window, "shortcuts", {}))
    window.shortcuts = shortcuts

    for shortcut in getattr(window, "shortcut_objects", []):
        shortcut.setEnabled(False)
        window.removeAction(shortcut)
        shortcut.deleteLater()
    window.shortcut_objects = []

    set_action_shortcut(window.add_rectangle_action, shortcuts["tool_square"])
    set_action_shortcut(window.add_arrow_action, shortcuts["tool_arrow"])
    set_action_shortcut(window.add_highlight_action, shortcuts["tool_highlight"])
    set_action_shortcut(window.add_typewriter_action, shortcuts["tool_freetext"])
    set_action_shortcut(window.text_mode_action, shortcuts["tool_text"])
    set_action_shortcut(window.zoom_in_action, shortcuts["zoom_in"])
    set_action_shortcut(window.zoom_out_action, shortcuts["zoom_out"])
    set_action_shortcut(window.continuous_view_action, shortcuts["toggle_continuous_view"])
    set_action_shortcut(window.close_action, shortcuts["close_pdf"])
    set_action_shortcut(window.save_incremental_action, shortcuts["save_incremental"])
    for key in ACTION_REGISTRY:
        set_action_shortcut(window.action_registry[key], shortcuts[key])
    refresh_action_tooltips(window, shortcuts)

    for index, color in enumerate(QUICK_HIGHLIGHT_COLORS.values(), start=1):
        shortcut_text = shortcuts.get(f"highlight_color_{index}", "")
        if not shortcut_text:
            continue
        shortcut = QAction(f"Highlight Color {index}", window)
        shortcut.setShortcut(QKeySequence(shortcut_text))
        shortcut.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        rgb_color = tuple(color[:3])
        shortcut.triggered.connect(
            lambda checked=False, selected_color=rgb_color: window.apply_quick_highlight_color(selected_color)
        )
        window.addAction(shortcut)
        window.shortcut_objects.append(shortcut)

    window.alt_shortcut_controller.actions = [
        window.add_rectangle_action, window.add_arrow_action, window.add_highlight_action,
        window.add_typewriter_action, window.text_mode_action, window.zoom_in_action,
        window.zoom_out_action, window.continuous_view_action, window.close_action,
        window.save_incremental_action, *window.action_registry.values(), *window.shortcut_objects,
    ]


def set_action_shortcut(action, shortcut_text: str) -> None:
    action.setShortcut(QKeySequence(shortcut_text) if shortcut_text else QKeySequence())
    action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)


def refresh_action_tooltips(window, shortcuts: Mapping[str, str]) -> None:
    set_action_tooltip(window.text_mode_action, "Text", shortcuts.get("tool_text", ""))
    set_action_tooltip(window.add_typewriter_action, "FreeText", shortcuts.get("tool_freetext", ""))
    set_action_tooltip(window.add_rectangle_action, "Square", shortcuts.get("tool_square", ""))
    set_action_tooltip(window.add_highlight_action, "Highlight", shortcuts.get("tool_highlight", ""))
    set_action_tooltip(window.add_arrow_action, "Arrow", shortcuts.get("tool_arrow", ""))
    set_action_tooltip(window.zoom_in_action, "Zoom +", shortcuts.get("zoom_in", ""))
    set_action_tooltip(window.zoom_out_action, "Zoom -", shortcuts.get("zoom_out", ""))
    set_action_tooltip(window.continuous_view_action, "Continuous", shortcuts.get("toggle_continuous_view", ""))
    set_action_tooltip(window.close_action, "Close", shortcuts.get("close_pdf", ""))
    set_action_tooltip(window.save_incremental_action, "Save Incremental", shortcuts.get("save_incremental", ""))
    for key, definition in ACTION_REGISTRY.items():
        set_action_tooltip(window.action_registry[key], definition.settings_label, shortcuts.get(key, ""))
    for action in (window.undo_action_qt, window.delete_annotation_action):
        set_action_tooltip(action, action.text(), action.shortcut().toString(QKeySequence.SequenceFormat.NativeText))
    for index, ((name, _color), (button, _button_color)) in enumerate(
        zip(QUICK_HIGHLIGHT_COLORS.items(), window.quick_highlight_color_buttons), start=1
    ):
        shortcut_text = shortcuts.get(f"highlight_color_{index}", "")
        set_highlight_color_tooltip(button, name, shortcut_text, bool(button.property("highlight_is_default")))


def set_highlight_color_tooltip(button, name: str, shortcut_text: str, is_default: bool) -> None:
    button.setProperty("highlight_shortcut", shortcut_text)
    button.setProperty("highlight_is_default", is_default)
    title = f"{name} ({shortcut_text})" if shortcut_text else name
    if is_default:
        title += "（当前默认颜色）"
    button.setToolTip(
        f"{title}\n"
        "单击：设置默认高亮颜色，并修改选中的高亮注释。\n"
        "有文字选区时：使用此颜色创建高亮，并保持当前工具模式。"
    )
    button.setStatusTip(title)


def set_action_tooltip(action, label: str, shortcut_text: str) -> None:
    tooltip = f"{label} ({shortcut_text})" if shortcut_text else label
    action.setToolTip(tooltip)
    action.setStatusTip(tooltip)
