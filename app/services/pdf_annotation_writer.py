from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from math import ceil

import pymupdf as fitz

from app.models.annotation_model import AnnotationModel
from app.services.all_annotations_data import note_annotation_page


def freetext_height_for_lines(line_count: int, font_size: float) -> float:
    """Use the same compact height for manual resizing and Auto Fit."""
    return max(12.0, ceil(max(1, line_count) * (font_size * 1.15 + 2.0)))


class PdfAnnotationWriter:
    def __init__(self, doc: fitz.Document) -> None:
        self.doc = doc

    def pdf_date_now(self) -> str:
        now = datetime.now().astimezone()
        offset = now.strftime("%z")
        pdf_offset = "Z"
        if offset:
            pdf_offset = f"{offset[:3]}'{offset[3:]}'"
        return now.strftime("D:%Y%m%d%H%M%S") + pdf_offset

    def set_pdf_date_key(self, xref: int, key: str, value: str) -> None:
        self.doc.xref_set_key(xref, key, fitz.get_pdf_str(value))

    def set_creation_date_if_missing(self, annot: fitz.Annot, value: str | None = None) -> None:
        xref = annot.xref
        try:
            key_type, key_value = self.doc.xref_get_key(xref, "CreationDate")
        except Exception:
            key_type, key_value = "null", ""
        if key_type == "null" or not key_value:
            self.set_pdf_date_key(xref, "CreationDate", value or self.pdf_date_now())

    def touch_mod_date(self, annot: fitz.Annot, value: str | None = None) -> None:
        self.set_pdf_date_key(annot.xref, "M", value or self.pdf_date_now())
        note_annotation_page(self.doc, annot.parent.number)

    def initialize_annotation_dates(self, annot: fitz.Annot) -> None:
        now = self.pdf_date_now()
        self.set_creation_date_if_missing(annot, now)
        self.touch_mod_date(annot, now)

    def apply_foxit_freetext_keys(self, annot: fitz.Annot) -> None:
        xref = annot.xref
        self.doc.xref_set_key(xref, "IT", "/FreeTextTypewriter")
        self.doc.xref_set_key(xref, "Subj", fitz.get_pdf_str("打字机"))
        self.doc.xref_set_key(xref, "CreationDate", fitz.get_pdf_str(self.pdf_date_now()))
        self.remove_annotation_keys(xref, ("CL", "RD"))

    def remove_annotation_keys(self, xref: int, keys: tuple[str, ...]) -> None:
        source = self.doc.xref_object(xref, compressed=False)
        for key in keys:
            source = re.sub(
                rf"\n\s*/{re.escape(key)}\s+"
                r"(?:"
                r"<<.*?>>"
                r"|\[[^\]]*\]"
                r"|<[^<][^>]*>"
                r"|\([^)]*\)"
                r"|/[^\s<>\[\]()/]+"
                r"|-?\d+(?:\.\d+)?"
                r"|null"
                r")\s*",
                "\n",
                source,
                flags=re.DOTALL,
            )
        self.doc.update_object(xref, source)

    def find_page_annotation_by_xref(self, page: fitz.Page, xref: int) -> fitz.Annot | None:
        annot = page.first_annot
        while annot is not None:
            if annot.xref == xref:
                return annot
            annot = annot.next
        return None

    def add_freetext_annotation(
        self,
        page: fitz.Page,
        rect: fitz.Rect,
        text: str,
        font_size: int,
        color: tuple[float, float, float] = (1, 0, 0),
        use_foxit_freetext: bool = False,
    ) -> fitz.Annot:
        annot = page.add_freetext_annot(
            rect,
            text,
            fontsize=font_size,
            fontname="helv",
            text_color=color,
            fill_color=None,
            border_color=None,
        )
        annot.set_info(title="PDF Note Reader", content=text)
        annot.update()
        self.initialize_annotation_dates(annot)
        if use_foxit_freetext:
            self.apply_foxit_freetext_keys(annot)
        return annot

    def add_square_annotation(
        self,
        page: fitz.Page,
        rect: fitz.Rect,
        color: tuple[float, float, float] = (1, 0, 0),
        border_width: float = 1,
        text: str = "Rectangle annotation",
    ) -> fitz.Annot:
        annot = page.add_rect_annot(rect)
        annot.set_colors(stroke=color)
        annot.set_border(width=border_width)
        annot.set_info(title="PDF Note Reader", content=text)
        annot.update()
        self.initialize_annotation_dates(annot)
        return annot

    def add_arrow_annotation(
        self,
        page: fitz.Page,
        start: tuple[float, float],
        end: tuple[float, float],
        color: tuple[float, float, float] = (1, 0, 0),
        border_width: float = 1,
        text: str = "Arrow annotation",
    ) -> fitz.Annot:
        annot = page.add_line_annot(start, end)
        annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
        annot.set_colors(stroke=color)
        annot.set_border(width=border_width)
        annot.set_info(title="PDF Note Reader", content=text)
        annot.update()
        self.initialize_annotation_dates(annot)
        return annot

    def add_highlight_annotation(
        self,
        page: fitz.Page,
        rects: list[fitz.Rect],
        color: tuple[float, float, float],
        opacity: float,
        text: str = "Highlight annotation",
    ) -> fitz.Annot:
        annot = page.add_highlight_annot(rects)
        annot.set_colors(stroke=color)
        annot.set_info(title="PDF Note Reader", content=text)
        annot.update(opacity=opacity)
        self.initialize_annotation_dates(annot)
        return annot

    def delete_annotation(self, page: fitz.Page, xref: int) -> None:
        annot = self.find_page_annotation_by_xref(page, xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")
        from app.services.annotation_groups import AnnotationGroups
        groups = AnnotationGroups(self.doc)
        groups.groups()  # Reject unsupported relationship data before deleting the annotation.
        page.delete_annot(annot)
        groups.annotation_deleted(page.number, xref)
        note_annotation_page(self.doc, page.number)

    def resize_rect_annotation(
        self,
        page: fitz.Page,
        model: AnnotationModel,
        corner: str,
        dx: float,
        dy: float,
        default_freetext_font_size: int,
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        min_width = 20.0 if model.app_type == "freetext" else 10.0
        min_height = 12.0 if model.app_type == "freetext" else 10.0
        rect = fitz.Rect(model.rect)
        if corner == "top-left":
            rect.x0 = min(rect.x0 + dx, rect.x1 - min_width)
            rect.y0 = min(rect.y0 + dy, rect.y1 - min_height)
        elif corner == "top-right":
            rect.x1 = max(rect.x1 + dx, rect.x0 + min_width)
            rect.y0 = min(rect.y0 + dy, rect.y1 - min_height)
        elif corner == "bottom-right":
            rect.x1 = max(rect.x1 + dx, rect.x0 + min_width)
            rect.y1 = max(rect.y1 + dy, rect.y0 + min_height)
        elif corner == "bottom-left":
            rect.x0 = min(rect.x0 + dx, rect.x1 - min_width)
            rect.y1 = max(rect.y1 + dy, rect.y0 + min_height)
        elif corner == "top":
            rect.y0 = min(rect.y0 + dy, rect.y1 - min_height)
        elif corner == "right":
            rect.x1 = max(rect.x1 + dx, rect.x0 + min_width)
        elif corner == "bottom":
            rect.y1 = max(rect.y1 + dy, rect.y0 + min_height)
        elif corner == "left":
            rect.x0 = min(rect.x0 + dx, rect.x1 - min_width)
        else:
            raise RuntimeError(f"Unknown resize handle: {corner}")

        if model.app_type == "square":
            self.set_square_rect(annot, model, rect)
        elif model.app_type == "freetext":
            rect = self.rect_with_freetext_resize_height(
                rect,
                model,
                corner,
                default_freetext_font_size,
            )
            self.set_freetext_rect(annot, model, rect, default_freetext_font_size)
        else:
            raise RuntimeError(f"Annotation type cannot be resized: {model.app_type}")

    def rect_with_freetext_resize_height(
        self,
        rect: fitz.Rect,
        model: AnnotationModel,
        corner: str,
        default_freetext_font_size: int,
    ) -> fitz.Rect:
        required_height = self.estimated_freetext_height_for_width(
            model.text or "",
            model.font_size or default_freetext_font_size,
            rect.width,
        )
        adjusted = fitz.Rect(rect)
        if corner in {"top", "top-left", "top-right"}:
            adjusted.y0 = adjusted.y1 - required_height
        else:
            adjusted.y1 = adjusted.y0 + required_height
        return adjusted

    def estimated_freetext_height_for_width(self, text: str, font_size: float, width: float) -> float:
        usable_width = max(1.0, width)
        line_count = 0
        for paragraph in text.split("\n"):
            line_count += max(1, self.estimated_wrapped_freetext_line_count(paragraph, usable_width, font_size))
        return freetext_height_for_lines(line_count, font_size)

    def estimated_freetext_width(self, text: str, font_size: float) -> float:
        longest_line = max(text.splitlines() or [text], key=len)
        width = 0.0
        for character in longest_line:
            width += self.estimated_freetext_character_width(character, font_size)
        return max(20.0, ceil(width + 4.0))

    def auto_fit_freetext_annotation(
        self,
        page: fitz.Page,
        model: AnnotationModel,
        default_freetext_font_size: int,
        *,
        display_size: Callable[[str, float, float, float], tuple[float, float]] | None = None,
        allow_left_expansion: bool = False,
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")
        font_size = model.font_size or default_freetext_font_size
        page_rect = page.rect * page.derotation_matrix
        available_width = page_rect.width if allow_left_expansion else page_rect.x1 - model.rect.x0
        if available_width <= 0:
            raise ValueError("No room remains to the right of this FreeText. Move it inside the page first.")
        width, height = self.autofit_freetext_size(model.text or "", font_size, available_width)
        if display_size is not None:
            display_width, display_height = display_size(model.text or "", font_size, available_width, width)
            width, height = self.autofit_freetext_size(
                model.text or "", font_size, available_width, minimum_width=display_width
            )
            height = max(height, ceil(display_height))
        left = model.rect.x0
        if allow_left_expansion:
            # Keep the original left edge while it fits. Once the right edge
            # reaches the page boundary, use the room to the left as needed.
            left = max(page_rect.x0, min(left, page_rect.x1 - width))
        rect = fitz.Rect(left, model.rect.y0, left + width, model.rect.y0 + height)
        annot.set_rect(rect)
        self.normalize_freetext_annotation_clean_appearance(annot, font_size, model.color or (1, 0, 0))
        self.touch_mod_date(annot)

    def autofit_freetext_size(
        self, text: str, font_size: float, available_width: float, *, minimum_width: float = 0.0
    ) -> tuple[float, float]:
        # Auto Fit may widen the box; ordinary manual resizing keeps its existing
        # sizing rules. Match the Helvetica appearance generated below, including
        # fallback glyph widths for Chinese, instead of guessing from char count.
        font = fitz.Font("helv")
        paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        padding = max(4.0, font_size * 0.5)
        natural_width = max(font.text_length(line, fontsize=font_size) for line in paragraphs)
        width = min(available_width, max(20.0, minimum_width, ceil(natural_width + padding)))
        usable_width = max(1.0, width - padding)
        line_count = 0
        for paragraph in paragraphs:
            line_count += 1
            used_width = 0.0
            for token in re.findall(r"\s+|\S+", paragraph):
                advances = font.char_lengths(token, fontsize=font_size)
                token_width = sum(advances)
                if token.isspace():
                    if used_width:
                        used_width += token_width
                    continue
                if token_width <= usable_width:
                    if used_width and used_width + token_width > usable_width:
                        line_count += 1
                        used_width = 0.0
                    used_width += token_width
                    continue
                # A long word / Chinese paragraph also needs character wrapping
                # once the page's right boundary limits the available width.
                for advance in advances:
                    if used_width and used_width + advance > usable_width:
                        line_count += 1
                        used_width = 0.0
                    used_width += advance
        height = freetext_height_for_lines(line_count, font_size)
        return width, float(height)

    def estimated_wrapped_freetext_line_count(self, text: str, usable_width: float, font_size: float) -> int:
        if not text:
            return 1
        line_count = 1
        current_width = 0.0
        wrap_tolerance = font_size * 0.25
        for character in text:
            char_width = self.estimated_freetext_character_width(character, font_size)
            if current_width > 0 and current_width + char_width > usable_width + wrap_tolerance:
                line_count += 1
                current_width = char_width
            else:
                current_width += char_width
        return line_count

    def estimated_freetext_character_width(self, character: str, font_size: float) -> float:
        if ord(character) >= 0x2E80:
            return font_size
        if character.isspace():
            return font_size * 0.35
        return font_size * 0.55

    def set_square_rect(self, annot: fitz.Annot, model: AnnotationModel, rect: fitz.Rect) -> None:
        inset = max(0.0, (model.border_width or 0.0) / 2)
        if rect.width <= inset * 2 or rect.height <= inset * 2:
            annot.set_rect(rect)
        else:
            annot.set_rect(fitz.Rect(rect.x0 + inset, rect.y0 + inset, rect.x1 - inset, rect.y1 - inset))
        annot.update()
        self.touch_mod_date(annot)

    def set_freetext_rect(
        self,
        annot: fitz.Annot,
        model: AnnotationModel,
        rect: fitz.Rect,
        default_freetext_font_size: int,
    ) -> None:
        annot.set_rect(rect)
        annot.set_border(width=0)
        self.normalize_freetext_annotation_clean_appearance(
            annot,
            int(model.font_size or default_freetext_font_size),
            model.color or (1, 0, 0),
        )
        self.touch_mod_date(annot)

    def set_line_annotation_points(
        self,
        page: fitz.Page,
        annot: fitz.Annot,
        start: tuple[float, float],
        end: tuple[float, float],
    ) -> None:
        padding = max(12.0, float((annot.border or {}).get("width") or 1.0) * 6.0)
        x0 = max(page.rect.x0, min(start[0], end[0]) - padding)
        y0 = max(page.rect.y0, min(start[1], end[1]) - padding)
        x1 = min(page.rect.x1, max(start[0], end[0]) + padding)
        y1 = min(page.rect.y1, max(start[1], end[1]) + padding)
        pdf_matrix = ~page.transformation_matrix
        pdf_start = fitz.Point(start) * pdf_matrix
        pdf_end = fitz.Point(end) * pdf_matrix
        pdf_rect = fitz.Rect(x0, y0, x1, y1) * pdf_matrix
        raw = f"[ {pdf_start.x:.4f} {pdf_start.y:.4f} {pdf_end.x:.4f} {pdf_end.y:.4f} ]"
        raw_rect = f"[ {pdf_rect.x0:.4f} {pdf_rect.y0:.4f} {pdf_rect.x1:.4f} {pdf_rect.y1:.4f} ]"
        self.doc.xref_set_key(annot.xref, "Rect", raw_rect)
        self.doc.xref_set_key(annot.xref, "L", raw)
        annot.update()
        self.touch_mod_date(annot)

    def move_annotation(self, page: fitz.Page, model: AnnotationModel, dx: float, dy: float) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        if model.app_type == "freetext":
            new_rect = fitz.Rect(
                model.rect.x0 + dx,
                model.rect.y0 + dy,
                model.rect.x1 + dx,
                model.rect.y1 + dy,
            )
            annot.set_rect(new_rect)
            annot.update()
            self.touch_mod_date(annot)
            return

        if model.app_type == "square":
            new_rect = fitz.Rect(
                model.rect.x0 + dx,
                model.rect.y0 + dy,
                model.rect.x1 + dx,
                model.rect.y1 + dy,
            )
            self.set_square_rect(annot, model, new_rect)
            return

        if model.app_type == "arrow":
            if model.line_start is None or model.line_end is None:
                raise RuntimeError("The selected arrow annotation has no line endpoints.")
            start = (model.line_start[0] + dx, model.line_start[1] + dy)
            end = (model.line_end[0] + dx, model.line_end[1] + dy)
            self.set_line_annotation_points(page, annot, start, end)
            return

        raise RuntimeError(f"Annotation type cannot be moved: {model.app_type}")

    def restore_annotation_geometry(
        self,
        page: fitz.Page,
        xref: int,
        app_type: str,
        rect: fitz.Rect | None,
        line_start: tuple[float, float] | None,
        line_end: tuple[float, float] | None,
        model: AnnotationModel | None,
        default_freetext_font_size: int,
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, xref)
        if annot is None:
            raise RuntimeError("The annotation to undo was not found.")

        if app_type == "arrow":
            if line_start is None or line_end is None:
                raise RuntimeError("The arrow undo action has no saved endpoints.")
            self.set_line_annotation_points(page, annot, line_start, line_end)
            return

        if rect is None:
            raise RuntimeError("The undo action has no saved rectangle.")
        if app_type == "square" and model is not None:
            self.set_square_rect(annot, model, rect)
            return
        if app_type == "freetext" and model is not None:
            self.set_freetext_rect(annot, model, rect, default_freetext_font_size)
            return

        annot.set_rect(rect)
        annot.update()

    def update_freetext_annotation(
        self,
        page: fitz.Page,
        model: AnnotationModel,
        text: str,
        font_size: int,
        color: tuple[float, float, float],
        estimate_size: Callable[[str, int], tuple[float, float]],
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        color = self.safe_freetext_edit_color(color)
        new_width, new_height = estimate_size(text, font_size)
        annot.set_rect(self.freetext_rect_from_left_center(page.rect, model.rect, new_width, new_height))
        annot.set_info(title="PDF Note Reader", content=text)
        annot.set_border(width=0)
        annot.update(fontsize=font_size, fontname="helv", text_color=color, fill_color=None, border_color=None)
        self.normalize_freetext_annotation(annot, font_size, color)
        self.touch_mod_date(annot)

    def update_freetext_annotation_clean_appearance(
        self,
        page: fitz.Page,
        model: AnnotationModel,
        text: str,
        font_size: int,
        color: tuple[float, float, float],
        estimate_size: Callable[[str, int], tuple[float, float]],
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        color = self.safe_freetext_edit_color(color)
        new_width, new_height = estimate_size(text, font_size)
        annot.set_rect(self.freetext_rect_from_left_center(page.rect, model.rect, new_width, new_height))
        annot.set_info(title="PDF Note Reader", content=text)
        annot.set_border(width=0)
        self.normalize_freetext_annotation_clean_appearance(annot, font_size, color)
        self.touch_mod_date(annot)

    def update_freetext_annotation_clean_appearance_in_rect(
        self,
        page: fitz.Page,
        model: AnnotationModel,
        rect: fitz.Rect,
        text: str,
        font_size: int,
        color: tuple[float, float, float],
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        page_rect = page.rect
        target_rect = fitz.Rect(
            max(page_rect.x0, min(rect.x0, page_rect.x1 - 12.0)),
            max(page_rect.y0, min(rect.y0, page_rect.y1 - 12.0)),
            max(page_rect.x0 + 12.0, min(rect.x1, page_rect.x1)),
            max(page_rect.y0 + 12.0, min(rect.y1, page_rect.y1)),
        )
        color = self.safe_freetext_edit_color(color)
        annot.set_rect(target_rect)
        annot.set_info(title="PDF Note Reader", content=text)
        annot.set_border(width=0)
        self.normalize_freetext_annotation_clean_appearance(annot, font_size, color)
        self.touch_mod_date(annot)

    def freetext_rect_from_left_center(
        self,
        page_rect: fitz.Rect,
        old_rect: fitz.Rect,
        new_width: float,
        new_height: float,
    ) -> fitz.Rect:
        width = min(new_width, max(12.0, page_rect.width))
        height = min(new_height, max(12.0, page_rect.height))
        anchor_x = old_rect.x0
        anchor_y = (old_rect.y0 + old_rect.y1) / 2
        x0 = max(page_rect.x0, min(anchor_x, page_rect.x1 - width))
        y0 = max(page_rect.y0, min(anchor_y - height / 2, page_rect.y1 - height))
        return fitz.Rect(x0, y0, x0 + width, y0 + height)

    def normalize_freetext_annotation(
        self, annot: fitz.Annot, font_size: int, color: tuple[float, float, float]
    ) -> None:
        color = self.safe_freetext_edit_color(color)
        xref = annot.xref
        annot.set_border(width=0)
        annot.update(fontsize=font_size, fontname="helv", text_color=color, fill_color=None, border_color=None)

        self.doc.xref_set_key(xref, "DS", fitz.get_pdf_str(self.freetext_default_style(font_size, color)))
        self.doc.xref_set_key(xref, "Q", "0")
        self.doc.xref_set_key(xref, "BS", "<</Type/Border/W 0>>")
        self.remove_annotation_keys(xref, ("RC", "BE", "RD"))

    def normalize_freetext_annotation_clean_appearance(
        self, annot: fitz.Annot, font_size: int, color: tuple[float, float, float]
    ) -> None:
        color = self.safe_freetext_edit_color(color)
        xref = annot.xref
        annot.set_border(width=0)

        self.remove_annotation_keys(xref, ("AP", "RC", "BE", "RD"))
        self.doc.xref_set_key(xref, "DA", fitz.get_pdf_str(self.freetext_default_appearance(font_size, color)))
        self.doc.xref_set_key(xref, "DS", fitz.get_pdf_str(self.freetext_default_style(font_size, color)))
        self.doc.xref_set_key(xref, "Q", "0")
        self.doc.xref_set_key(xref, "BS", "<</Type/Border/W 0>>")
        annot.update(fontsize=font_size, fontname="helv", text_color=color, fill_color=None, border_color=None)

    @staticmethod
    def freetext_default_style(font_size: int, color: tuple[float, float, float]) -> str:
        red, green, blue = (max(0, min(255, int(round(channel * 255)))) for channel in color[:3])
        return f"font: 'Helv' ,sans-serif {font_size:.2f}pt;color:#{red:02X}{green:02X}{blue:02X}"

    @staticmethod
    def freetext_default_appearance(font_size: int, color: tuple[float, float, float]) -> str:
        red, green, blue = (max(0.0, min(1.0, float(channel))) for channel in color[:3])
        return f"/Helv {font_size:.2f} Tf {red:.4f} {green:.4f} {blue:.4f} rg"

    @staticmethod
    def safe_freetext_edit_color(color: tuple[float, float, float] | tuple | None) -> tuple[float, float, float]:
        if color is None or len(color) < 3:
            return (1, 0, 0)

        red, green, blue = (max(0.0, min(1.0, float(channel))) for channel in color[:3])
        if red >= 0.92 and green >= 0.92 and blue >= 0.92:
            return (1, 0, 0)
        return (red, green, blue)

    def update_highlight_annotation(
        self, page: fitz.Page, model: AnnotationModel, color: tuple[float, float, float], opacity: float
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        annot.set_colors(stroke=color)
        annot.update(opacity=max(0.05, min(1.0, opacity)))
        self.touch_mod_date(annot)

    def update_stroked_annotation(
        self, page: fitz.Page, model: AnnotationModel, color: tuple[float, float, float], width: float,
        opacity: float | None = None,
    ) -> None:
        annot = self.find_page_annotation_by_xref(page, model.xref)
        if annot is None:
            raise RuntimeError("The selected annotation was not found on this page.")

        annot.set_colors(stroke=color)
        annot.set_border(width=width)
        if opacity is None:
            annot.update()
        else:
            annot.update(opacity=max(0.0, min(1.0, opacity)))
        self.touch_mod_date(annot)
