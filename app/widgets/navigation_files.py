from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QSplitter, QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QVBoxLayout, QWidget,
)

from app.services.ui_contrast import tabbar_contrast_stylesheet


class CompactFileListDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        size.setHeight(QFontMetrics(item_option.font).height() + 2)
        return size


class NavigationFilesWidget(QWidget):
    file_activated = Signal(str)
    file_context_requested = Signal(object, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.current_directory: Path | None = None
        self.recent_tabs = QTabWidget()
        self.recent_directories = self.create_list()
        self.recent_files = self.create_list()
        self.recent_tabs.addTab(self.recent_directories, "最近目录")
        self.recent_tabs.addTab(self.recent_files, "最近文件")
        self.recent_tabs.setCurrentWidget(self.recent_files)

        recent_panel = QWidget()
        recent_layout = QVBoxLayout(recent_panel)
        recent_layout.setContentsMargins(0, 0, 0, 0)
        recent_layout.addWidget(self.recent_tabs)

        current_panel = QWidget()
        current_layout = QVBoxLayout(current_panel)
        current_layout.setContentsMargins(0, 0, 0, 0)
        self.directory_label = QLabel("尚未加载目录")
        self.directory_label.setWordWrap(True)
        self.directory_label.setMinimumWidth(0)
        self.directory_label.setTextFormat(Qt.TextFormat.PlainText)
        self.directory_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        current_layout.addWidget(self.directory_label)
        self.current_files = self.create_list()
        current_layout.addWidget(self.current_files, 1)
        self.count_label = QLabel("双击最近目录，或在阅读 TAB 右键选择“加载同目录文件”。")
        self.count_label.setWordWrap(True)
        current_layout.addWidget(self.count_label)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(recent_panel)
        self.splitter.addWidget(current_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)

        self.recent_directories.itemDoubleClicked.connect(
            lambda item: self.load_directory(Path(item.data(Qt.ItemDataRole.UserRole)))
        )
        for listing in (self.recent_files, self.current_files):
            listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            listing.customContextMenuRequested.connect(
                lambda pos, view=listing: self.file_context_requested.emit(view, pos)
            )
            listing.itemDoubleClicked.connect(
                lambda item: self.file_activated.emit(str(item.data(Qt.ItemDataRole.UserRole)))
            )

    @staticmethod
    def create_list() -> QListWidget:
        listing = QListWidget()
        listing.setMinimumWidth(0)
        listing.setSpacing(0)
        listing.setWordWrap(False)
        listing.setItemDelegate(CompactFileListDelegate(listing))
        listing.setStyleSheet("QListWidget::item { padding: 0px 2px; margin: 0px; }")
        listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        return listing

    @staticmethod
    def replace_items(listing: QListWidget, entries: list[tuple[str, str]]) -> None:
        old_entries = [
            (listing.item(i).text(), listing.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(listing.count())
        ]
        if entries == old_entries:
            return
        current = listing.currentItem()
        selected_path = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        scroll = listing.verticalScrollBar().value()
        listing.clear()
        for label, path in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            listing.addItem(item)
            if path == selected_path:
                listing.setCurrentItem(item)
        listing.verticalScrollBar().setValue(scroll)

    def set_recent_sources(self, directories: list[str], files: list[dict]) -> None:
        self.replace_items(self.recent_directories, [(path, path) for path in directories])
        self.replace_items(self.recent_files, [
            (f"{Path(record['path']).name} - page {int(record.get('last_page_index', 0)) + 1}", record["path"])
            for record in files
        ])

    def load_directory(self, directory: Path) -> bool:
        try:
            directory = directory.resolve()
            files = sorted(
                (path for path in directory.iterdir() if path.suffix.casefold() == ".pdf" and path.is_file()),
                key=lambda path: (path.name.casefold(), path.name),
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Files", f"无法加载目录：\n{directory}\n\n{exc}")
            return False
        # Replace only after a successful scan; an inaccessible directory keeps the previous list.
        self.current_directory = directory
        self.directory_label.setText(str(directory))
        self.current_files.clear()
        self.replace_items(self.current_files, [(path.name, str(path)) for path in files])
        self.count_label.setText(f"{len(files)} 个 PDF 文件（不包含子目录）")
        return True

    def apply_ui_contrast(self, contrast: int) -> None:
        stylesheet = tabbar_contrast_stylesheet(contrast)
        self.recent_tabs.setStyleSheet(stylesheet)
        self.recent_tabs.tabBar().setStyleSheet(stylesheet)
