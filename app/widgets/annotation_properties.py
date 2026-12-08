from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.anchors import is_anchor_text, references_in_text
from app.models.annotation_model import ANNOTATION_COLORS, QUICK_HIGHLIGHT_COLORS, AnnotationModel
from app.widgets.selected_text_edit import SelectedTextEdit


class AnnotationPropertiesWidget(QWidget):
    def __init__(
        self,
        on_highlight_change: Callable[[tuple[float, float, float], float], None],
        on_highlight_default: Callable[[tuple[float, float, float], float], None],
        on_freetext_change: Callable[[str, int, tuple[float, float, float]], None],
        on_stroked_change: Callable[[tuple[float, float, float], float, float], None],
        on_reference_go: Callable[[str], None] | None = None,
        on_serial_add: Callable[[], None] | None = None,
        on_serial_remove: Callable[[], None] | None = None,
        on_text_apply: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__()
        self.on_highlight_change = on_highlight_change
        self.on_highlight_default = on_highlight_default
        self.on_freetext_change = on_freetext_change
        self.on_stroked_change = on_stroked_change
        self.on_reference_go = on_reference_go
        self.on_serial_add = on_serial_add
        self.on_serial_remove = on_serial_remove
        self.on_text_apply = on_text_apply
        self.model_key = None
        self.text_editor = None
        self.apply_text_button = None
        self.saved_text = ""
        self.resolving_text = False
        self.updating = False
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.layout = QVBoxLayout(self)
        self.show_empty()

    def set_model(
        self,
        model: AnnotationModel | None,
        *,
        default_highlight_color: tuple[float, float, float],
        default_highlight_opacity: float,
        freetext_font_size_min: int,
        freetext_font_size_max: int,
        default_freetext_font_size: int,
        highlight_text: str = "",
        highlight_text_message: str = "",
        model_key=None,
        enable_anchoring: bool = False,
    ) -> None:
        self.enable_anchoring = enable_anchoring
        draft = self.text_editor.toPlainText() if self.model_key == model_key and self.has_pending_text() else None
        self.model_key = model_key
        self.text_editor = None
        self.apply_text_button = None
        self.updating = True
        try:
            self.clear()
            if model is None:
                self.show_empty()
                return

            self.layout.addWidget(self.create_heading_label(f"{model.pdf_type} xref={model.xref}"))
            if not model.is_supported:
                self.layout.addWidget(self.create_heading_label("Unsupported annotation type."))
                self.layout.addStretch()
                return

            form = self.create_form_layout()
            self.layout.addLayout(form)
            if model.app_type == "highlight":
                self.populate_highlight_properties(
                    form, model, default_highlight_color, default_highlight_opacity,
                    highlight_text, highlight_text_message,
                )
            elif model.app_type == "freetext":
                self.populate_freetext_properties(
                    form,
                    model,
                    freetext_font_size_min,
                    freetext_font_size_max,
                    default_freetext_font_size,
                )
                if draft is not None:
                    self.text_editor.setPlainText(draft)
                self.update_text_dirty_state()
            elif model.app_type in {"square", "arrow"}:
                self.populate_stroked_properties(form, model)
            self.layout.addStretch()
        finally:
            self.updating = False

    def has_pending_text(self) -> bool:
        return self.text_editor is not None and self.text_editor.toPlainText() != self.saved_text

    def update_text_dirty_state(self) -> None:
        if self.apply_text_button is not None:
            self.apply_text_button.setEnabled(self.has_pending_text())

    def apply_pending_text(self) -> bool:
        if not self.has_pending_text():
            return True
        text = self.text_editor.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "Apply Text", "FreeText 文本不能为空。")
            return False
        if self.on_text_apply is None or not self.on_text_apply(text):
            return False
        self.saved_text = text
        self.update_text_dirty_state()
        return True

    def confirm_pending_text(self) -> bool:
        if not self.has_pending_text():
            return True
        if self.resolving_text:
            return False
        self.resolving_text = True
        try:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Unapplied FreeText")
            dialog.setText("Text 有尚未应用的修改，是否应用后继续？")
            apply_button = dialog.addButton("应用", QMessageBox.ButtonRole.AcceptRole)
            discard_button = dialog.addButton("放弃", QMessageBox.ButtonRole.DestructiveRole)
            cancel_button = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel_button)
            dialog.exec()
            if dialog.clickedButton() is apply_button:
                return self.apply_pending_text()
            if dialog.clickedButton() is discard_button:
                self.text_editor.setPlainText(self.saved_text)
                self.update_text_dirty_state()
                return True
            return False
        finally:
            self.resolving_text = False

    def show_empty(self) -> None:
        self.layout.addWidget(self.create_heading_label("Select an annotation to edit its properties."))
        self.layout.addStretch()

    def create_heading_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        return label

    def create_form_layout(self) -> QFormLayout:
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        return form

    def constrain_field_width(self, widget: QWidget) -> None:
        widget.setMinimumWidth(40)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def clear(self) -> None:
        self.clear_layout_items(self.layout)

    def clear_layout_items(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            child_layout = item.layout()
            if child_layout is not None:
                self.clear_layout_items(child_layout)
                child_layout.deleteLater()
                continue

            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def populate_highlight_properties(
        self,
        form: QFormLayout,
        model: AnnotationModel,
        default_highlight_color: tuple[float, float, float],
        default_highlight_opacity: float,
        highlight_text: str = "",
        highlight_text_message: str = "",
    ) -> None:
        color_combo = self.create_highlight_color_combo(model.color, "Yellow")
        opacity_spin = QSpinBox()
        self.constrain_field_width(opacity_spin)
        opacity_spin.setRange(5, 100)
        opacity_spin.setKeyboardTracking(False)
        opacity_spin.setSuffix("%")
        opacity_spin.setValue(round((model.opacity if model.opacity is not None else default_highlight_opacity) * 100))
        default_check = QCheckBox("Use these values as Highlight default")
        default_check.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        default_check.setChecked(
            self.color_name_for_tuple(model.color) == self.color_name_for_tuple(default_highlight_color)
            and abs((model.opacity or default_highlight_opacity) - default_highlight_opacity) < 0.01
        )

        form.addRow("Color", color_combo)
        form.addRow("Opacity", opacity_spin)
        form.addRow("", default_check)

        original_text = QPlainTextEdit()
        original_text.setReadOnly(True)
        self.constrain_field_width(original_text)
        original_text.setMinimumHeight(110)
        original_text.setMaximumHeight(260)
        original_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        original_text.setPlainText(highlight_text)
        original_text.setPlaceholderText(
            highlight_text_message or "该高亮区域没有可提取的文字（扫描图片可能需要 OCR）。"
        )
        form.addRow(self.create_heading_label("高亮原文（只读）"))
        form.addRow(original_text)

        def apply() -> None:
            if self.updating:
                return
            color = color_combo.currentData(Qt.ItemDataRole.UserRole)
            if color is None:
                color = QUICK_HIGHLIGHT_COLORS["Yellow"]
            opacity = opacity_spin.value() / 100
            self.on_highlight_change(color, opacity)
            if default_check.isChecked():
                self.on_highlight_default(color, opacity)

        color_combo.currentTextChanged.connect(lambda _text: apply())
        opacity_spin.valueChanged.connect(lambda _value: apply())
        default_check.toggled.connect(lambda checked: apply() if checked else None)

    def create_highlight_color_combo(self, color: tuple | None, fallback_name: str) -> QComboBox:
        combo = QComboBox()
        self.constrain_field_width(combo)
        combo.setIconSize(QPixmap(28, 14).size())
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        selected_name = self.highlight_standard_color_name(color) if color else fallback_name
        if color is not None and selected_name is None:
            custom_color = tuple(float(value) for value in color[:3])
            combo.addItem(self.color_icon(custom_color), "Custom", custom_color)
            selected_name = "Custom"
        for name, value in QUICK_HIGHLIGHT_COLORS.items():
            combo.addItem(self.color_icon(value), name, value)
        combo.setCurrentText(selected_name or fallback_name)
        return combo

    def color_icon(self, color: tuple[float, float, float]) -> QIcon:
        pixmap = QPixmap(28, 14)
        red, green, blue = (max(0, min(255, int(round(channel * 255)))) for channel in color[:3])
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.fillRect(1, 1, 26, 12, QColor(red, green, blue))
        painter.end()
        return QIcon(pixmap)

    def populate_freetext_properties(
        self,
        form: QFormLayout,
        model: AnnotationModel,
        freetext_font_size_min: int,
        freetext_font_size_max: int,
        default_freetext_font_size: int,
    ) -> None:
        text_edit = SelectedTextEdit()
        text_edit.setMinimumWidth(40)
        text_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        text_edit.setPlainText(model.text)
        text_edit.setMinimumHeight(120)
        self.text_editor = text_edit
        self.saved_text = text_edit.toPlainText()
        self.apply_text_button = QPushButton("Apply Text")
        self.apply_text_button.setEnabled(False)
        self.apply_text_button.clicked.connect(self.apply_pending_text)

        font_size_spin = QSpinBox()
        self.constrain_field_width(font_size_spin)
        font_size_spin.setRange(freetext_font_size_min, freetext_font_size_max)
        font_size = round(model.font_size or default_freetext_font_size)
        font_size_spin.setValue(max(freetext_font_size_min, min(freetext_font_size_max, font_size)))

        color_combo = self.create_color_combo(model.color, "Red")
        self.apply_text_edit_color(text_edit, ANNOTATION_COLORS[color_combo.currentText()])
        form.addRow("Text", text_edit)
        form.addRow("", self.apply_text_button)
        form.addRow("Font size", font_size_spin)
        form.addRow("Color", color_combo)
        if self.enable_anchoring:
            self.add_freetext_serial_controls(form, model.text)
            self.add_freetext_references(form, model.text)

        def apply() -> None:
            if self.updating:
                return
            color = ANNOTATION_COLORS[color_combo.currentText()]
            self.apply_text_edit_color(text_edit, color)
            self.on_freetext_change(self.saved_text, font_size_spin.value(), color)

        text_edit.textChanged.connect(self.update_text_dirty_state)
        font_size_spin.valueChanged.connect(lambda _value: apply())
        color_combo.currentTextChanged.connect(lambda _text: apply())

    def add_freetext_serial_controls(self, form: QFormLayout, text: str) -> None:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        add_button = QPushButton("Add Serial Number")
        remove_button = QPushButton("Remove Serial Number")
        has_serial = is_anchor_text(text)
        add_button.setEnabled(not has_serial and self.on_serial_add is not None)
        remove_button.setEnabled(has_serial and self.on_serial_remove is not None)
        add_button.clicked.connect(lambda: self.on_serial_add() if self.on_serial_add is not None else None)
        remove_button.clicked.connect(lambda: self.on_serial_remove() if self.on_serial_remove is not None else None)
        layout.addWidget(add_button)
        layout.addWidget(remove_button)
        form.addRow("Serial", container)

    def add_freetext_references(self, form: QFormLayout, text: str) -> None:
        references = list(dict.fromkeys(references_in_text(text)))
        if not references:
            return

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        for reference in references:
            button = QPushButton(f"Go {reference}")
            button.setEnabled(self.on_reference_go is not None)
            button.clicked.connect(lambda _checked=False, value=reference: self.go_to_reference(value))
            layout.addWidget(button)
        form.addRow("Refs", container)

    def go_to_reference(self, reference: str) -> None:
        if self.on_reference_go is not None:
            self.on_reference_go(reference)

    def populate_stroked_properties(self, form: QFormLayout, model: AnnotationModel) -> None:
        color_combo = self.create_color_combo(model.color, "Red")
        width_spin = QSpinBox()
        self.constrain_field_width(width_spin)
        width_spin.setRange(1, 10)
        width_spin.setValue(max(1, min(10, int(round(model.border_width or 1)))))
        label = "Border width" if model.app_type == "square" else "Line width"
        form.addRow("Stroke color", color_combo)
        form.addRow(label, width_spin)
        opacity_spin = QSpinBox()
        self.constrain_field_width(opacity_spin)
        opacity_spin.setRange(5, 100)
        opacity_spin.setKeyboardTracking(False)
        opacity_spin.setSuffix("%")
        opacity = model.opacity if model.opacity is not None and model.opacity >= 0 else 1.0
        opacity_spin.setValue(round(opacity * 100))
        form.addRow("Opacity", opacity_spin)
        current_color = [model.color or ANNOTATION_COLORS["Red"]]
        current_width = [model.border_width if model.border_width is not None else 1.0]

        def apply() -> None:
            if self.updating:
                return
            self.on_stroked_change(current_color[0], current_width[0], opacity_spin.value() / 100)

        def color_changed(text):
            current_color[0] = ANNOTATION_COLORS[text]
            apply()

        def width_changed(value):
            current_width[0] = value
            apply()

        color_combo.currentTextChanged.connect(color_changed)
        width_spin.valueChanged.connect(width_changed)
        opacity_spin.valueChanged.connect(lambda _value: apply())

    def create_color_combo(self, color: tuple | None, fallback_name: str) -> QComboBox:
        combo = QComboBox()
        self.constrain_field_width(combo)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        combo.addItems(ANNOTATION_COLORS.keys())
        combo.setCurrentText(self.color_name_for_tuple(color) if color else fallback_name)
        return combo

    def apply_text_edit_color(self, text_edit: QPlainTextEdit, color: tuple[float, float, float]) -> None:
        red, green, blue = (max(0, min(255, int(round(channel * 255)))) for channel in color[:3])
        text_edit.setStyleSheet(f"QPlainTextEdit {{ color: #{red:02X}{green:02X}{blue:02X}; }}")

    def insert_text_into_freetext_editor(self, text: str) -> bool:
        text_edit = self.findChild(QPlainTextEdit)
        if text_edit is None or not text_edit.isVisible():
            return False
        text_edit.insertPlainText(text)
        text_edit.setFocus()
        return True

    def color_name_for_tuple(self, color: tuple | None) -> str:
        if not color:
            return "Red"
        best_name = "Red"
        best_distance = float("inf")
        for name, candidate in ANNOTATION_COLORS.items():
            distance = sum((float(color[index]) - candidate[index]) ** 2 for index in range(3))
            if distance < best_distance:
                best_name = name
                best_distance = distance
        return best_name

    def highlight_standard_color_name(self, color: tuple | None) -> str | None:
        if not color:
            return None
        for name, candidate in QUICK_HIGHLIGHT_COLORS.items():
            distance = sum((float(color[index]) - candidate[index]) ** 2 for index in range(3))
            if distance <= 0.0001:
                return name
        return None

    def highlight_color_name_for_tuple(self, color: tuple | None) -> str:
        if not color:
            return "Yellow"
        standard_name = self.highlight_standard_color_name(color)
        if standard_name is not None:
            return standard_name
        best_name = "Yellow"
        best_distance = float("inf")
        for name, candidate in QUICK_HIGHLIGHT_COLORS.items():
            distance = sum((float(color[index]) - candidate[index]) ** 2 for index in range(3))
            if distance < best_distance:
                best_name = name
                best_distance = distance
        return best_name
