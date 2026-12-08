"""Version-one, same-page groups in document-level PDF PieceInfo.

Group nodes are private PDF dictionaries, never page annotations. Membership
uses real indirect references; this module never deletes annotation instances.
"""
from dataclasses import dataclass
from datetime import datetime
import re
from uuid import uuid4

import pymupdf as fitz


APP_KEY = "PDFNoteReader"


def refs(value):
    if not re.fullmatch(r"\[\s*(?:\d+\s+\d+\s+R\s*)*\]", value):
        raise ValueError("Invalid group reference array")
    return [int(n) for n in re.findall(r"(\d+)\s+\d+\s+R", value)]


def ref_array(values):
    return "[" + " ".join(f"{n} 0 R" for n in values) + "]"


def pdf_date():
    now = datetime.now().astimezone()
    offset = now.strftime("%z")
    return now.strftime("D:%Y%m%d%H%M%S") + (offset[:3] + "'" + offset[3:] + "'" if offset else "Z")


@dataclass
class AnnotationGroup:
    xref: int
    id: str
    page_xref: int
    root: int
    members: list[int]
    created: str
    modified: str


class AnnotationGroups:
    def __init__(self, doc):
        self.doc = doc

    def key(self, xref, name):
        return self.doc.xref_get_key(xref, name)

    def child(self, parent, key, create=False):
        kind, value = self.key(parent, key)
        if kind == "xref":
            return int(value.split()[0])
        if kind == "null" and not create:
            return None
        if kind not in {"null", "dict"}:
            raise ValueError(f"Unexpected {key} data; not overwriting it")
        if not create:
            raise ValueError(f"Direct {key} dictionary requires explicit conversion before editing")
        xref = self.doc.get_new_xref()
        self.doc.update_object(xref, value if kind == "dict" else "<< >>")
        self.doc.xref_set_key(parent, key, f"{xref} 0 R")
        return xref

    def storage(self, create=False):
        catalog = self.doc.pdf_catalog()
        # Read paths also support direct dictionaries from other PDF producers.
        kind, value = self.key(catalog, f"PieceInfo/{APP_KEY}/Private")
        if kind == "null" and not create:
            return None
        if not create and kind == "xref":
            private = int(value.split()[0])
        elif not create:
            raise ValueError("Unsupported direct Groups storage; data left unchanged")
        else:
            piece = self.child(catalog, "PieceInfo", True)
            app = self.child(piece, APP_KEY, True)
            private = self.child(app, "Private", True)
        version_kind, version = self.key(private, "SchemaVersion")
        if version_kind == "null" and create:
            self.doc.xref_set_key(private, "SchemaVersion", "1")
            self.doc.xref_set_key(private, "DocumentID", fitz.get_pdf_str(str(uuid4())))
            self.doc.xref_set_key(private, "Groups", "[]")
            self.doc.xref_set_key(private, "RootGroups", "[]")
        elif version != "1":
            raise ValueError("Unsupported Groups schema version; data left unchanged")
        return private

    def groups(self):
        private = self.storage()
        if private is None:
            return []
        kind, value = self.key(private, "Groups")
        if kind != "array":
            raise ValueError("Missing Groups array")
        result = []
        for xref in refs(value):
            values = {k: self.key(xref, k) for k in ("GroupID", "Page", "RootMember", "Children", "CreatedAt", "ModifiedAt")}
            if (values["GroupID"][0] != "string" or values["Page"][0] != "xref"
                    or values["RootMember"][0] != "xref" or values["Children"][0] != "array"):
                raise ValueError("Invalid group node; data left unchanged")
            members = refs(values["Children"][1])
            root = int(values["RootMember"][1].split()[0])
            if not members or root not in members or len(members) != len(set(members)):
                raise ValueError("Invalid group membership")
            result.append(AnnotationGroup(xref, values["GroupID"][1], int(values["Page"][1].split()[0]),
                                          root, members, values["CreatedAt"][1], values["ModifiedAt"][1]))
        if len({g.id for g in result}) != len(result):
            raise ValueError("Duplicate GroupID")
        return result

    def page_index(self, group):
        if not hasattr(self, "_page_map"):
            self._page_map = {self.doc.page_xref(i): i for i in range(len(self.doc))}
        return self._page_map.get(group.page_xref)

    def resolve(self, group, xref):
        index = self.page_index(group)
        if index is None:
            raise ValueError("The group's page no longer exists")
        page = self.doc[index]
        if xref not in {entry[0] for entry in page.annot_xrefs()}:
            raise ValueError("The group member no longer exists")
        annot = page.load_annot(xref)
        if annot is None:
            raise ValueError("The group member is unavailable")
        return page, annot

    def write_groups(self, groups):
        private = self.storage(True)
        array = ref_array([g.xref for g in groups])
        self.doc.xref_set_key(private, "Groups", array)
        self.doc.xref_set_key(private, "RootGroups", array)  # Version one has no nested groups.
        date = fitz.get_pdf_str(pdf_date())
        piece = self.child(self.doc.pdf_catalog(), "PieceInfo", True)
        app = self.child(piece, APP_KEY, True)
        self.doc.xref_set_key(app, "LastModified", date)
        self.doc.xref_set_key(self.doc.pdf_catalog(), "LastModified", date)

    def create(self, page_index, root, highlight):
        groups = self.groups()
        page = self.doc[page_index]
        present = {item[0] for item in page.annot_xrefs()}
        if root == highlight or not {root, highlight} <= present:
            raise ValueError("Select two distinct annotations on the same page")
        a, b = page.load_annot(root), page.load_annot(highlight)
        if a.type[0] != fitz.PDF_ANNOT_FREE_TEXT or b.type[0] != fitz.PDF_ANNOT_HIGHLIGHT:
            raise ValueError("Create Group requires one FreeText and one Highlight")
        if any(root in g.members or highlight in g.members for g in groups):
            raise ValueError("An annotation already belongs to a group")
        self.storage(True)
        identifiers = [self.doc.xref_get_key(xref, "NM")[1] for xref in present]
        for annot in (a, b):
            if not annot.info.get("id") or identifiers.count(annot.info["id"]) > 1:
                self.doc.xref_set_key(annot.xref, "NM", fitz.get_pdf_str(str(uuid4())))
        xref, identifier, date = self.doc.get_new_xref(), str(uuid4()), pdf_date()
        self.doc.update_object(xref, "<< /NodeType /AnnotationGroup "
                               f"/GroupID {fitz.get_pdf_str(identifier)} /Page {page.xref} 0 R "
                               f"/RootMember {root} 0 R /Children {ref_array([root, highlight])} "
                               f"/CreatedAt {fitz.get_pdf_str(date)} /ModifiedAt {fitz.get_pdf_str(date)} >>")
        group = AnnotationGroup(xref, identifier, page.xref, root, [root, highlight], date, date)
        self.write_groups(groups + [group])
        return group

    def remove_relation(self, identifier, member=None):
        groups = self.groups()
        group = next((g for g in groups if g.id == identifier), None)
        if group is None:
            raise ValueError("This group no longer exists. Click Load Groups to refresh")
        if member is None or member == group.root:
            groups.remove(group)
        else:
            if member not in group.members:
                raise ValueError("This membership no longer exists. Click Load Groups to refresh")
            group.members.remove(member)
            self.doc.xref_set_key(group.xref, "Children", ref_array(group.members))
            self.doc.xref_set_key(group.xref, "ModifiedAt", fitz.get_pdf_str(pdf_date()))
        self.write_groups(groups)

    def annotation_deleted(self, page_index, xref):
        groups = self.groups()
        page_xref = self.doc.page_xref(page_index)
        for group in list(groups):
            if group.page_xref == page_xref and xref in group.members:
                self.remove_relation(group.id, xref)
