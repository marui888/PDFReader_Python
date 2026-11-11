from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget


class AreaDeleteDialog(QDialog):
    def __init__(self, plan, thumbnails: tuple[bytes, ...], parent):
        super().__init__(parent)
        self.setWindowTitle("Delete Selected Areas")
        self.resize(660, 620 if plan.images else 380)
        layout = QVBoxLayout(self)
        heading = QLabel(f"删除所选区域？正文 {len(plan.texts)} 个，图片框 {plan.image_selection_count} 个，矢量路径 {len(plan.vectors)} 条，"
                         f"合计涉及 {len(plan.pages)} 页。")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        if plan.texts:
            layout.addWidget(QLabel(f"正文范围：仅当前第 {plan.page_index + 1} 页。"))
            text = QPlainTextEdit("\n\n".join(block.text for block in plan.texts))
            text.setReadOnly(True)
            text.setMaximumHeight(110)
            layout.addWidget(text)
        if plan.vectors:
            layout.addWidget(QLabel(f"矢量图形范围：仅当前第 {plan.page_index + 1} 页；删除后需完整重写保存。"))
        if len(thumbnails) != len(plan.images):
            raise ValueError("图片预览数量与删除范围不一致，本次删除已取消。")
        if plan.images:
            summary = QLabel(f"图片范围：全文，共 {len(plan.images)} 个图片对象，"
                             "同一对象只处理一次；所有引用位置都会不再显示它。")
            summary.setWordWrap(True)
            layout.addWidget(summary)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            content = QWidget()
            pictures = QVBoxLayout(content)
            for number, (image_plan, thumbnail) in enumerate(zip(plan.images, thumbnails), start=1):
                pictures.addWidget(QLabel(f"图片 {number}：涉及 {len(image_plan.pages)} 页，共 {len(image_plan.placements)} 处。"))
                preview = QLabel()
                pixmap = QPixmap()
                if not pixmap.loadFromData(thumbnail, "PNG"):
                    raise ValueError("无法加载图片缩略图，本次删除已取消。")
                preview.setPixmap(pixmap.scaled(560, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
                pictures.addWidget(preview)
                pages = QLabel("页码：" + ", ".join(str(index + 1) for index in image_plan.pages))
                pages.setWordWrap(True)
                pictures.addWidget(pages)
            scroll.setWidget(content)
            layout.addWidget(scroll, 1)
        note = QLabel("不支持 Undo，并清空原有撤销记录。修改先保留在内存中，请手动保存。\n"
                      "退出编辑不会撤销已经执行的删除。")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
        buttons.button(QDialogButtonBox.StandardButton.Yes).setText("删除所选区域")
        buttons.button(QDialogButtonBox.StandardButton.Yes).setAutoDefault(False)
        buttons.button(QDialogButtonBox.StandardButton.No).setText("取消")
        buttons.button(QDialogButtonBox.StandardButton.No).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.No).setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
