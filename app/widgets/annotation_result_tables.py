"""Defer mouse-driven selection handling to clicked, including re-clicks."""
from PySide6.QtWidgets import QTableView


class MouseSelectionMixin:
    mouse_selecting = False

    def mousePressEvent(self, event):
        self.mouse_selecting = True
        try:
            super().mousePressEvent(event)
        finally:
            self.mouse_selecting = False


class AnnotationResultsTable(MouseSelectionMixin, QTableView):
    pass
