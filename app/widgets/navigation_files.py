from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QSizePolicy, QSplitter, QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QVBoxLayout, QWidget,
)

from app.services.ui_contrast import file_list_contrast_stylesheet, tabbar_contrast_stylesheet


class ElidedDirectoryLabel(QLabel):
    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text)
        self._update_elision()

    def _update_elision(self) -> None:
        super().setText(self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideMiddle, max(0, self.contentsRect().width())
        ))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elision()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_full_text"):
            self._update_elision()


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
    directory_context_requested = Signal(object, object)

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
        self.directory_label = ElidedDirectoryLabel("尚未加载目录")
        current_layout.addWidget(self.directory_label)
        sort_layout = QHBoxLayout()
        sort_layout.setContentsMargins(0, 0, 0, 0)
        sort_layout.addWidget(QLabel("排序："))
        self.sort_field = QComboBox()
        self.sort_field.addItem("文件名", "name")
        self.sort_field.addItem("修改时间", "modified")
        self.sort_field.addItem("创建时间", "created")
        self.sort_order = QComboBox()
        self.sort_order.addItem("正序", False)
        self.sort_order.addItem("逆序", True)
        sort_layout.addWidget(self.sort_field, 1)
        sort_layout.addWidget(self.sort_order)
        current_layout.addLayout(sort_layout)
        self.current_files = self.create_list()
        current_layout.addWidget(self.current_files, 1)
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        self.count_label.hide()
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
        self.sort_field.currentIndexChanged.connect(self.sort_current_files)
        self.sort_order.currentIndexChanged.connect(self.sort_current_files)

        self.recent_directories.itemDoubleClicked.connect(
            lambda item: self.load_directory(Path(item.data(Qt.ItemDataRole.UserRole)))
        )
        self.recent_directories.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.recent_directories.customContextMenuRequested.connect(
            lambda pos: self.directory_context_requested.emit(self.recent_directories, pos)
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
        listing.setMouseTracking(True)
        listing.viewport().setMouseTracking(True)
        listing.setItemDelegate(CompactFileListDelegate(listing))
        listing.setStyleSheet(file_list_contrast_stylesheet(35))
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
            files = [path for path in directory.iterdir() if path.suffix.casefold() == ".pdf" and path.is_file()]
            entries = self.sorted_file_entries(files)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Files", f"无法加载目录：\n{directory}\n\n{exc}")
            return False
        # Replace only after a successful scan; an inaccessible directory keeps the previous list.
        self.current_directory = directory
        self.directory_label.setText(str(directory))
        self.current_files.clear()
        self.replace_items(self.current_files, entries)
        self.count_label.setText(f"{len(files)} 个 PDF 文件（不包含子目录）")
        self.count_label.show()
        return True

    def sorted_file_entries(self, files: list[Path]) -> list[tuple[str, str]]:
        field = self.sort_field.currentData()

        def key(path):
            name = (path.name.casefold(), path.name)
            if field == "name":
                return name
            info = path.stat()
            timestamp = (info.st_mtime_ns if field == "modified" else
                         getattr(info, "st_birthtime_ns", info.st_ctime_ns))
            return (timestamp, *name)

        ordered = sorted(files, key=key, reverse=bool(self.sort_order.currentData()))
        return [(path.name, str(path)) for path in ordered]

    def sort_current_files(self, _index: int = 0) -> None:
        files = [Path(self.current_files.item(i).data(Qt.ItemDataRole.UserRole))
                 for i in range(self.current_files.count())]
        try:
            entries = self.sorted_file_entries(files)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Files", f"无法读取文件时间，列表顺序未改变：\n\n{exc}")
            return
        self.replace_items(self.current_files, entries)

    def apply_ui_contrast(self, contrast: int) -> None:
        stylesheet = tabbar_contrast_stylesheet(contrast)
        self.recent_tabs.setStyleSheet(stylesheet)
        self.recent_tabs.tabBar().setStyleSheet(stylesheet)
        listing_stylesheet = file_list_contrast_stylesheet(contrast)
        for listing in (self.recent_directories, self.recent_files, self.current_files):
            listing.setStyleSheet(listing_stylesheet)
