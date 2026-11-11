from __future__ import annotations

from html import escape

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QLabel, QVBoxLayout

from app.services.ui_contrast import ui_contrast_colors


class SegmentedShortcutPopup(QFrame):
    """A hint window which never takes focus from the current text editor."""
    def __init__(self, window) -> None:
        super().__init__(window, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setObjectName("segmentedShortcutPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.apply_ui_contrast(window.ui_contrast)
        layout = QVBoxLayout(self)
        # Leave room for the shadow inside the transparent native window.
        layout.setContentsMargins(18, 18, 18, 24)
        self.card = QFrame(self)
        self.card.setObjectName("segmentedShortcutCard")
        self.card.setMinimumWidth(187)
        content = QVBoxLayout(self.card)
        content.setContentsMargins(12, 10, 12, 10)
        content.setSpacing(8)
        self.heading = QLabel(self.card)
        heading_font = self.heading.font()
        heading_font.setPointSizeF(12)
        heading_font.setBold(True)
        self.heading.setFont(heading_font)
        self.options = QLabel(self.card)
        options_font = self.options.font()
        options_font.setPointSizeF(10)
        options_font.setBold(False)
        self.options.setFont(options_font)
        self.options.setTextFormat(Qt.TextFormat.RichText)
        content.addWidget(self.heading)
        content.addWidget(self.options)
        layout.addWidget(self.card)
        self.shadow = QGraphicsDropShadowEffect(self.card)
        self.shadow.setBlurRadius(24)
        self.shadow.setOffset(0, 5)
        self.shadow.setColor(QColor(0, 0, 0, 150))
        self.card.setGraphicsEffect(self.shadow)

    def apply_ui_contrast(self, contrast: int) -> None:
        background = ui_contrast_colors(contrast)["selected"]
        self.setStyleSheet(
            "QFrame#segmentedShortcutPopup { background: transparent; border: none; }"
            f"QFrame#segmentedShortcutCard {{ background: {background}; border: 1px solid #DF7474; border-radius: 8px; }}"
            "QLabel { background: transparent; border: none; color: #111111; }"
        )

    def show_options(self, prefix: str, options: list[tuple[str, str]]) -> None:
        self.apply_ui_contrast(self.parentWidget().ui_contrast)
        self.prefix = prefix
        rows = "".join(f"<tr><td><b>{escape(key)}</b></td><td>&nbsp;{escape(label)}</td></tr>"
                       for key, label in options)
        self.options.setText(f'<table cellpadding="3" cellspacing="0">{rows}</table><br>Esc 取消')
        self.heading.setText(f"{prefix} → 等待第二段")
        self.adjustSize()
        self.position_at_corner()
        self.show()

    def position_at_corner(self) -> None:
        window = self.parentWidget()
        corner = window.mapToGlobal(window.rect().bottomRight())
        point = corner - QPoint(self.width() + 12, self.height() + 12)
        screen = window.screen()
        if screen is not None:
            area = screen.availableGeometry()
            point.setX(max(area.left(), min(point.x(), area.right() - self.width())))
            point.setY(max(area.top(), min(point.y(), area.bottom() - self.height())))
        self.move(point)

