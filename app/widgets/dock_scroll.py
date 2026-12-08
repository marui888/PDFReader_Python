"""Keep panel layout requirements inside a scrollable, narrowable dock."""
from PySide6.QtCore import QEvent, QSize
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy


class DockScrollArea(QScrollArea):
    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setWidget(content)
        content.installEventFilter(self)
        self.update_content_width()

    def update_content_width(self):
        content = self.widget()
        if content is not None:
            width = max(40, content.minimumSizeHint().width())
            if content.minimumWidth() != width:
                content.setMinimumWidth(width)

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.update_content_width()
        return super().eventFilter(watched, event)

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        size.setWidth(40)
        return size

    def sizeHint(self):
        return QSize(220, super().sizeHint().height())


def set_scrollable_dock_content(dock, content):
    dock.setMinimumWidth(40)
    dock.setWidget(DockScrollArea(content, dock))
