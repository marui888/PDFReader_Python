import json
from dataclasses import dataclass, field
from pathlib import Path

from app.services.shortcuts import merged_shortcuts
from app.services.ui_contrast import clamp_contrast
from app.services.search_term_history import normalize_search_terms
from app.services.segmented_shortcuts import clamp_segmented_wait, normalize_segmented_keys
from app.services.global_hotkey import DEFAULT_ACTIVATE_SHORTCUT
from app.services.document_font_size import valid_document_font_size


@dataclass
class AppSettings:
    use_foxit_freetext: bool = False
    use_popup_freetext_input: bool = False
    use_graphics_freetext_editor: bool = True
    freetext_font_size_min: int = 4
    freetext_font_size_max: int = 20
    default_freetext_font_size: int = 7
    default_highlight_color: tuple[float, float, float] = (1, 1, 0)
    default_highlight_opacity: float = 0.45
    extract_highlight_text_on_reindex: bool = False
    quick_audit_detailed: bool = False
    qpdf_bin_dir: str = r"D:\tools\qpdf-12.3.2-msvc64\bin"
    save_incremental_safety_default: bool = True
    confirm_before_save_incrementally: bool = False
    anchor_page_basis: str = "physical"
    enable_anchoring: bool = False
    search_page_size: int = 500
    page_jump_step: int = 5
    ui_contrast: int = 35
    recent_files: list[dict] = field(default_factory=list)
    recent_directories: list[str] = field(default_factory=list)
    move_to_path_list: str = ""
    recent_search_rule_files: list[str] = field(default_factory=list)
    recent_index_sources: list[dict] = field(default_factory=list)
    recent_search_terms: list[str] = field(default_factory=list)
    shortcuts: dict[str, str] = field(default_factory=lambda: merged_shortcuts({}))
    segmented_shortcut_keys: dict[str, str] = field(default_factory=lambda: normalize_segmented_keys({}))
    segmented_shortcut_wait_sec: float = 2.0
    global_activate_shortcut: str = DEFAULT_ACTIVATE_SHORTCUT


def settings_path(base_file: str | Path) -> Path:
    return Path(base_file).with_name("PDFReaderSetting.json")


def load_settings(path: Path, max_recent_files: int = 20) -> AppSettings:
    settings = AppSettings()
    if not path.exists():
        return settings

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return settings

    settings.use_foxit_freetext = bool(data.get("use_foxit_freetext", settings.use_foxit_freetext))
    settings.use_popup_freetext_input = bool(
        data.get("use_popup_freetext_input", settings.use_popup_freetext_input)
    )
    settings.use_graphics_freetext_editor = bool(
        data.get("use_graphics_freetext_editor", settings.use_graphics_freetext_editor)
    )
    settings.extract_highlight_text_on_reindex = bool(
        data.get("extract_highlight_text_on_reindex", settings.extract_highlight_text_on_reindex)
    )
    settings.quick_audit_detailed = bool(data.get("quick_audit_detailed", settings.quick_audit_detailed))
    settings.qpdf_bin_dir = str(data.get("qpdf_bin_dir", settings.qpdf_bin_dir))
    settings.save_incremental_safety_default = bool(
        data.get("save_incremental_safety_default", settings.save_incremental_safety_default)
    )
    settings.confirm_before_save_incrementally = bool(
        data.get("confirm_before_save_incrementally", settings.confirm_before_save_incrementally)
    )
    settings.enable_anchoring = bool(data.get("enable_anchoring", settings.enable_anchoring))
    anchor_page_basis = str(data.get("anchor_page_basis", settings.anchor_page_basis))
    if anchor_page_basis in {"physical", "book"}:
        settings.anchor_page_basis = anchor_page_basis
    settings.recent_files = normalize_recent_files(data.get("recent_files", []), max_recent_files)
    settings.move_to_path_list = str(data.get("MoveToPathList", "") or "")
    settings.recent_directories = normalize_recent_paths(
        data.get("recent_directories", [str(Path(record["path"]).parent) for record in settings.recent_files]),
        30,
    )
    settings.recent_search_terms = normalize_search_terms(data.get("recent_search_terms", []))
    index_sources = data.get("recent_index_sources", [])
    if isinstance(index_sources, list):
        settings.recent_index_sources = [
            {"path": str(item["path"]), "kind": item["kind"], "recursive": bool(item.get("recursive", True))}
            for item in index_sources if isinstance(item, dict) and item.get("path")
            and item.get("kind") in {"file", "folder"}
        ][:30]
    settings.recent_search_rule_files = normalize_recent_paths(
        data.get("recent_search_rule_files", []),
        max_recent_files,
    )
    settings.shortcuts = merged_shortcuts(data.get("shortcuts", {}))
    global_shortcut = data.get("global_activate_shortcut", DEFAULT_ACTIVATE_SHORTCUT)
    settings.global_activate_shortcut = global_shortcut if isinstance(global_shortcut, str) else DEFAULT_ACTIVATE_SHORTCUT
    settings.segmented_shortcut_keys = normalize_segmented_keys(data.get("segmented_shortcut_keys", {}))
    settings.segmented_shortcut_wait_sec = clamp_segmented_wait(data.get("segmented_shortcut_wait_sec", 2))

    color = data.get("default_highlight_color")
    if isinstance(color, list) and len(color) >= 3:
        try:
            settings.default_highlight_color = tuple(max(0.0, min(1.0, float(value))) for value in color[:3])
        except (TypeError, ValueError):
            pass

    try:
        settings.freetext_font_size_min = max(
            1, int(data.get("freetext_font_size_min", settings.freetext_font_size_min))
        )
        settings.freetext_font_size_max = max(
            settings.freetext_font_size_min,
            int(data.get("freetext_font_size_max", settings.freetext_font_size_max)),
        )
        font_size = int(data.get("default_freetext_font_size", settings.default_freetext_font_size))
        settings.default_freetext_font_size = clamp_font_size(
            font_size, settings.freetext_font_size_min, settings.freetext_font_size_max
        )
        opacity = float(data.get("default_highlight_opacity", settings.default_highlight_opacity))
        settings.default_highlight_opacity = max(0.05, min(1.0, opacity))
        settings.search_page_size = max(1, min(10000, int(data.get("search_page_size", settings.search_page_size))))
        settings.page_jump_step = max(1, min(100, int(data.get("page_jump_step", settings.page_jump_step))))
        settings.ui_contrast = clamp_contrast(int(data.get("ui_contrast", settings.ui_contrast)))
    except (TypeError, ValueError):
        pass

    return settings


def save_settings(path: Path, settings: AppSettings) -> None:
    data = {
        "default_freetext_font_size": settings.default_freetext_font_size,
        "default_highlight_color": list(settings.default_highlight_color),
        "default_highlight_opacity": settings.default_highlight_opacity,
        "extract_highlight_text_on_reindex": settings.extract_highlight_text_on_reindex,
        "freetext_font_size_min": settings.freetext_font_size_min,
        "freetext_font_size_max": settings.freetext_font_size_max,
        "quick_audit_detailed": settings.quick_audit_detailed,
        "qpdf_bin_dir": settings.qpdf_bin_dir,
        "recent_files": settings.recent_files,
        "recent_directories": normalize_recent_paths(settings.recent_directories, 30),
        "MoveToPathList": settings.move_to_path_list,
        "recent_search_rule_files": settings.recent_search_rule_files,
        "recent_index_sources": settings.recent_index_sources,
        "recent_search_terms": normalize_search_terms(settings.recent_search_terms),
        "save_incremental_safety_default": settings.save_incremental_safety_default,
        "confirm_before_save_incrementally": settings.confirm_before_save_incrementally,
        "anchor_page_basis": settings.anchor_page_basis,
        "enable_anchoring": settings.enable_anchoring,
        "search_page_size": settings.search_page_size,
        "page_jump_step": settings.page_jump_step,
        "ui_contrast": settings.ui_contrast,
        "shortcuts": dict(settings.shortcuts),
        "global_activate_shortcut": settings.global_activate_shortcut,
        "segmented_shortcut_keys": normalize_segmented_keys(settings.segmented_shortcut_keys),
        "segmented_shortcut_wait_sec": clamp_segmented_wait(settings.segmented_shortcut_wait_sec),
        "use_foxit_freetext": settings.use_foxit_freetext,
        "use_graphics_freetext_editor": settings.use_graphics_freetext_editor,
        "use_popup_freetext_input": settings.use_popup_freetext_input,
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def normalize_recent_files(value, max_recent_files: int) -> list[dict]:
    if not isinstance(value, list):
        return []

    records: list[dict] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        path_text = item.get("path")
        if not path_text:
            continue
        try:
            path = str(Path(path_text))
            page_index = max(0, int(item.get("last_page_index", 0)))
        except (TypeError, ValueError):
            continue
        key = path.lower()
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "path": path,
                "last_page_index": page_index,
                "last_opened_at": str(item.get("last_opened_at", "")),
            }
        )
        font_size = valid_document_font_size(item.get("freetext_font_size"))
        if font_size is not None:
            records[-1]["freetext_font_size"] = font_size
        if len(records) >= max_recent_files:
            break
    return records


def normalize_recent_paths(value, max_recent_files: int) -> list[str]:
    if not isinstance(value, list):
        return []

    records: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not item:
            continue
        try:
            path = str(Path(str(item)))
        except (TypeError, ValueError):
            continue
        key = path.lower()
        if key in seen:
            continue
        seen.add(key)
        records.append(path)
        if len(records) >= max_recent_files:
            break
    return records


def clamp_font_size(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, int(value)))
