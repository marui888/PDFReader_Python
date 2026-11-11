from __future__ import annotations

import re
from math import isfinite
from uuid import uuid4

import pymupdf as fitz

from app.services.pdf_annotation_writer import PdfAnnotationWriter
from app.services.all_annotations_data import note_annotation_page


FREETEXT_MIME = "application/x-pdfreader-freetext"


def transfer_freetext(source_doc, source_page_index, xref, target_doc, target_page_index, rect):
    """Graft an independent annotation and its resources without changing pages."""
    source_page, page = source_doc[source_page_index], target_doc[target_page_index]
    source = source_page.load_annot(xref)
    if source is None or source.type[0] != fitz.PDF_ANNOT_FREE_TEXT:
        raise ValueError("The copied object is not a FreeText annotation.")
    if not target_doc.permissions & fitz.PDF_PERM_ANNOTATE:
        raise ValueError("This PDF does not allow annotation changes.")
    if rect.is_empty or rect.is_infinite:
        raise ValueError("Invalid paste rectangle.")
    source_rect = fitz.Rect(source.rect)
    target = page.add_freetext_annot(rect, " ")
    new_xref = target.xref
    try:
        # Graft PDF objects through MuPDF rather than replacing reference-like
        # strings: annotation text itself can contain strings such as '12 0 R'.
        native = fitz.mupdf
        dictionary = native.pdf_copy_dict(native.pdf_load_object(fitz._as_pdf_document(source_doc), xref))
        for key in ("P", "Popup", "IRT", "Parent", "StructParent", "StructParents"):
            native.pdf_dict_dels(dictionary, key)
        destination = fitz._as_pdf_document(target_doc)
        graft_map = native.pdf_new_graft_map(destination)
        imported = native.pdf_graft_mapped_object(graft_map, dictionary)
        native.pdf_update_object(destination, new_xref, imported)
        target_doc.xref_set_key(new_xref, "P", f"{page.xref} 0 R")
        target_doc.xref_set_key(new_xref, "NM", fitz.get_pdf_str(f"copy-{uuid4()}"))
        target = page.load_annot(new_xref)
        target.set_rect(rect)
        cl_type, callout = source_doc.xref_get_key(xref, "CL")
        if cl_type == "array":
            values = [float(v) for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", callout)]
            if len(values) in (4, 6):
                shifted = []
                for index in range(0, len(values), 2):
                    point = fitz.Point(values[index:index + 2]) * source_page.transformation_matrix
                    point += rect.tl - source_rect.tl
                    point *= ~page.transformation_matrix
                    shifted.extend((point.x, point.y))
                target_doc.xref_set_key(new_xref, "CL", "[" + " ".join(f"{v:g}" for v in shifted) + "]")
        writer = PdfAnnotationWriter(target_doc)
        now = writer.pdf_date_now()
        writer.set_pdf_date_key(new_xref, "CreationDate", now)
        writer.set_pdf_date_key(new_xref, "M", now)
        note_annotation_page(target_doc, target_page_index)
        return new_xref
    except Exception:
        target = page.load_annot(new_xref)
        if target is not None:
            page.delete_annot(target)
        raise


def serialize_freetext(doc, page_index, xref) -> bytes:
    """Keep a self-contained PDF snapshot, independent of the live document."""
    page = doc[page_index]
    source = page.load_annot(xref)
    if source is None or source.type[0] != fitz.PDF_ANNOT_FREE_TEXT:
        raise ValueError("The source FreeText no longer exists.")
    # Some readable PDFs have a CropBox outside their MediaBox. Reapplying
    # those boxes through set_cropbox() is rejected by MuPDF. The snapshot only
    # needs a valid canvas, not the source's raw boxes: transfer_freetext maps
    # annotation and callout coordinates between the two page transforms.
    bounds = page.rect * page.derotation_matrix
    if not all(isfinite(value) and value > 0 for value in (bounds.width, bounds.height)):
        raise ValueError("The PDF page has no valid visible area for copying FreeText.")
    with fitz.open() as snapshot:
        target = snapshot.new_page(width=bounds.width, height=bounds.height)
        target.set_rotation(page.rotation)
        transfer_freetext(doc, page_index, xref, snapshot, 0, fitz.Rect(source.rect))
        return snapshot.tobytes(garbage=4, deflate=True)


def paste_freetext(doc, page_index, data: bytes, point, *, centered=False) -> tuple[int, str]:
    with fitz.open(stream=data, filetype="pdf") as snapshot:
        if snapshot.page_count != 1:
            raise ValueError("Invalid FreeText clipboard data.")
        page = snapshot[0]
        annotations = list(page.annots() or [])
        if len(annotations) != 1 or annotations[0].type[0] != fitz.PDF_ANNOT_FREE_TEXT:
            raise ValueError("Invalid FreeText clipboard data.")
        source = annotations[0]
        width, height = source.rect.width, source.rect.height
        bounds = doc[page_index].rect * doc[page_index].derotation_matrix
        x, y = point
        if centered:
            x, y = x - width / 2, y - height / 2
        x = max(bounds.x0, min(x, bounds.x1 - width))
        y = max(bounds.y0, min(y, bounds.y1 - height))
        rect = fitz.Rect(x, y, x + width, y + height)
        text = source.info.get("content", "")
        return transfer_freetext(snapshot, 0, source.xref, doc, page_index, rect), text


def copy_freetext(doc: fitz.Document, page_index: int, xref: int, rect: fitz.Rect) -> int:
    """Duplicate a FreeText on its page, keeping its appearance independent."""
    page = doc[page_index]
    source = page.load_annot(xref)
    if source is None or source.type[0] != fitz.PDF_ANNOT_FREE_TEXT:
        raise ValueError("The source FreeText no longer exists.")
    if not doc.permissions & fitz.PDF_PERM_ANNOTATE:
        raise ValueError("This PDF does not allow annotation changes.")
    if rect.is_empty or rect.is_infinite:
        raise ValueError("Invalid copy rectangle.")

    # Seed a new entry in /Annots, then copy the original PDF dictionary so
    # external fonts, rich text, alignment, opacity and Foxit keys survive.
    target = page.add_freetext_annot(rect, " ")
    new_xref = target.xref
    try:
        doc.update_object(new_xref, doc.xref_object(xref))
        for key in ("Popup", "IRT", "Parent", "StructParent", "StructParents"):
            doc.xref_set_key(new_xref, key, "null")
        doc.xref_set_key(new_xref, "P", f"{page.xref} 0 R")
        doc.xref_set_key(new_xref, "NM", fitz.get_pdf_str(f"copy-{uuid4()}"))

        # Appearance dictionaries may be indirect or contain named states.
        # Copy their containers and streams, sharing read-only font resources.
        cloned = {}

        def clone_appearance(reference: str) -> str:
            def replace(match):
                original = int(match.group(1))
                if original not in cloned:
                    duplicate = doc.get_new_xref()
                    cloned[original] = duplicate
                    doc.update_object(duplicate, "<<>>")
                    if doc.xref_is_stream(original):
                        doc.update_object(duplicate, doc.xref_object(original))
                        doc.update_stream(duplicate, doc.xref_stream(original))
                    else:
                        doc.update_object(duplicate, clone_appearance(doc.xref_object(original)))
                return f"{cloned[original]} 0 R"
            return re.sub(r"(\d+)\s+\d+\s+R\b", replace, reference)

        ap_type, appearance = doc.xref_get_key(xref, "AP")
        if ap_type != "null":
            doc.xref_set_key(new_xref, "AP", clone_appearance(appearance))
        target = page.load_annot(new_xref)
        source_rect = fitz.Rect(source.rect)
        target.set_rect(rect)
        # Callout coordinates are stored in PDF coordinates, unlike Annot.rect.
        cl_type, callout = doc.xref_get_key(xref, "CL")
        if cl_type == "array":
            values = [float(v) for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", callout)]
            if len(values) in (4, 6):
                inverse = ~page.transformation_matrix
                before = source_rect.tl * inverse
                after = rect.tl * inverse
                shifted = [v + (after.x - before.x if i % 2 == 0 else after.y - before.y)
                           for i, v in enumerate(values)]
                doc.xref_set_key(new_xref, "CL", "[" + " ".join(f"{v:g}" for v in shifted) + "]")
        writer = PdfAnnotationWriter(doc)
        now = writer.pdf_date_now()
        writer.set_pdf_date_key(new_xref, "CreationDate", now)
        writer.set_pdf_date_key(new_xref, "M", now)
        # Preserve the copied appearance; update() would regenerate it.
        note_annotation_page(doc, page_index)
        return new_xref
    except Exception:
        target = page.load_annot(new_xref)
        if target is not None:
            page.delete_annot(target)
        raise
