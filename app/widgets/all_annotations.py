from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QDate, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QHBoxLayout,
    QHeaderView, QLabel, QMenu, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QSpinBox, QSplitter, QTableView, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from app.services.all_annotations_data import effective_opacity, opacity_key, record_key, summary
from app.services.ui_contrast import annotation_table_contrast_stylesheet
from app.widgets.annotation_result_tables import AnnotationResultsTable


COLUMNS = (("Page", "page_index"), ("Type", "type"), ("Color", "color"),
           ("Created", "creation_date_sort"), ("Modified", "modified_date_sort"),
           ("Content", "text"), ("xref", "xref"))


def opacity_sort_key(value):
    return float("inf") if value == "Unknown" else float(value.rstrip("%"))


def color_preview(value, opacity):
    color = QColor(value)
    alpha = effective_opacity(opacity)
    if alpha is None:
        alpha = 1.0
    return QColor(*(round(channel * alpha + 255 * (1 - alpha)) for channel in color.getRgb()[:3]))


class AnnotationRecordsModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.records = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        record = self.records[index.row()]
        key = COLUMNS[index.column()][1]
        value = record.get(key, "")
        if role == Qt.ItemDataRole.UserRole:
            return value
        if role == Qt.ItemDataRole.DecorationRole and key == "color" and value.startswith("#"):
            return color_preview(value, record.get("opacity"))
        if role == Qt.ItemDataRole.ToolTipRole and key == "color":
            return f"{value}; opacity {opacity_key(record.get('opacity'))}. Preview on white."
        if role == Qt.ItemDataRole.DisplayRole:
            if key == "page_index":
                return str(value + 1)
            if key.endswith("_sort"):
                return value or "Unknown"
            # Full text remains available in Info; avoid measuring huge cells.
            return str(value).replace("\n", " ")[:240]
        return None

    def replace(self, records):
        self.beginResetModel()
        self.records = list(records)
        self.endResetModel()

    def append(self, records):
        if not records:
            return
        first = len(self.records)
        self.beginInsertRows(QModelIndex(), first, first + len(records) - 1)
        self.records.extend(records)
        self.endInsertRows()


class AnnotationFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.options = {}
        self.setSortRole(Qt.ItemDataRole.UserRole)

    def filterAcceptsRow(self, row, parent):
        record = self.sourceModel().records[row]
        options = self.options
        for facet, field in (("types", "type"), ("colors", "color")):
            selected = options.get(facet)
            if selected is not None and record[field] not in selected:
                return False
        opacities = options.get("opacities")
        if opacities is not None and (record.get("opacity_key") or opacity_key(record.get("opacity"))) not in opacities:
            return False
        if options.get("pages") and not options["first"] <= record["page_index"] + 1 <= options["last"]:
            return False
        if options.get("dates"):
            date = record.get(options["date_field"] + "_sort", "")[:10]
            if not date or not options["since"] <= date <= options["until"]:
                return False
        return True

    def lessThan(self, left, right):
        a, b = self.sourceModel().data(left, Qt.ItemDataRole.UserRole), self.sourceModel().data(right, Qt.ItemDataRole.UserRole)
        if a == b:
            return record_key(self.sourceModel().records[left.row()]) < record_key(self.sourceModel().records[right.row()])
        return a < b


class FacetButton(QToolButton):
    changed = Signal()

    def __init__(self, label, parent=None, *, color_icons=False, sort_key=None):
        super().__init__(parent)
        self.label, self.selected = label, None
        self.pending_none = False
        self.values = []
        self.color_icons = color_icons
        self.sort_key = sort_key
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.refresh()

    def refresh(self, values=None):
        if values is not None:
            self.values = sorted(values, key=self.sort_key)
        menu = QMenu(self)
        all_action = menu.addAction("All")
        all_action.setCheckable(True)
        all_action.setChecked(self.selected is None and not self.pending_none)
        all_action.triggered.connect(self.choose_all)
        none_action = menu.addAction("None")
        none_action.setCheckable(True)
        none_action.setChecked(self.pending_none or self.selected == set() or self.selected == [])
        none_action.triggered.connect(self.choose_none)
        for value in sorted(set(self.values) | set(self.selected or []), key=self.sort_key):
            checked = not self.pending_none and (self.selected is None or value in self.selected)
            label = f"✓ {value}" if self.color_icons and checked else value
            action = menu.addAction(label)
            if self.color_icons and value.startswith("#"):
                swatch = QPixmap(14, 14)
                swatch.fill(QColor(value))
                action.setIcon(QIcon(swatch))
            action.setCheckable(True)
            action.setChecked(checked)
            action.toggled.connect(lambda checked, item=value: self.choose(item, checked))
        old = self.menu()
        self.setMenu(menu)
        if old is not None:
            old.deleteLater()
        text = "None" if self.pending_none or self.selected == set() or self.selected == [] else (
            "All" if self.selected is None else str(len(self.selected)))
        self.setText(f"{self.label}: {text}")

    def choose_all(self):
        self.selected = None
        self.pending_none = False
        self.refresh()
        self.changed.emit()

    def choose_none(self):
        # Clear menu checks only. Keep the applied selection until an actual
        # choice is made, even if another filter or sort control changes.
        self.pending_none = True
        self.refresh()

    def choose(self, value, checked):
        selected = set() if self.pending_none else (set(self.values) if self.selected is None else set(self.selected))
        if checked:
            selected.add(value)
        else:
            selected.discard(value)
        self.selected = selected
        self.pending_none = False
        self.refresh()
        self.changed.emit()


class AllAnnotationsWidget(QWidget):
    load_requested = Signal()
    cancel_requested = Signal()
    record_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.restoring = False
        self.notice = ""
        self.selected_key = None
        self.file_path = ""
        self.status_text = ""
        self.load_button = QPushButton("Load All")
        self.cancel_button = QPushButton("Cancel")
        self.reset_button = QPushButton("Reset Filters")
        top = QHBoxLayout()
        for button in (self.load_button, self.cancel_button, self.reset_button):
            top.addWidget(button)
        self.types, self.colors = FacetButton("Type"), FacetButton("Color", color_icons=True)
        self.opacities = FacetButton("Opacity", sort_key=opacity_sort_key)
        facets = QHBoxLayout()
        facets.addWidget(self.types)
        facets.addWidget(self.colors)
        facets.addWidget(self.opacities)
        facets.addStretch(1)
        self.pages = QCheckBox("Page")
        self.first, self.last = QSpinBox(), QSpinBox()
        for spin in (self.first, self.last):
            spin.setRange(1, 1)
            spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            spin.setMinimumWidth(0)
        page_row = QHBoxLayout()
        for widget in (self.pages, self.first, QLabel("—"), self.last):
            page_row.addWidget(widget, 1 if widget is self.first or widget is self.last else 0)
        self.dates = QCheckBox("Date")
        self.date_field = QComboBox()
        self.date_field.addItem("Modified", "modified_date")
        self.date_field.addItem("Created", "creation_date")
        self.since, self.until = QDateEdit(QDate(1900, 1, 1)), QDateEdit(QDate.currentDate())
        for edit in (self.since, self.until):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
        date_row = QHBoxLayout()
        date_row.addWidget(self.since)
        date_row.addWidget(self.until)
        date_type = QHBoxLayout()
        date_type.addWidget(self.dates)
        date_type.addWidget(self.date_field)
        self.sort_field, self.order = QComboBox(), QComboBox()
        for index, (title, _key) in enumerate(COLUMNS):
            self.sort_field.addItem(title, index)
        self.order.addItems(["Ascending", "Descending"])
        sort_row = QHBoxLayout()
        sort_row.addWidget(QLabel("Sort"))
        sort_row.addWidget(self.sort_field)
        sort_row.addWidget(self.order)
        self.progress = QProgressBar()
        self.model = AnnotationRecordsModel(self)
        self.proxy = AnnotationFilter(self)
        self.proxy.setSourceModel(self.model)
        self.table = AnnotationResultsTable()
        self.table.setModel(self.proxy)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(self.table.fontMetrics().height() + 6)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((55, 85, 85, 145, 145, 220, 70)):
            self.table.setColumnWidth(column, width)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.general_info = QPlainTextEdit()
        self.general_info.setReadOnly(True)
        for info in (self.general_info, self.info):
            info.setMinimumHeight(60)
        self.info_tabs = QTabWidget()
        self.info_tabs.addTab(self.general_info, "General Info")
        self.info_tabs.addTab(self.info, "Annotation Info")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.info_tabs)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for row in (top, facets, page_row, date_type, date_row, sort_row):
            layout.addLayout(row)
        for widget in (self.progress, splitter):
            layout.addWidget(widget)
        self.load_button.clicked.connect(self.load_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        self.reset_button.clicked.connect(self.reset_filters)
        for button in (self.types, self.colors, self.opacities):
            button.changed.connect(self.apply_filters)
        for check in (self.pages, self.dates):
            check.toggled.connect(self.apply_filters)
        for combo in (self.date_field, self.sort_field, self.order):
            combo.currentIndexChanged.connect(self.apply_filters)
        for spin in (self.first, self.last):
            spin.valueChanged.connect(self.apply_filters)
        for edit in (self.since, self.until):
            edit.dateChanged.connect(self.apply_filters)
        self.table.selectionModel().selectionChanged.connect(self.selection_changed)
        self.table.clicked.connect(self.selection_changed)
        self.apply_ui_contrast(35)
        self.set_busy(False)
        self.apply_filters()

    def options(self):
        return dict(types=None if self.types.selected is None else sorted(self.types.selected),
                    colors=None if self.colors.selected is None else sorted(self.colors.selected),
                    opacities=None if self.opacities.selected is None else sorted(self.opacities.selected, key=opacity_sort_key),
                    pages=self.pages.isChecked(), first=self.first.value(), last=self.last.value(),
                    dates=self.dates.isChecked(), date_field=self.date_field.currentData(),
                    since=self.since.date().toString("yyyy-MM-dd"), until=self.until.date().toString("yyyy-MM-dd"),
                    sort=self.sort_field.currentIndex(), order=self.order.currentIndex())

    def restore_filters(self, options, page_count):
        self.restoring = True
        self.first.setMaximum(max(1, page_count))
        self.last.setMaximum(max(1, page_count))
        self.types.selected = options.get("types")
        self.colors.selected = options.get("colors")
        self.opacities.selected = options.get("opacities")
        self.types.pending_none = self.colors.pending_none = self.opacities.pending_none = False
        self.pages.setChecked(options.get("pages", False))
        self.first.setValue(options.get("first", 1))
        self.last.setValue(options.get("last", max(1, page_count)))
        self.dates.setChecked(options.get("dates", False))
        self.date_field.setCurrentIndex(1 if options.get("date_field") == "creation_date" else 0)
        self.since.setDate(QDate.fromString(options.get("since", "1900-01-01"), "yyyy-MM-dd"))
        self.until.setDate(QDate.fromString(options.get("until", QDate.currentDate().toString("yyyy-MM-dd")), "yyyy-MM-dd"))
        self.sort_field.setCurrentIndex(options.get("sort", 0))
        self.order.setCurrentIndex(options.get("order", 0))
        self.restoring = False
        self.refresh_facets()
        self.apply_filters()

    def reset_filters(self):
        self.restore_filters({}, self.last.maximum())

    def refresh_facets(self):
        self.types.refresh({row["type"] for row in self.model.records})
        self.colors.refresh({row["color"] for row in self.model.records})
        self.opacities.refresh({row.get("opacity_key") or opacity_key(row.get("opacity")) for row in self.model.records})

    def apply_filters(self, *args):
        if self.restoring:
            return
        self.proxy.beginFilterChange()
        self.proxy.options = self.options()
        self.proxy.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        self.proxy.sort(self.sort_field.currentData(), Qt.SortOrder.DescendingOrder if self.order.currentIndex() else Qt.SortOrder.AscendingOrder)
        self.select_key(self.selected_key)

    def set_records(self, records):
        self.restoring = True
        self.model.replace(records)
        self.restoring = False
        self.refresh_facets()
        self.apply_filters()

    def append_records(self, records):
        self.model.append(records)
        self.update_general_info()

    def set_file(self, path):
        self.file_path = str(path) if path else ""
        self.update_general_info()

    def set_status(self, text):
        self.status_text = text
        self.update_general_info()

    def update_general_info(self):
        lines = ["General Info"]
        if self.file_path:
            lines.extend([f"File: {Path(self.file_path).name}", f"Path: {self.file_path}"])
        lines.extend([self.status_text,
                      f"Showing {self.proxy.rowCount()} / Loaded {self.model.rowCount()} annotations",
                      summary(self.model.records)])
        self.general_info.setPlainText("\n".join(lines))

    def set_busy(self, busy):
        self.cancel_button.setEnabled(busy)
        self.load_button.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)

    def current_record(self):
        rows = self.table.selectionModel().selectedRows()
        return self.model.records[self.proxy.mapToSource(rows[0]).row()] if rows else None

    def selection_changed(self, *args):
        self.update_info()
        if not self.restoring and not self.table.mouse_selecting:
            record = self.current_record()
            if record is not None:
                self.selected_key = record_key(record)
            self.record_selected.emit(record)

    def update_info(self):
        self.update_general_info()
        lines = ["Annotation Info", self.notice]
        row = self.current_record()
        if row:
            lines.extend([f"Page: {row['page_index'] + 1}    xref: {row['xref']}",
                          f"Type: {row['type']}    Color: {row['color']}",
                          f"Created: {row.get('creation_date_sort') or 'Unknown'}",
                          f"Modified: {row.get('modified_date_sort') or 'Unknown'}",
                          f"Opacity: {opacity_key(row.get('opacity'))}    Font size: {row['font_size']}",
                          f"Rect: {row['rect']}", "", row["text"]])
        self.info.setPlainText("\n".join(lines))

    def select_key(self, key):
        self.selected_key = key
        self.restoring = True
        try:
            self.notice = ""
            if key is None:
                self.table.clearSelection()
            else:
                source_row = next((i for i, row in enumerate(self.model.records) if record_key(row) == key), None)
                index = self.proxy.mapFromSource(self.model.index(source_row, 0)) if source_row is not None else QModelIndex()
                if index.isValid():
                    self.table.selectRow(index.row())
                else:
                    self.table.clearSelection()
                    self.notice = "Selected annotation is outside the current filter or has not been loaded."
        finally:
            self.restoring = False
        self.update_info()

    def apply_ui_contrast(self, contrast):
        self.table.setStyleSheet(annotation_table_contrast_stylesheet(contrast))
