from __future__ import annotations

from time import monotonic
from math import hypot

import pymupdf as fitz
from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QPen
from PySide6.QtWidgets import QGraphicsRectItem
from shiboken6 import isValid


class TextSearchLocator(QObject):
    def __init__(self, pane):
        super().__init__(pane)
        self.pane, self.items = pane, []
        self.context = None
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)

    def current_context(self):
        pane = self.pane
        return id(pane.doc), id(pane.session), pane.zoom, pane.view_mode, pane.page_index if pane.view_mode != "continuous" else None

    def show(self, page_index, rects):
        self.stop()
        pane = self.pane
        rotation = pane.doc[page_index].rotation_matrix
        transform = pane.view.viewportTransform()
        margin_x = 4 / (hypot(transform.m11(), transform.m12()) or 1)
        margin_y = 4 / (hypot(transform.m21(), transform.m22()) or 1)
        for index, rect in enumerate(rects):
            display_rect = fitz.Rect(rect) * rotation
            scene_rect = (pane.canvas_controller.continuous_scene_rect_for_pdf_rect(page_index, display_rect)
                          if pane.view_mode == "continuous" else pane.canvas_controller.scene_rect(display_rect))
            if not scene_rect.isValid():
                continue
            scene_rect = scene_rect.adjusted(-margin_x, -margin_y, margin_x, margin_y)
            item = QGraphicsRectItem(scene_rect)
            pen = QPen(QColor("#D94B4B" if index == 0 else "#D9A600"))
            pen.setCosmetic(True)
            pen.setWidthF(2 if index == 0 else 1)
            item.setPen(pen)
            item.setBrush(QBrush(QColor(255, 220, 0, 85)))
            item.setZValue(10020)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setAcceptHoverEvents(False)
            pane.scene.addItem(item)
            self.items.append(item)
        if not self.items:
            return
        self.context = self.current_context()
        self.started_at = monotonic()
        self.deadline = self.started_at + 2  # Four 250 ms on/off cycles.
        self.timer.start()

    def tick(self):
        now = monotonic()
        if (now >= self.deadline or self.context != self.current_context()
                or self.pane.reading_workspace.active is not self.pane
                or any(not isValid(item) or item.scene() is not self.pane.scene for item in self.items)):
            self.stop()
            return
        visible = int((now - self.started_at) / 0.25) % 2 == 0
        for item in self.items:
            item.setVisible(visible)

    def stop(self):
        self.timer.stop()
        for item in self.items:
            if isValid(item) and item.scene() is not None:
                item.scene().removeItem(item)
        self.items.clear()
        self.context = None
