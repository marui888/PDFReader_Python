from __future__ import annotations

from dataclasses import dataclass
from collections import Counter

import pymupdf as fitz


@dataclass(frozen=True)
class BodyImage:
    number: int
    rect: tuple[float, float, float, float]
    xref: int
    digest: bytes
    width: int
    height: int
    problem: str = ""


@dataclass(frozen=True)
class ImageDeletePlan:
    page_index: int
    page_count: int
    image: BodyImage
    # Actual displayed placements, not merely entries in page resource dictionaries.
    placements: tuple[tuple[int, int, tuple[float, float, float, float]], ...]

    @property
    def pages(self) -> tuple[int, ...]:
        return tuple(sorted({entry[0] for entry in self.placements}))


class ImageDeleteError(RuntimeError):
    def __init__(self, message: str, touched: bool = False):
        super().__init__(message)
        self.touched = touched


def body_images(page) -> list[BodyImage]:
    """Resolve only unambiguous, displayed page-content images; exclude annotations."""
    display = page.get_displaylist(annots=False)
    textpage = display.get_textpage(flags=fitz.TEXT_PRESERVE_IMAGES)
    if not isinstance(textpage, fitz.TextPage):
        textpage = fitz.TextPage(textpage)
    infos = textpage.extractIMGINFO(hashes=True)
    candidates = {}
    transparent = set()
    seen = set()
    for resource in page.get_images(full=True):
        xref = resource[0]
        if xref in seen:
            continue
        seen.add(xref)
        pix = fitz.Pixmap(page.parent, xref)
        candidates.setdefault(pix.digest, set()).add(xref)
        if pix.width == pix.height == 1:
            invisible = bool(pix.alpha and pix.samples[-1] == 0)
            kind, value = page.parent.xref_get_key(xref, "SMask")
            if kind == "xref":
                mask = fitz.Pixmap(page.parent, int(value.split()[0]))
                invisible = invisible or not any(mask.samples)
            if invisible:
                transparent.add(xref)
    result = []
    for info in infos:
        digest = info["digest"]
        refs = candidates.get(digest, set())
        if refs and refs <= transparent:
            continue
        xref = next(iter(refs)) if len(refs) == 1 else 0
        problem = "" if xref else "内联图片或多个相同内容的资源无法唯一定位，测试版暂不支持全文删除。"
        result.append(BodyImage(info["number"], tuple(info["bbox"]), xref, digest,
                                info["width"], info["height"], problem))
    return result


def plan_image_deletion(doc, page_index: int, image: BodyImage, progress=None) -> ImageDeletePlan:
    if not doc.is_pdf or not (doc.permissions & fitz.PDF_PERM_MODIFY):
        raise ImageDeleteError("该文档不允许修改 PDF 图片。")
    if image.problem or image.xref <= 0:
        raise ImageDeleteError(image.problem or "无法定位图片对象。")
    if image not in body_images(doc[page_index]):
        raise ImageDeleteError("所选图片已变化，请退出后重新进入编辑模式。")
    placements = []
    for index in range(len(doc)):
        page = doc[index]
        refs = {resource[0] for resource in page.get_images(full=True)}
        has_annotations = page.first_annot is not None
        displayed = body_images(page) if image.xref in refs or has_annotations else []
        if has_annotations:
            # A globally shared image can also be referenced inside a stamp's appearance.
            # Refuse uncertain annotation usage rather than changing notes or undercounting scope.
            full = page.get_textpage(flags=fitz.TEXT_PRESERVE_IMAGES).extractIMGINFO(hashes=True)
            with_notes = Counter(tuple(item["bbox"]) for item in full if item["digest"] == image.digest)
            without_notes = Counter(item.rect for item in displayed if item.digest == image.digest)
            if with_notes - without_notes:
                raise ImageDeleteError(f"第 {index + 1} 页的注释外观也可能使用此图片，测试版暂不删除，以免改变笔记。")
        if image.xref in refs:
            for candidate in displayed:
                if candidate.digest == image.digest and candidate.problem:
                    raise ImageDeleteError(f"第 {index + 1} 页存在无法区分的相同图片资源，不能准确确认删除范围。")
                if candidate.xref == image.xref:
                    placements.append((index, candidate.number, candidate.rect))
        if progress is not None:
            progress(index + 1, len(doc))
    if not placements:
        raise ImageDeleteError("没有找到使用所选图片的页面。")
    return ImageDeletePlan(page_index, len(doc), image, tuple(placements))


def image_thumbnail(doc, image: BodyImage) -> bytes:
    pix = fitz.Pixmap(doc, image.xref)
    smask_type, smask_value = doc.xref_get_key(image.xref, "SMask")
    if smask_type == "xref":
        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, int(smask_value.split()[0])))
    if pix.colorspace is not None and pix.colorspace.n > 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    while pix.width > 1120 or pix.height > 480:
        pix.shrink(1)
    return pix.tobytes("png")


def delete_document_image(doc, plan: ImageDeletePlan) -> None:
    # Recheck the exact scope approved by the user before making any mutation.
    current = plan_image_deletion(doc, plan.page_index, plan.image)
    if current != plan:
        raise ImageDeleteError("图片的使用范围已变化，本次删除已取消，请重新确认。")
    try:
        doc[plan.page_index].delete_image(plan.image.xref)
    except Exception as exc:
        raise ImageDeleteError(str(exc), touched=True) from None
