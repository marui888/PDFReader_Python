"""Document defaults live with the bounded recent-file records."""
import math
from pathlib import Path


def valid_document_font_size(value):
    if isinstance(value, bool):
        return None
    try:
        size = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return size if math.isfinite(size) and size > 0 else None


def document_font_size(records, path, fallback):
    if path is None:
        return fallback
    key = str(Path(path).resolve()).casefold()
    for record in records:
        if str(Path(record["path"]).resolve()).casefold() == key:
            size = valid_document_font_size(record.get("freetext_font_size"))
            return fallback if size is None else size
    return fallback
