from __future__ import annotations

from dataclasses import dataclass

import pymupdf as fitz


@dataclass(frozen=True)
class BodyTextBlock:
    number: int
    rect: tuple[float, float, float, float]
    text: str
    chars: tuple[tuple[float, float, float, float], ...]
    horizontal: bool


class BodyTextDeleteError(RuntimeError):
    def __init__(self, message: str, touched: bool = False):
        super().__init__(message)
        self.touched = touched


def body_text_blocks(page) -> list[BodyTextBlock]:
    # Page.get_text() includes FreeText appearances. Exclude ALL annotations here.
    display = page.get_displaylist(annots=False)
    textpage = display.get_textpage(flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    if not isinstance(textpage, fitz.TextPage):
        textpage = fitz.TextPage(textpage)
    raw = textpage.extractRAWDICT()
    result = []
    for number, block in enumerate(raw.get("blocks", [])):
        if block.get("type") != 0:
            continue
        lines = block.get("lines", [])
        text = "\n".join("".join(char.get("c", "") for span in line.get("spans", [])
                                  for char in span.get("chars", [])) for line in lines)
        boxes = tuple(tuple(char["bbox"]) for line in lines for span in line.get("spans", [])
                      for char in span.get("chars", []) if char.get("bbox"))
        if not text.strip() or not boxes:
            continue
        horizontal = all(line.get("wmode", 0) == 0 and abs(line.get("dir", (1, 0))[0] - 1) < 0.001
                         and abs(line.get("dir", (1, 0))[1]) < 0.001 for line in lines)
        result.append(BodyTextBlock(number, tuple(block["bbox"]), text, boxes, horizontal))
    return result


def validate_body_text_blocks(doc, page_index: int, expected: tuple[BodyTextBlock, ...]) -> None:
    """Preflight the whole text selection without changing the document."""
    if not expected:
        return
    if not doc.is_pdf or not (doc.permissions & fitz.PDF_PERM_MODIFY):
        raise BodyTextDeleteError("该文档不允许修改 PDF 正文。")
    page = doc[page_index]
    if page.rotation:
        raise BodyTextDeleteError("测试版暂不处理旋转页面。")
    blocks = body_text_blocks(page)
    if any(block not in blocks or not block.horizontal for block in expected):
        raise BodyTextDeleteError("正文区域已变化，请退出后重新进入编辑模式。")
    rects = [fitz.Rect(block.rect) for block in expected]
    selected_numbers = {block.number for block in expected}
    for rect in rects:
        if rect.is_empty or rect.is_infinite:
            raise BodyTextDeleteError("正文区域无效。")
        for block in blocks:
            if block.number not in selected_numbers and any(rect.intersects(fitz.Rect(box)) for box in block.chars):
                raise BodyTextDeleteError("所选矩形与未选正文区域重叠，测试版拒绝扩大删除范围。")
    if any(rect.intersects(fitz.Rect(link["from"])) for link in page.get_links() for rect in rects):
        raise BodyTextDeleteError("所选区域包含链接，测试版暂不删除，以免改变链接。")
    for annot in page.annots() or ():
        if annot.type[0] == fitz.PDF_ANNOT_REDACT:
            raise BodyTextDeleteError("本页已有 Redact 删除标记，不能一并应用；本次操作已取消。")
        if any(rect.intersects(annot.rect) for rect in rects):
            raise BodyTextDeleteError("所选正文区域与注释重叠，测试版暂不删除，以免连带修改或删除笔记。")


def delete_body_text_blocks(doc, page_index: int, expected: tuple[BodyTextBlock, ...]) -> None:
    """Remove all approved text areas in one redaction application."""
    validate_body_text_blocks(doc, page_index, expected)
    if not expected:
        return
    page = doc[page_index]
    touched = False
    own_xrefs = []
    try:
        touched = True
        for block in expected:
            marker = page.add_redact_annot(fitz.Rect(block.rect), fill=False, cross_out=False)
            own_xrefs.append(marker.xref)
            marker = None
        if not page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                     graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                     text=fitz.PDF_REDACT_TEXT_REMOVE):
            raise RuntimeError("正文删除未执行。")
        # This in-memory flag expires when the mandatory save/reopen creates a new Document.
        doc._pdfreader_body_text_deleted = True
    except Exception as exc:
        for own_xref in own_xrefs:
            try:
                marker = page.load_annot(own_xref)
                if marker is not None:
                    page.delete_annot(marker)
            except Exception:
                pass
        raise BodyTextDeleteError(str(exc), touched=touched) from None


def delete_body_text_block(doc, page_index: int, expected: BodyTextBlock) -> None:
    delete_body_text_blocks(doc, page_index, (expected,))
