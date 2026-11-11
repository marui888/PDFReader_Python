from __future__ import annotations

from math import ceil

from PySide6.QtGui import QFont, QTextDocument

from app.services.pdf_annotation_writer import freetext_height_for_lines


def freetext_display_font(font_size: float, zoom: float) -> QFont:
    font = QFont("Arial")
    font.setPixelSize(max(1, int(round(font_size * zoom))))
    return font


def measure_freetext_autofit(
    text: str, font_size: float, zoom: float, available_width: float, pdf_width: float,
    *, source_document: QTextDocument | None = None,
) -> tuple[float, float]:
    """Measure with the same font, pixel rounding and layout as the canvas."""
    if source_document is not None:
        # Clone the on-page document so its font fallback, text options and
        # formatting participate in measurement without changing the canvas.
        document = source_document.clone()
        paint_device = source_document.documentLayout().paintDevice()
        if paint_device is not None:
            document.documentLayout().setPaintDevice(paint_device)
        if document.toPlainText() != text:
            document.setPlainText(text)
    else:
        document = QTextDocument()
        document.setDefaultFont(freetext_display_font(font_size, zoom))
        document.setDocumentMargin(0)
        document.setPlainText(text)
    document.setTextWidth(-1)
    measured_width = max(pdf_width, ceil(document.idealWidth()) / zoom)
    padding = max(measured_width * 0.1, font_size)
    width = min(available_width, measured_width + padding)

    def visual_line_counts() -> list[int]:
        # Force layout after changing the width. Each block represents a manual
        # paragraph; only multiple visual lines within that block are wrapping.
        document.documentLayout().documentSize()
        counts = []
        block = document.begin()
        while block.isValid():
            layout = block.layout()
            counts.append(max(1, layout.lineCount()) if layout is not None else 1)
            block = block.next()
        return counts or [1]

    document.setTextWidth(width * zoom)
    line_counts = visual_line_counts()
    while any(count > 1 for count in line_counts) and width < available_width:
        width = min(available_width, width + max(1.0 / zoom, font_size * 0.25))
        document.setTextWidth(width * zoom)
        line_counts = visual_line_counts()
    height = freetext_height_for_lines(sum(line_counts), font_size)
    return width, height
