from __future__ import annotations

from dataclasses import dataclass

from app.services.body_text_edit import BodyTextBlock, delete_body_text_blocks, validate_body_text_blocks
from app.services.pdf_image_edit import BodyImage, ImageDeletePlan, plan_image_deletion
from app.services.pdf_vector_edit import BodyVector, delete_vectors, validate_vectors


@dataclass(frozen=True)
class AreaDeletePlan:
    page_index: int
    page_count: int
    texts: tuple[BodyTextBlock, ...]
    images: tuple[ImageDeletePlan, ...]
    image_selection_count: int
    vectors: tuple[BodyVector, ...] = ()

    @property
    def pages(self) -> tuple[int, ...]:
        return tuple(sorted(({self.page_index} if self.texts or self.vectors else set()) |
                            {index for image in self.images for index in image.pages}))


class AreaDeleteError(RuntimeError):
    def __init__(self, message: str, touched: bool = False):
        super().__init__(message)
        self.touched = touched


def plan_area_deletion(doc, page_index: int, selected, progress=None) -> AreaDeletePlan:
    selected = tuple(dict.fromkeys(selected))
    if not selected or any(not isinstance(item, (BodyTextBlock, BodyImage, BodyVector)) for item in selected):
        raise AreaDeleteError("请选择可删除的正文、图片或矢量图形。")
    texts = tuple(item for item in selected if isinstance(item, BodyTextBlock))
    image_selections = tuple(item for item in selected if isinstance(item, BodyImage))
    vectors = tuple(item for item in selected if isinstance(item, BodyVector))
    validate_body_text_blocks(doc, page_index, texts)
    validate_vectors(doc, page_index, vectors)
    for image in image_selections:
        if image.problem or image.xref <= 0:
            raise AreaDeleteError(image.problem or "无法定位所选图片。")
    unique_images = {image.xref: image for image in image_selections}
    plans = []
    for number, image in enumerate(unique_images.values(), start=1):
        def on_progress(value, maximum):
            if progress is not None:
                progress(f"检查图片 {number}/{len(unique_images)}：第 {value}/{maximum} 页", value, maximum)
        plans.append(plan_image_deletion(doc, page_index, image, on_progress))
    return AreaDeletePlan(page_index, len(doc), texts, tuple(plans), len(image_selections), vectors)


def apply_area_deletion(doc, plan: AreaDeletePlan, progress=None) -> None:
    """Revalidate everything first; mutations after that must not dispatch GUI events."""
    if len(doc) != plan.page_count:
        raise AreaDeleteError("文档页数已变化，请重新选择并确认。")
    validate_body_text_blocks(doc, plan.page_index, plan.texts)
    validate_vectors(doc, plan.page_index, plan.vectors)
    for number, approved in enumerate(plan.images, start=1):
        def on_progress(value, maximum):
            if progress is not None:
                progress(f"复核图片 {number}/{len(plan.images)}：第 {value}/{maximum} 页", value, maximum)
        current = plan_image_deletion(doc, plan.page_index, approved.image, on_progress)
        if current != approved:
            raise AreaDeleteError("所选图片的使用范围已变化，请重新确认。")
    # A progress callback may have processed unrelated GUI work. Recheck text at the boundary.
    validate_body_text_blocks(doc, plan.page_index, plan.texts)
    validate_vectors(doc, plan.page_index, plan.vectors)
    touched = False
    completed_texts = completed_images = completed_vectors = 0
    try:
        if plan.texts:
            delete_body_text_blocks(doc, plan.page_index, plan.texts)
            touched = True
            completed_texts = len(plan.texts)
        if plan.vectors:
            delete_vectors(doc, plan.page_index, plan.vectors, validated=not bool(plan.texts))
            touched = True
            completed_vectors = len(plan.vectors)
        for image_plan in plan.images:
            # Text deletion can renumber displayed objects. Use the approved resource xref,
            # without reinterpreting placement numbers after mutation has started.
            touched = True
            doc[plan.page_index].delete_image(image_plan.image.xref)
            completed_images += 1
    except Exception as exc:
        touched = touched or getattr(exc, "touched", False)
        raise AreaDeleteError(f"{exc}\n已完成：正文 {completed_texts} 个，图片对象 {completed_images} 个，图形路径 {completed_vectors} 条。"
                              "若已发生修改，不会自动回滚；尚未写入磁盘。", touched=touched) from None
