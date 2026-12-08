"""Native PDF persistence and mocked routing tests; no application/GUI startup."""
from types import MethodType, SimpleNamespace as NS
from pathlib import Path
from uuid import uuid4
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf as fitz
from PySide6.QtCore import Qt

from app.controllers.group_selection import GroupSelection
from app.controllers.groups_controller import GroupsController
from app.repositories.annotation_repository import AnnotationRepository
from app.services.annotation_groups import AnnotationGroups
from app.services.pdf_annotation_writer import PdfAnnotationWriter


def document():
    doc = fitz.open()
    unused = doc.get_new_xref()
    doc.update_object(unused, "<< /Unreferenced true >>")
    page = doc.new_page()
    root = page.add_freetext_annot((20, 20, 180, 55), "Root note")
    highlight = page.add_highlight_annot(fitz.Rect(20, 80, 180, 95))
    highlight.set_info(content="Highlighted note")
    return doc, root.xref, highlight.xref


def annotation_state(doc):
    page = doc[0]
    return [(a.xref, a.info.get("content"), tuple(a.rect), a.opacity) for a in page.annots()]


class NativeGroupsTests(TestCase):
    def setUp(self):
        self.doc, self.root, self.highlight = document()
        self.addCleanup(lambda: None if self.doc.is_closed else self.doc.close())
        self.repo = AnnotationGroups(self.doc)

    def create(self):
        return self.repo.create(0, self.root, self.highlight)

    def test_full_rewrite_retains_indirect_members_and_ids(self):
        before = annotation_state(self.doc)
        group = self.create()
        self.assertEqual(before, annotation_state(self.doc))
        with fitz.open(stream=self.doc.tobytes(garbage=4, deflate=True), filetype="pdf") as reopened:
            repo = AnnotationGroups(reopened)
            restored = repo.groups()[0]
            self.assertEqual(restored.id, group.id)
            page, root = repo.resolve(restored, restored.root)
            self.assertEqual(root.info["content"], "Root note")
            self.assertEqual(root.type[0], fitz.PDF_ANNOT_FREE_TEXT)
            self.assertEqual(len(list(page.annots())), 2)
            for xref in restored.members:
                self.assertTrue(repo.resolve(restored, xref)[1].info["id"])

    def test_incremental_save_close_reopen_keeps_relations(self):
        path = Path(__file__).resolve().parent / ("groups-test-" + uuid4().hex + ".pdf")
        try:
            self.doc.save(path)
            self.doc.close()
            with fitz.open(path) as live:
                group = AnnotationGroups(live).create(0, self.root, self.highlight)
                live.saveIncr()
            with fitz.open(path) as live:
                repo = AnnotationGroups(live)
                restored = repo.groups()[0]
                self.assertEqual(group.id, restored.id)
                repo.remove_relation(restored.id)
                live.saveIncr()
            with fitz.open(path) as live:
                self.assertFalse(AnnotationGroups(live).groups())
                page = live[0]
                self.assertEqual(len(list(page.annots())), 2)
        finally:
            path.unlink(missing_ok=True)

    def test_deleting_group_or_root_only_removes_relationships(self):
        for member in (None, self.root):
            with self.subTest(member=member):
                group = self.create()
                before = annotation_state(self.doc)
                self.repo.remove_relation(group.id, member)
                self.assertEqual(self.repo.groups(), [])
                self.assertEqual(annotation_state(self.doc), before)

    def test_deleting_ordinary_member_keeps_root_nonempty(self):
        group = self.create()
        before = annotation_state(self.doc)
        self.repo.remove_relation(group.id, self.highlight)
        self.assertEqual(self.repo.groups()[0].members, [self.root])
        self.assertEqual(annotation_state(self.doc), before)

    def test_native_delete_cleans_relation_without_deleting_other_member(self):
        group = self.create()
        page = self.doc[0]
        PdfAnnotationWriter(self.doc).delete_annotation(page, self.highlight)
        self.assertEqual(self.repo.groups()[0].members, [self.root])
        self.assertEqual([a.xref for a in page.annots()], [self.root])
        PdfAnnotationWriter(self.doc).delete_annotation(page, self.root)
        self.assertFalse(self.repo.groups())

    def test_duplicate_membership_rejected_without_writes(self):
        self.create()
        before = self.doc.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):
            self.create()
        self.assertEqual(before, self.doc.tobytes(no_new_id=True))

    def test_invalid_types_and_cross_page_rejected(self):
        with self.assertRaises(ValueError):
            self.repo.create(0, self.highlight, self.root)
        page = self.doc.new_page()
        other = page.add_highlight_annot(fitz.Rect(10, 10, 100, 30))
        with self.assertRaises(ValueError):
            self.repo.create(0, self.root, other.xref)
        self.assertFalse(self.repo.groups())

    def test_preserve_other_pieceinfo_when_converting_direct_dictionary(self):
        catalog = self.doc.pdf_catalog()
        self.doc.xref_set_key(catalog, "PieceInfo", "<< /OtherApp << /Private (Keep me) >> >>")
        self.create()
        self.assertEqual(self.doc.xref_get_key(catalog, "PieceInfo/OtherApp/Private"), ("string", "Keep me"))
        self.assertEqual(self.doc.xref_get_key(catalog, "PieceInfo/PDFNoteReader/LastModified")[0], "string")

    def test_unknown_schema_refuses_group_and_native_deletion(self):
        self.create()
        private = self.repo.storage()
        self.doc.xref_set_key(private, "SchemaVersion", "99")
        before = self.doc.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):
            self.create()
        with self.assertRaises(ValueError):
            PdfAnnotationWriter(self.doc).delete_annotation(self.doc[0], self.root)
        self.assertEqual(before, self.doc.tobytes(no_new_id=True))

    def test_duplicate_native_names_are_repaired_for_new_members(self):
        for xref in (self.root, self.highlight):
            self.doc.xref_set_key(xref, "NM", "(same)")
        group = self.create()
        names = [self.repo.resolve(group, xref)[1].info["id"] for xref in group.members]
        self.assertEqual(len(set(names)), 2)


def controller_for(doc):
    owner = NS(doc=doc, path=Path("sample.pdf"), is_dirty=False)
    pane = NS(document=owner, doc=doc, page_index=0, view_mode="continuous", mark_dirty=Mock(),
              body_text_controller=NS(enabled=False), annotation_model_map={}, selected_annotation_id=None,
              inline_freetext_editor=Mock(), annotation_controller=Mock(), canvas_controller=Mock())
    pane.inline_freetext_editor.is_active.return_value = False
    pane.annotation_controller.confirm_pending_props_text.return_value = True
    controller = NS(window=NS(reading_workspace=NS(active=pane), show_error=Mock()),
                    widget=NS(page=Mock(), doc=Mock()), owner=None, signature=None, page_key=None,
                    doc_loaded=False, blocked=lambda: False, filter_job=None, snapshot=[], displayed=[],
                    applied_query=GroupsController.default_query(), doc_stale=False,
                    snapshot_path="", snapshot_unsaved=False, default_query=GroupsController.default_query)
    for name in ("records", "refresh_context", "load", "resolve_record", "jump", "delete",
                 "cancel_filter", "start_filter", "filter_step", "find", "export", "note_mutation", "has_active_snapshot"):
        setattr(controller, name, MethodType(getattr(GroupsController, name), controller))
    return controller, pane


class GroupsRoutingTests(TestCase):
    def setUp(self):
        self.doc, self.root, self.highlight = document()
        self.addCleanup(self.doc.close)
        self.repo = AnnotationGroups(self.doc)
        self.group = self.repo.create(0, self.root, self.highlight)
        self.controller, self.pane = controller_for(self.doc)
        self.controller.refresh_context()

    def test_member_labels_use_body_text_and_keep_root_name(self):
        page = self.doc[0]
        page.insert_text((20, 92), "Actual PDF words", fontsize=11)
        before = annotation_state(self.doc)
        record = self.controller.records(self.repo)[0]
        root, highlight = record["members"]
        self.assertEqual(record["title"], "Root note")
        self.assertEqual(root["title"], "[root] Root note")
        self.assertEqual(root["app_type"], "freetext")
        self.assertEqual(highlight["title"], "Actual PDF words")
        self.assertEqual(highlight["app_type"], "highlight")
        self.assertIn("Content: Actual PDF words", highlight["info"])
        self.assertEqual(annotation_state(self.doc), before)
        self.assertEqual(page.load_annot(self.highlight).info["content"], "Highlighted note")

    def test_blank_highlight_does_not_display_annotation_comment_as_body_text(self):
        member = self.controller.records(self.repo)[0]["members"][1]
        self.assertEqual(member["title"], "[No highlighted text]")
        self.assertNotIn("Highlighted note", member["title"])

    def test_highlight_extraction_failure_preserves_member_identity(self):
        with patch("app.controllers.groups_controller.highlight_selected_text", side_effect=ValueError("read failed")):
            member = self.controller.records(self.repo)[0]["members"][1]
        self.assertEqual(member["title"], "[No highlighted text]")
        self.assertEqual(member["app_type"], "highlight")
        self.assertTrue(member["uid"])
        self.assertIn("Text extraction failed: read failed", member["info"])

    def test_doc_snapshot_is_only_rebuilt_by_load(self):
        c = self.controller
        with patch("app.controllers.groups_controller.QTimer.singleShot", side_effect=lambda _delay, _parent, callback: callback()):
            c.load()
        c.widget.doc.set_records.reset_mock()
        self.repo.remove_relation(self.group.id, self.highlight)
        c.refresh_context()
        c.widget.doc.set_records.assert_not_called()
        c.widget.doc.stale.show.assert_called()
        with patch("app.controllers.groups_controller.QTimer.singleShot", side_effect=lambda _delay, _parent, callback: callback()):
            c.load()
        records = c.widget.doc.set_records.call_args.args[0]
        self.assertEqual(len(records[0]["members"]), 1)
        c.widget.doc.stale.hide.assert_called()

    def test_stale_member_is_not_resolved_after_removal(self):
        record = self.controller.records(self.repo)[0]["members"][1]
        self.repo.remove_relation(self.group.id, self.highlight)
        with self.assertRaises(ValueError):
            self.controller.resolve_record(record)

    def test_stale_xrefs_resolve_by_identity_after_full_rewrite(self):
        record = self.controller.records(self.repo)[0]["members"][0]
        with fitz.open(stream=self.doc.tobytes(garbage=4), filetype="pdf") as reopened:
            self.pane.doc = self.pane.document.doc = reopened
            _, group, page, annot = self.controller.resolve_record(record)
            self.assertNotEqual(record["member"], annot.xref)
            self.assertEqual(annot.info["content"], "Root note")

    def test_repeat_group_jump_reflashes_root(self):
        record = self.controller.records(self.repo)[0]
        page = self.doc[0]
        model = AnnotationRepository(self.doc).annotation_to_model(0, page.load_annot(self.root))
        self.pane.annotation_model_map[model.id] = model
        self.pane.selected_annotation_id = model.id
        self.controller.jump(record)
        self.controller.jump(record)
        self.assertEqual(self.pane.canvas_controller.annotation_locator.show.call_count, 2)
        self.pane.canvas_controller.scroll_continuous_rect_into_view.assert_not_called()
        self.controller.window.show_error.assert_not_called()

    def test_group_window_delete_never_deletes_native_annotations(self):
        record = self.controller.records(self.repo)[0]
        before = annotation_state(self.doc)
        with patch("app.controllers.groups_controller.QMessageBox.question", return_value=16384):
            self.controller.delete(record)
        self.assertFalse(self.repo.groups())
        self.assertEqual(before, annotation_state(self.doc))
        self.pane.mark_dirty.assert_called_once()
        self.controller.window.show_error.assert_not_called()


class MultiSelectionTests(TestCase):
    def setUp(self):
        root = NS(id="root", page_index=0, app_type="freetext", is_supported=True)
        highlight = NS(id="hl", page_index=0, app_type="highlight", is_supported=True)
        self.pane = NS(doc=NS(is_closed=False), session=object(), page_index=0, view_mode="single", zoom=1,
                       annotation_model_map={"root": root, "hl": highlight}, selected_annotation_id="root",
                       inline_freetext_editor=NS(is_active=lambda: False),
                       is_inline_freetext_editor_hit=lambda _pos: False, body_text_controller=NS(enabled=False),
                       clear_selection_items=Mock(), update_actions=Mock(), refresh_properties_panel=Mock(),
                       statusBar=Mock(), host_window=NS(groups_controller=NS(blocked=lambda: False)))
        self.pane.reading_workspace = NS(active=self.pane)
        self.pane.annotation_controller = Mock()
        self.pane.annotation_controller.confirm_pending_props_text.return_value = True
        self.multi = GroupSelection(self.pane)
        self.pane.annotation_controller.multi = self.multi
        self.multi.draw = Mock()

    def event(self, button=Qt.MouseButton.LeftButton, ctrl=True):
        return NS(button=lambda: button, scenePos=lambda: None,
                  modifiers=lambda: Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier)

    def select_two(self):
        self.pane.annotation_controller.annotation_hit_at_scene_pos.return_value = ("hl", None)
        self.assertTrue(self.multi.press(self.event()))
        self.assertTrue(self.multi.active)

    def test_single_freetext_ctrl_drag_remains_available(self):
        self.pane.annotation_controller.annotation_hit_at_scene_pos.return_value = ("root", None)
        self.assertFalse(self.multi.press(self.event()))
        self.assertFalse(self.multi.active)

    def test_ctrl_click_adds_toggles_and_right_click_retains_multi(self):
        self.select_two()
        self.assertEqual(self.multi.ids, ["root", "hl"])
        self.assertTrue(self.multi.press(self.event(Qt.MouseButton.RightButton, False)))
        self.assertTrue(self.multi.active)
        self.multi.press(self.event())
        self.assertFalse(self.multi.active)
        self.pane.annotation_controller.select_annotation.assert_called_once_with("root")

    def test_normal_click_and_context_change_clear_multi(self):
        self.select_two()
        self.assertFalse(self.multi.press(self.event(ctrl=False)))
        self.assertFalse(self.multi.active)
        self.select_two()
        self.pane.page_index = 1
        self.multi.validate()
        self.assertFalse(self.multi.active)

    def test_cancelled_dirty_text_prompt_preserves_single_selection(self):
        self.pane.annotation_controller.annotation_hit_at_scene_pos.return_value = ("hl", None)
        self.pane.annotation_controller.confirm_pending_props_text.return_value = False
        self.assertTrue(self.multi.press(self.event()))
        self.assertFalse(self.multi.active)
