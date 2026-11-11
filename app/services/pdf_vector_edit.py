from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite

import pymupdf as fitz


@dataclass(frozen=True)
class BodyVector:
    number: int
    rect: tuple[float, float, float, float]
    signature: str


class VectorDeleteError(RuntimeError):
    def __init__(self, message: str, touched: bool = False):
        super().__init__(message)
        self.touched = touched


def _canonical(value):
    if isinstance(value, float):
        return round(value, 4)
    if value is None or isinstance(value, (str, int, bytes)):
        return value
    return tuple(_canonical(item) for item in value)


def _page_vectors(page) -> list[BodyVector]:
    result = []
    for number, path in enumerate(page.get_drawings()):
        if path['type'] not in {'f', 's', 'fs'}:
            continue
        rect = fitz.Rect(path['rect'])
        if not all(isfinite(value) for value in rect):
            continue
        # Include conservative stroke/miter extents; covered-only deletion cannot
        # remove a path whose complete painted bounds are outside the redaction.
        margin = max(0.1, float(path.get('width') or 1) * 5) if 's' in path['type'] else 0.05
        rect = (rect + (-margin, -margin, margin, margin)) & page.rect
        if rect.is_empty or rect.is_infinite:
            continue
        keys = ('type', 'items', 'rect', 'fill', 'color', 'width', 'lineCap', 'lineJoin',
                'closePath', 'dashes', 'even_odd', 'fill_opacity', 'stroke_opacity', 'layer')
        signature = sha256(repr(tuple(_canonical(path.get(key)) for key in keys)).encode()).hexdigest()
        result.append(BodyVector(number, tuple(rect), signature))
    return result


def body_vectors(page) -> list[BodyVector]:
    # get_drawings() includes annotation appearances. Extract from an isolated,
    # annotation-free copy, never changing annotation flags on the source page.
    with fitz.open() as copy:
        copy.insert_pdf(page.parent, from_page=page.number, to_page=page.number,
                        annots=False, links=False, widgets=False)
        return _page_vectors(copy[0])


def _apply(page, selected: tuple[BodyVector, ...]) -> None:
    own_xrefs = []
    try:
        for vector in selected:
            marker = page.add_redact_annot(fitz.Rect(vector.rect), fill=False, cross_out=False)
            own_xrefs.append(marker.xref)
        if not page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                     graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                     text=fitz.PDF_REDACT_TEXT_NONE):
            raise RuntimeError("矢量图形删除未执行。")
    except Exception:
        for xref in own_xrefs:
            try:
                marker = page.load_annot(xref)
                if marker is not None:
                    page.delete_annot(marker)
            except Exception:
                pass
        raise


def _images(page):
    return _canonical([(image['width'], image['height'], image['digest'], image['bbox'], image['transform'])
                       for image in page.get_image_info(hashes=True)])


def validate_vectors(doc, page_index: int, selected: tuple[BodyVector, ...]) -> None:
    if not selected:
        return
    if not doc.is_pdf or not (doc.permissions & fitz.PDF_PERM_MODIFY):
        raise VectorDeleteError("该文档不允许修改。")
    page = doc[page_index]
    if page.rotation:
        raise VectorDeleteError("测试版暂不处理旋转页面。")
    current = body_vectors(page)
    if any(vector not in current for vector in selected):
        raise VectorDeleteError("矢量图形已变化，请重新选择。")
    areas = [fitz.Rect(vector.rect) for vector in selected]
    if any(area.intersects(fitz.Rect(link['from'])) for link in page.get_links() for area in areas):
        raise VectorDeleteError("所选图形范围包含链接，暂不删除，以免改变链接。")
    for annot in page.annots() or ():
        if annot.type[0] == fitz.PDF_ANNOT_REDACT or any(area.intersects(annot.rect) for area in areas):
            raise VectorDeleteError("所选图形范围与注释重叠或本页存在 Redact 标记，暂不删除，以免影响笔记。")
    with fitz.open() as copy:
        copy.insert_pdf(doc, from_page=page_index, to_page=page_index, annots=False, links=False, widgets=False)
        preview = copy[0]
        text, images = preview.get_text(), _images(preview)
        expected = Counter(vector.signature for vector in current)
        expected.subtract(vector.signature for vector in selected)
        expected = +expected
        _apply(preview, selected)
        remaining = Counter(vector.signature for vector in _page_vectors(preview))
        if remaining != expected:
            raise VectorDeleteError("该范围不能只删除所选路径，可能包含重叠或重复图形。请拖框完整选择图标中的路径后重试。")
        if preview.get_text() != text or _images(preview) != images:
            raise VectorDeleteError("试删检测到文字或图片变化，本次删除已取消。")


def delete_vectors(doc, page_index: int, selected: tuple[BodyVector, ...], *, validated: bool = False) -> None:
    if not selected:
        return
    if not validated:
        validate_vectors(doc, page_index, selected)
    try:
        _apply(doc[page_index], selected)
        doc._pdfreader_vector_deleted = True
    except Exception as exc:
        raise VectorDeleteError(str(exc), touched=True) from None
