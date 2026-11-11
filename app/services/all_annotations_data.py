from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import re
from math import isfinite


def annotation_record(model):
    record = {
        "page_index": model.page_index, "xref": model.xref,
        "type": "Arrow (Line)" if model.app_type == "arrow" else model.pdf_type,
        "pdf_type": model.pdf_type,
        "app_type": model.app_type, "supported": model.is_supported, "text": model.text,
        "color": color_key(model.color), "opacity": model.opacity,
        "opacity_key": opacity_key(model.opacity),
        "rect": list(model.rect), "creation_date": model.creation_date or "",
        "modified_date": model.modified_date or "", "font_size": model.font_size,
        "border_width": model.border_width,
    }
    for field_name in ("creation_date", "modified_date"):
        date = pdf_datetime(record[field_name])
        record[field_name + "_sort"] = date.isoformat(sep=" ") if date else ""
    return record


def effective_opacity(value):
    if value is None:
        return 1.0
    try:
        value = float(value)
        if not isfinite(value):
            return None
        # PyMuPDF uses -1 when the PDF omits opacity (PDF default: 1).
        return 1.0 if value < 0 else max(0.0, min(1.0, value))
    except (TypeError, ValueError):
        return None


def opacity_key(value):
    value = effective_opacity(value)
    return "Unknown" if value is None else f"{round(value * 100, 4):g}%"


def color_key(color):
    if color is None or len(color) == 0:
        return "Unknown"
    values = list(color)
    if len(values) == 1:
        values *= 3
    elif len(values) == 4:
        c, m, y, k = values
        values = [1 - min(1, c + k), 1 - min(1, m + k), 1 - min(1, y + k)]
    if len(values) != 3:
        return "Unknown"
    return "#" + "".join(f"{max(0, min(255, round(float(v) * 255))):02X}" for v in values)


def pdf_datetime(value):
    match = re.fullmatch(r"(?:D:)?(\d{4})(\d{0,10})(Z|[+-]\d{2}'?\d{2}'?)?", value or "")
    if not match or len(match[2]) % 2:
        return None
    try:
        parts = [int(match[1])]
        tail = match[2]
        defaults = (1, 1, 0, 0, 0)
        parts.extend(int(tail[i:i + 2]) if i < len(tail) else defaults[i // 2] for i in range(0, 10, 2))
        zone = match[3]
        result = datetime(*parts)
        if zone:
            offset = timedelta() if zone == "Z" else timedelta(
                hours=int(zone[1:3]), minutes=int(zone.replace("'", "")[3:5]))
            if zone.startswith("-"):
                offset = -offset
            result = result.replace(tzinfo=timezone(offset)).astimezone().replace(tzinfo=None)
        return result
    except (ValueError, OverflowError):
        return None


def record_key(record):
    return record["page_index"], record["xref"]


def note_annotation_page(doc, page_index):
    # Only integer page numbers are retained, never Page / Annot objects.
    pages = getattr(doc, "_pdfreader_annotation_changed_pages", None)
    if pages is None:
        pages = doc._pdfreader_annotation_changed_pages = set()
    pages.add(page_index)


@dataclass
class AllAnnotationsState:
    native_id: int
    records: list = field(default_factory=list)
    loaded: bool = False
    message: str = "Click Load All to read this PDF's annotations."
    filters: dict = field(default_factory=dict)
    selected: tuple | None = None
    pending_pages: set = field(default_factory=set)
    source_version: tuple | None = None


def summary(records):
    types = Counter(row["type"] for row in records)
    return ", ".join(f"{name}: {count}" for name, count in sorted(types.items())) or "No annotations"
