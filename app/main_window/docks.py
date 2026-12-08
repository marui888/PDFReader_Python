from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.pdf_audit import format_quick_audit_report, quick_audit_current_page_annotations
from app.services.pdf_text_extract import highlight_selected_text
from app.widgets.annotation_list import AnnotationListWidget
from app.widgets.all_annotations import AllAnnotationsWidget
from app.widgets.syntax_analysis import TextAnalysisWidget
from app.widgets.annotation_properties import AnnotationPropertiesWidget
from app.widgets.annotation_search import AnnotationSearchWidget
from app.widgets.freetext_batch import FreeTextBatchWidget
from app.widgets.navigation import NavigationWidget
from app.widgets.dock_scroll import set_scrollable_dock_content


def show_current_page_annotations(window) -> None:
    window = getattr(window, "host_window", window)
    if window.annotations_dock is None:
        window.annotations_dock = QDockWidget("Annotations", window)
        if hasattr(window, "show_annotations_action"):
            window.annotations_dock.visibilityChanged.connect(window.show_annotations_action.setChecked)
        window.annotations_dock.setMinimumWidth(40)
        window.annotations_dock.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        window.annotations_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        window.annotations_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )

        window.annotations_tabs = QTabWidget()
        window.annotations_tabs.setMinimumWidth(40)
        window.annotations_tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        window.annotations_tabs.setTabPosition(QTabWidget.TabPosition.North)

        annotation_list_page = QWidget()
        annotation_list_layout = QVBoxLayout(annotation_list_page)
        annotation_list_layout.setContentsMargins(0, 0, 0, 0)
        annotation_list_layout.setSpacing(4)
        annotation_list_splitter = QSplitter(Qt.Orientation.Vertical)

        window.annotations_table = AnnotationListWidget(window.rect_text, window.annotation_note)
        window.annotations_table.itemSelectionChanged.connect(window.on_annotations_table_selection_changed)
        window.annotations_table.itemClicked.connect(lambda _item: window.on_annotations_table_selection_changed())
        window.quick_audit_text = QPlainTextEdit()
        window.quick_audit_text.setReadOnly(True)
        window.quick_audit_text.setMinimumHeight(80)
        window.quick_audit_text.setPlaceholderText("Quick Audit")
        annotation_list_splitter.addWidget(window.annotations_table)
        annotation_list_splitter.addWidget(window.quick_audit_text)
        annotation_list_splitter.setStretchFactor(0, 4)
        annotation_list_splitter.setStretchFactor(1, 1)
        annotation_list_layout.addWidget(annotation_list_splitter)

        window.properties_page = AnnotationPropertiesWidget(
            window.on_highlight_property_change,
            window.on_highlight_default_change,
            window.on_freetext_property_change,
            window.on_stroked_property_change,
            window.go_to_anchor_reference_by_name,
            window.add_serial_number_to_selected_freetext,
            window.remove_serial_number_from_selected_freetext,
            on_text_apply=lambda text: window.reading_workspace.active.annotation_controller.apply_props_text(text),
        )
        window.batch_freetext_widget = FreeTextBatchWidget(window)
        window.batch_freetext_widget.search_requested.connect(window.find_batch_freetext)
        window.batch_freetext_widget.result_activated.connect(window.jump_to_batch_freetext_result)
        window.batch_freetext_widget.replace_selected_requested.connect(window.replace_selected_batch_freetext)
        window.batch_freetext_widget.replace_all_requested.connect(window.replace_all_batch_freetext)
        window.batch_freetext_widget.replace_preview_requested.connect(window.preview_replace_all_batch_freetext)
        window.batch_freetext_widget.regex_help_requested.connect(window.show_regex_help)
        window.batch_freetext_widget.delete_selected_requested.connect(window.delete_selected_batch_freetext_match)
        window.batch_freetext_widget.add_selected_requested.connect(window.add_selected_batch_freetext)
        window.batch_freetext_widget.delete_selected_annotation_requested.connect(
            window.delete_selected_batch_freetext_annotation
        )
        window.batch_freetext_widget.delete_all_annotations_requested.connect(window.delete_all_batch_freetext_annotations)

        window.annotations_tabs.addTab(annotation_list_page, "Anno")
        window.annotations_tabs.addTab(window.properties_page, "Props")
        window.annotations_tabs.addTab(window.batch_freetext_widget, "FreeText")
        window.all_annotations_widget = AllAnnotationsWidget(window)
        window.annotations_tabs.addTab(window.all_annotations_widget, "All Annotations")
        window.all_annotations_controller.bind(window.all_annotations_widget)
        window.annotations_tabs.setCurrentWidget(window.properties_page)
        window.annotations_tabs.setTabToolTip(0, "Annotation List")
        window.annotations_tabs.setTabToolTip(1, "Properties")
        window.annotations_tabs.setTabToolTip(2, "Batch FreeText")
        window.annotations_tabs.setTabToolTip(3, "All annotations in the active PDF; click Load All to read")
        set_scrollable_dock_content(window.annotations_dock, window.annotations_tabs)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, window.annotations_dock)
        window.resizeDocks([window.annotations_dock], [220], Qt.Orientation.Horizontal)
        window.apply_ui_contrast()

    window.show_dock(window.annotations_dock)
    refresh_annotations_table(window)
    refresh_properties_panel(window)


def show_text_analysis(window) -> None:
    if window.text_analysis_dock is None:
        dock = window.text_analysis_dock = QDockWidget("Full Text Search", window)
        dock.setObjectName("text_search_and_analysis_dock")
        dock.setMinimumWidth(40)
        dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        panel = window.text_analysis_widget = TextAnalysisWidget(window)
        set_scrollable_dock_content(dock, panel)
        window.text_search_widget = panel.text
        window.text_search_controller.bind(window.text_search_widget)
        window.syntax_analysis_controller.bind(panel)
        dock.visibilityChanged.connect(window.show_text_analysis_action.setChecked)
        dock.visibilityChanged.connect(window.syntax_analysis_controller.dock_visibility_changed)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        if window.annotations_dock is not None and not window.annotations_dock.isFloating():
            window.tabifyDockWidget(window.annotations_dock, dock)
        window.apply_ui_contrast()
    window.show_dock(window.text_analysis_dock)


def refresh_properties_panel(window) -> None:
    if window.properties_page is None:
        return
    multi = getattr(window.annotation_controller, "multi", None)
    window.properties_page.setEnabled(not (multi is not None and multi.active))
    if multi is not None and multi.active:
        return

    model = window.annotation_model_map.get(window.selected_annotation_id) if window.selected_annotation_id else None
    model_key = (id(window.reading_workspace.active), id(window.doc), model.page_index, model.xref) if model else None
    if (window.properties_page.has_pending_text() and window.properties_page.model_key != model_key
            and (window.applying_property_change or window.updating_scene_selection)):
        # Rendering temporarily clears the scene selection before restoring it.
        return
    highlight_text = ""
    highlight_text_message = ""
    if model is not None and model.app_type == "highlight":
        try:
            if window.doc is None or window.doc.is_closed:
                highlight_text_message = "PDF 未打开，无法读取高亮原文。"
            else:
                # In continuous/split views the selected annotation can be on a
                # different page from the viewport-center/current page indicator.
                page = window.doc[model.page_index]
                highlight_text = highlight_selected_text(page, model)
        except Exception as exc:
            highlight_text_message = "无法提取该高亮区域的原文。"
            window.log_debug(f"Props Highlight text extraction failed: page={model.page_index + 1} "
                             f"xref={model.xref}: {exc}")
    window.properties_page.set_model(
        model,
        default_highlight_color=window.default_highlight_color,
        default_highlight_opacity=window.default_highlight_opacity,
        freetext_font_size_min=window.freetext_font_size_min,
        freetext_font_size_max=window.freetext_font_size_max,
        default_freetext_font_size=window.document_freetext_font_size,
        highlight_text=highlight_text,
        highlight_text_message=highlight_text_message,
        model_key=model_key,
        enable_anchoring=window.enable_anchoring,
    )
    window.all_annotations_controller.sync_selection()


def refresh_annotations_table(window) -> None:
    window.annotation_controller.refresh_annotations_table()
    refresh_quick_audit(window)
    if hasattr(window, "all_annotations_controller"):
        window.all_annotations_controller.refresh_context()
    if hasattr(window, "text_search_controller"):
        window.text_search_controller.refresh_context()
    if hasattr(window, "syntax_analysis_controller"):
        window.syntax_analysis_controller.refresh_context()
    multi = getattr(window.annotation_controller, "multi", None)
    if multi is not None:
        multi.validate()
    if hasattr(window, "groups_controller"):
        window.groups_controller.refresh_context()


def refresh_quick_audit(window) -> None:
    if getattr(window, "quick_audit_text", None) is None:
        return
    report = quick_audit_current_page_annotations(
        window.doc,
        window.page_index,
        detailed=window.quick_audit_detailed,
    )
    window.quick_audit_text.setPlainText(format_quick_audit_report(report))


def show_debug_log(window) -> None:
    if window.debug_log_dock is None:
        window.debug_log_dock = QDockWidget("Debug Log", window)
        window.debug_log_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        window.debug_log_text = QPlainTextEdit()
        window.debug_log_text.setReadOnly(True)
        window.debug_log_text.setPlaceholderText("Debug log is empty.")
        window.debug_log_text.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        window.debug_log_text.customContextMenuRequested.connect(
            lambda pos: show_debug_log_context_menu(window, pos)
        )
        window.debug_log_dock.setWidget(window.debug_log_text)
        window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, window.debug_log_dock)

    refresh_debug_log(window)
    window.show_dock(window.debug_log_dock)


def show_debug_log_context_menu(window, pos) -> None:
    editor = window.debug_log_text
    menu = editor.createStandardContextMenu()
    menu.addSeparator()
    clear_action = menu.addAction("Clear")
    clear_action.setEnabled(bool(window.debug_log))
    try:
        if menu.exec(editor.viewport().mapToGlobal(pos)) == clear_action:
            window.debug_log.clear()
            refresh_debug_log(window)
    finally:
        menu.deleteLater()


def refresh_debug_log(window) -> None:
    if window.debug_log_text is None:
        return
    text = "\n".join(window.debug_log)
    window.debug_log_text.setPlainText(text)
    scrollbar = window.debug_log_text.verticalScrollBar()
    scrollbar.setValue(scrollbar.maximum())


def show_text_report(window, title: str, text: str) -> None:
    dialog = QDialog(window)
    dialog.setWindowTitle(title)
    dialog.resize(760, 560)
    layout = QVBoxLayout(dialog)
    text_edit = QPlainTextEdit()
    text_edit.setReadOnly(True)
    text_edit.setPlainText(text)
    layout.addWidget(text_edit)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()


def show_index_database_info(window) -> None:
    if window.index_database_info_dock is None:
        window.index_database_info_dock = QDockWidget("Index Database Info", window)
        window.index_database_info_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        window.index_database_info_text = QPlainTextEdit()
        window.index_database_info_text.setReadOnly(True)
        window.index_database_info_dock.setWidget(window.index_database_info_text)
        window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, window.index_database_info_dock)

    window.show_dock(window.index_database_info_dock)


def show_annotation_search(window) -> None:
    if window.annotation_search_dock is None:
        window.annotation_search_dock = QDockWidget("Search Annotations", window)
        window.annotation_search_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        window.annotation_search_widget = AnnotationSearchWidget(window)
        window.annotation_search_widget.set_page_size(window.search_page_size)
        window.annotation_search_widget.set_search_rule_storage(
            window.search_rules_dir(),
            window.recent_search_rule_files,
            window.update_recent_search_rule_files,
        )
        window.annotation_search_widget.search_requested.connect(window.search_annotations)
        window.annotation_search_widget.result_activated.connect(window.jump_to_search_result)
        window.annotation_search_widget.maximize_requested.connect(window.toggle_search_dock_maximized)
        window.annotation_search_dock.setWidget(window.annotation_search_widget)
        window.annotation_search_dock.topLevelChanged.connect(window.on_search_dock_top_level_changed)
        window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, window.annotation_search_dock)
        window.apply_ui_contrast()

    window.show_dock(window.annotation_search_dock)


def update_search_dock_maximize_state(window) -> None:
    if window.annotation_search_dock is None or window.annotation_search_widget is None:
        return
    floating = window.annotation_search_dock.isFloating()
    maximized = bool(floating and window.annotation_search_maximized)
    window.annotation_search_widget.set_maximize_state(floating, maximized)


def toggle_search_dock_maximized(window) -> None:
    if window.annotation_search_dock is None or window.annotation_search_widget is None:
        return
    if not window.annotation_search_dock.isFloating():
        update_search_dock_maximize_state(window)
        return

    if window.annotation_search_maximized:
        if window.annotation_search_restore_geometry is not None:
            window.annotation_search_dock.restoreGeometry(window.annotation_search_restore_geometry)
        window.annotation_search_dock.showNormal()
        window.annotation_search_maximized = False
    else:
        window.annotation_search_restore_geometry = window.annotation_search_dock.saveGeometry()
        window.annotation_search_dock.showNormal()
        screen = window.annotation_search_dock.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            frame = window.annotation_search_dock.frameGeometry()
            client = window.annotation_search_dock.geometry()
            left = client.left() - frame.left()
            top = client.top() - frame.top()
            right = frame.right() - client.right()
            bottom = frame.bottom() - client.bottom()
            window.annotation_search_dock.setGeometry(available.adjusted(left, top, -right, -bottom))
        window.annotation_search_maximized = True
    update_search_dock_maximize_state(window)


def show_navigation(window) -> None:
    window = getattr(window, "host_window", window)
    if window.navigation_dock is None:
        window.navigation_dock = QDockWidget("Navigation", window)
        if hasattr(window, "show_navigation_action"):
            window.navigation_dock.visibilityChanged.connect(window.show_navigation_action.setChecked)
        window.navigation_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        window.navigation_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        window.navigation_widget = NavigationWidget(window)
        window.navigation_widget.files_widget.set_recent_sources(window.recent_directories, window.recent_files)
        window.navigation_widget.files_widget.file_activated.connect(
            lambda path: window.open_recent_pdf(Path(path))
        )
        window.navigation_widget.files_widget.file_context_requested.connect(window.pdf_file_controller.show_context_menu)
        window.navigation_widget.files_widget.directory_context_requested.connect(
            window.pdf_file_controller.show_directory_context_menu
        )
        window.navigation_widget.bookmark_activated.connect(window.go_to_bookmark)
        window.navigation_widget.anchor_activated.connect(window.go_to_anchor)
        window.navigation_widget.anchor_insert_requested.connect(window.insert_anchor_reference)
        window.navigation_widget.reference_source_activated.connect(window.go_to_anchor_reference_source)
        window.navigation_widget.anchors_refresh_requested.connect(window.refresh_navigation_anchors)
        window.navigation_dock.setWidget(window.navigation_widget)
        window.navigation_dock.setMinimumWidth(40)
        window.navigation_widget.setMinimumWidth(40)
        window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, window.navigation_dock)
        window.resizeDocks([window.navigation_dock], [180], Qt.Orientation.Horizontal)
        window.apply_ui_contrast()

    window.show_dock(window.navigation_dock)
