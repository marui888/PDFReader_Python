from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence


DEFAULT_SEGMENTED_KEYS = dict(zip((str(i) for i in range(1, 11)), "1234567890"))
DEFAULT_SEGMENTED_KEYS["11"] = "`"
LEGACY_SEGMENTED_KEYS = dict(zip((str(i) for i in range(1, 11)), "QWERTASDFG"))


def segmented_action_label(slot: str) -> str:
    key = segmented_capslock_key(slot)
    return f"FreeText + CapsLock+{key}" if key is not None else "新建 FreeText，等待输入"


def segmented_capslock_key(slot: str) -> str | None:
    if slot == "11":
        return "`"
    return slot if slot in {str(i) for i in range(1, 8)} else None


def normalize_segmented_keys(value) -> dict[str, str]:
    result = dict(DEFAULT_SEGMENTED_KEYS)
    if isinstance(value, Mapping):
        for slot in result:
            if slot in value:
                text = str(value[slot] or "").strip()
                result[slot] = QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText) if text else ""
    # Migrate only the complete old default set; preserve custom/disabled bindings.
    if {slot: result[slot] for slot in LEGACY_SEGMENTED_KEYS} == LEGACY_SEGMENTED_KEYS:
        return {**DEFAULT_SEGMENTED_KEYS, "11": result["11"]}
    return result


def valid_segmented_key(text: str) -> bool:
    if not text:
        return True
    sequence = QKeySequence(text)
    if sequence.count() != 1:
        return False
    return sequence[0].key() not in {
        Qt.Key.Key_unknown, Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Delete,
        Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
        Qt.Key.Key_Tab, Qt.Key.Key_Backtab,
    }


def segmented_key_conflicts(keys: Mapping[str, str]) -> set[str]:
    seen, conflicts = {}, set()
    for slot, text in keys.items():
        if not text:
            continue
        normalized = text.casefold()
        if normalized in seen:
            conflicts.update((seen[normalized], slot))
        seen[normalized] = slot
    return conflicts


def clamp_segmented_wait(value) -> float:
    try:
        result = float(value)
        return max(0.5, min(30.0, result)) if isfinite(result) else 2.0
    except (ValueError, TypeError):
        return 2.0
