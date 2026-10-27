from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout


class ImageDeleteDialog(QDialog):
    def __init__(self, plan, thumbnail: bytes, parent):
        super().__init__(parent)
        self.setWindowTitle("Delete Image from Document")
        self.resize(620, 440)
        layout = QVBoxLayout(self)
        heading = QLabel(f"删除全文中共用的这张图片？涉及 {len(plan.pages)} 页，共 {len(plan.placements)} 处。")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        preview = QLabel()
        pixmap = QPixmap()
        if not pixmap.loadFromData(thumbnail, "PNG"):
            raise ValueError("无法加载图片缩略图，本次删除已取消。")
        preview.setPixmap(pixmap.scaled(560, 240, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(preview)
        note = QLabel("这不是仅删除当前页：全文中所有引用此图片对象的位置都会不再显示它。\n"
                      "不支持 Undo，并清空原有撤销记录。修改先保留在内存中，请手动保存。")
        note.setWordWrap(True)
        layout.addWidget(note)
        pages = QPlainTextEdit("涉及页码：" + ", ".join(str(index + 1) for index in plan.pages))
        pages.setReadOnly(True)
        pages.setMaximumHeight(85)
        layout.addWidget(pages)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
        buttons.button(QDialogButtonBox.StandardButton.Yes).setText("删除全文中的此图片")
        buttons.button(QDialogButtonBox.StandardButton.Yes).setAutoDefault(False)
        buttons.button(QDialogButtonBox.StandardButton.No).setText("取消")
        buttons.button(QDialogButtonBox.StandardButton.No).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.No).setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
