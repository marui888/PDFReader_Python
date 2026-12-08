from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QImage, QPainter, QPixmap

import qtawesome as qta

from app.services.system_cursor_color import system_cursor_foreground


TOOLBAR_ICONS = {
    "view_back": ("fa5s.arrow-left", 0),
    "view_forward": ("fa5s.arrow-right", 0),
    "page_up": ("fa5s.arrow-up", 0),
    "page_down": ("fa5s.arrow-down", 0),
    "zoom_in": ("fa5s.search-plus", 0),
    "zoom_out": ("fa5s.search-minus", 0),
    "freetext": ("fa5s.font", 0),
    "square": ("fa5.square", 0),
    "highlight": ("fa5s.highlighter", 0),
    "arrow": ("fa5s.long-arrow-alt-right", -45),
}


@lru_cache(maxsize=1)
def group_icon() -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        font = QFont("Arial")
        font.setPixelSize(26)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#444444"))
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "G")
    finally:
        painter.end()
    return QIcon(pixmap)


@lru_cache(maxsize=16)
def toolbar_icon(name: str) -> QIcon:
    glyph, rotation = TOOLBAR_ICONS[name]
    return qta.icon(
        glyph,
        color="#444444",
        color_active="#444444",
        color_selected="#444444",
        color_on="#111111",
        color_on_active="#111111",
        color_on_selected="#111111",
        color_disabled="#aaaaaa",
        scale_factor=0.8,
        rotated=rotation,
    )


@lru_cache(maxsize=4)
def annotation_tool_cursor(name: str) -> QCursor:
    if name not in {"freetext", "highlight", "square", "arrow"}:
        raise ValueError(f"Unsupported annotation cursor: {name}")
    pixmap = toolbar_icon(name).pixmap(24, 24, QIcon.Mode.Normal, QIcon.State.Off)
    image = pixmap.toImage()
    # Anchor on the actual glyph, excluding transparent icon padding.
    opaque = [(x, y) for y in range(image.height()) for x in range(image.width())
              if image.pixelColor(x, y).alpha() >= 128]
    if name == "freetext":
        # Center on the visible A so its visual position matches text-selection input.
        hot_x = round((min(x for x, _ in opaque) + max(x for x, _ in opaque)) / 2) if opaque else 12
        hot_y = round((min(y for _, y in opaque) + max(y for _, y in opaque)) / 2) if opaque else 12
    elif name == "square":
        # Top-left visible corner of the square.
        hot_x, hot_y = min(opaque, key=lambda point: (point[0] + point[1], point[1], point[0])) if opaque else (3, 3)
    elif name == "arrow":
        # The toolbar arrow is rotated towards the upper-right.
        hot_x, hot_y = max(opaque, key=lambda point: (point[0] - point[1], point[0], -point[1])) if opaque else (20, 3)
    else:
        # The highlighter's nib points down-left.
        hot_x, hot_y = max(opaque, key=lambda point: (point[1] - point[0], point[1], -point[0])) if opaque else (3, 20)
    # Keep geometry/hotspots based on the original glyph, independent of its color/outline.
    colored = cursor_image_with_foreground(image, system_cursor_foreground())
    return QCursor(QPixmap.fromImage(colored), hot_x, hot_y)


def cursor_image_with_foreground(source: QImage, foreground: str) -> QImage:
    """Tint the glyph and add a one-pixel contrasting outline without resizing it."""
    width, height = source.width(), source.height()
    mask = [source.pixelColor(x, y).alpha() for y in range(height) for x in range(width)]
    color = QColor(foreground)
    rgb = color.red(), color.green(), color.blue()
    lightness = sum(channel * weight for channel, weight in zip(rgb, (0.2126, 0.7152, 0.0722)))
    outline = (0, 0, 0) if lightness >= 128 else (255, 255, 255)
    result = QImage(width, height, QImage.Format.Format_ARGB32)
    result.fill(0)
    result.setDevicePixelRatio(source.devicePixelRatio())
    for y in range(height):
        for x in range(width):
            alpha = mask[y * width + x] / 255
            edge_alpha = max(mask[yy * width + xx]
                             for yy in range(max(0, y - 1), min(height, y + 2))
                             for xx in range(max(0, x - 1), min(width, x + 2))) / 255
            final_alpha = alpha + edge_alpha * (1 - alpha)
            if not final_alpha:
                continue
            channels = [round((fg * alpha + bg * edge_alpha * (1 - alpha)) / final_alpha)
                        for fg, bg in zip(rgb, outline)]
            result.setPixelColor(x, y, QColor(*channels, round(final_alpha * 255)))
    return result


def refresh_annotation_cursor_theme() -> bool:
    previous = system_cursor_foreground() if system_cursor_foreground.cache_info().currsize else None
    system_cursor_foreground.cache_clear()
    current = system_cursor_foreground()
    if current == previous:
        return False
    annotation_tool_cursor.cache_clear()
    annotation_cursor_top_offset.cache_clear()
    return True


@lru_cache(maxsize=4)
def annotation_cursor_top_offset(name: str) -> float:
    """Visible glyph top relative to the cursor hotspot, in viewport units."""
    cursor = annotation_tool_cursor(name)
    pixmap = cursor.pixmap()
    image = pixmap.toImage()
    top = min((y for y in range(image.height()) for x in range(image.width())
               if image.pixelColor(x, y).alpha() >= 128), default=cursor.hotSpot().y())
    return (top - cursor.hotSpot().y()) / pixmap.devicePixelRatio()


@lru_cache(maxsize=16)
def dirty_dot_icon() -> QIcon:
    return qta.icon(
        "fa5s.circle",
        color="#be5000",
        scale_factor=0.66,
    )
