"""Local account utilities and internal-only category drag/drop."""
from PySide6.QtCore import Qt, QMimeData, QRectF
from PySide6.QtGui import QDrag, QPainter, QPen, QColor
from PySide6.QtWidgets import QTableWidget, QListWidget, QAbstractItemView
from .application import CategoryAssignment
from .appearance import COLORS, RADIUS

MIME = "application/x-lemmerecall-category-assignment"


class AccountTable(QTableWidget):
    def __init__(self, owner):
        super().__init__(0, 1)
        self.owner = owner
        self.drag_assignment = None
        self.setHorizontalHeaderLabels(["账号"])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.verticalHeader().hide()
        from PySide6.QtWidgets import QHeaderView
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def startDrag(self, supported):
        owner = self.owner
        if owner._locked_view or owner._jobs:
            return
        ids = [owner.visible_ids[i.row()] for i in self.selectionModel().selectedRows() if i.row() < len(owner.visible_ids)]
        if not ids:
            return
        self.drag_assignment = CategoryAssignment(owner.store, ids)
        drag = QDrag(self)
        data = QMimeData()
        data.setData(MIME, b"internal-selection")
        drag.setMimeData(data)
        owner.status.setText(f"拖动 {len(ids)} 个账号到左侧分类，添加分类并保留其他归属。")
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            self.drag_assignment = None
            drag.deleteLater()


class CategoryNavigation(QListWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.drop_row = -1
        self.setAcceptDrops(True)

    def valid_source(self, event):
        owner = self.owner
        accounts = getattr(owner, "accounts", None)
        return (accounts is not None and not owner._locked_view and not owner._jobs and event.source() is accounts
                and event.mimeData().hasFormat(MIME) and accounts.drag_assignment is not None
                and accounts.drag_assignment.store is owner.store
                and accounts.drag_assignment.revision == owner.store.revision)

    def dragEnterEvent(self, event):
        if self.valid_source(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        valid = self.valid_source(event) and item and bool(item.data(Qt.ItemDataRole.UserRole))
        self.drop_row = self.row(item) if valid else -1
        self.viewport().update()
        if valid:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.drop_row = -1
        self.viewport().update()
        event.accept()

    def dropEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        self.drop_row = -1
        self.viewport().update()
        if self.valid_source(event) and item and item.data(Qt.ItemDataRole.UserRole):
            if self.owner.drop_into_category(self.owner.accounts.drag_assignment, item.data(Qt.ItemDataRole.UserRole)):
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                return
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_row >= 0:
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(COLORS["accent"]), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.visualItemRect(self.item(self.drop_row))).adjusted(2, 2, -2, -2), RADIUS["row"], RADIUS["row"])
