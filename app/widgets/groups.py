from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QPushButton,
    QProgressBar, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)
from app.services.icons import group_icon, toolbar_icon
from app.widgets.including_query import IncludingQueryMixin


class GroupsPage(IncludingQueryMixin, QWidget):
    jump_requested = Signal(object)
    delete_requested = Signal(object)
    create_requested = Signal()
    load_requested = Signal()
    search_requested = Signal()
    cancel_requested = Signal()
    export_requested = Signal()
    query_kind = "groups_filter"
    query_title = "Groups Filter Query"
    query_filename = "Groups.Filter.json"

    def __init__(self, document=False, parent=None):
        super().__init__(parent)
        self.document = document
        layout = QVBoxLayout(self)
        if document:
            self.build_query_controls(layout)
            self.export_button = QPushButton("Export")
            self.export_button.setToolTip("Export displayed groups: choose format, content and file name")
            self.query_controls_row.addWidget(self.export_button)
            self.export_button.clicked.connect(self.export_requested)
        top = QHBoxLayout()
        self.load = QPushButton("Load Groups")
        self.load.setToolTip("Reload groups from the current PDF, including current unsaved changes")
        self.load.setVisible(document)
        self.status = QLabel("Click Load Groups to read all groups." if document else "先选中 FreeText，再 Ctrl 单击同页高亮；右键 Create Group。")
        self.status.setWordWrap(True)
        top.addWidget(self.load)
        top.addWidget(self.status, 1)
        layout.addLayout(top)
        if document:
            self.progress = QProgressBar()
            layout.addWidget(self.progress)
            self.set_filter_busy(False, False, False)
        self.stale = QLabel("组数据已改变，请点击 Load Groups 更新。")
        self.stale.setStyleSheet("color: #B00020; font-weight: bold;")
        self.stale.hide()
        layout.addWidget(self.stale)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Group / Annotation", "Page"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setExpandsOnDoubleClick(False)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.info)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        layout.addWidget(split)
        self.load.clicked.connect(self.load_requested)
        self.tree.itemDoubleClicked.connect(lambda item, column: self.jump_requested.emit(item.data(0, Qt.ItemDataRole.UserRole)))
        self.tree.currentItemChanged.connect(self.selected)
        self.tree.customContextMenuRequested.connect(self.menu)

    def set_filter_busy(self, busy, loaded, has_results):
        self.find_button.setEnabled(loaded and not busy)
        self.cancel_button.setEnabled(busy)
        self.export_button.setEnabled(has_results and not busy)
        self.load.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)

    def selected(self, item, previous):
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self.info.setPlainText(data.get("info", "") if data else "")

    def set_records(self, records):
        self.tree.clear()
        self.info.clear()
        for record in records:
            node = QTreeWidgetItem(self.tree, [record["title"], str(record["page"] + 1) if record["page"] is not None else "Missing"])
            node.setIcon(0, group_icon())
            node.setData(0, Qt.ItemDataRole.UserRole, record)
            for member in record["members"]:
                leaf = QTreeWidgetItem(node, [member["title"], str(record["page"] + 1) if record["page"] is not None else "Missing"])
                if member.get("app_type") in {"freetext", "highlight"}:
                    leaf.setIcon(0, toolbar_icon(member["app_type"]))
                leaf.setData(0, Qt.ItemDataRole.UserRole, member)
            node.setExpanded(True)
        self.tree.resizeColumnToContents(0)

    def menu(self, pos):
        item = self.tree.itemAt(pos)
        menu = QMenu(self)
        jump = delete = create = None
        if item is not None:
            self.tree.setCurrentItem(item)
            jump = menu.addAction("跳转到")
            delete = menu.addAction("删除")
        if not self.document:
            create = menu.addAction("Create Group")
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == create:
            self.create_requested.emit()
        elif chosen == jump:
            self.jump_requested.emit(item.data(0, Qt.ItemDataRole.UserRole))
        elif chosen == delete:
            self.delete_requested.emit(item.data(0, Qt.ItemDataRole.UserRole))


class GroupsWidget(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.page = GroupsPage(parent=self)
        self.doc = GroupsPage(document=True, parent=self)
        self.test = QWidget()
        layout = QVBoxLayout(self.test)
        layout.addWidget(QLabel("验证版：Page 创建同页 FreeText＋Highlight 组；Doc 手动 Load Groups。"))
        layout.addStretch()
        self.addTab(self.page, "Page")
        self.addTab(self.doc, "Doc")
        self.addTab(self.test, "Test")
