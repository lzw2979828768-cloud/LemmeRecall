from datetime import datetime
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout
from .appearance import Button as QPushButton, DesignDialog as QDialog

from .application import TrashAction
from .domain import ImportProblem


class TrashDialog(QDialog):
    def __init__(self, store, parent=None):
        super().__init__(parent)
        from .ui import table
        self.store = store
        self.setWindowTitle("回收站 · 最近 30 条")
        self.resize(800, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("只保留最近删除的 30 条账号，超出的最早记录自动清除。旧备份不受影响。"))
        self.rows = table(["名称", "网址", "用户名", "删除时间（UTC）"])
        layout.addWidget(self.rows)
        self.restore_button = QPushButton("恢复所选账号")
        self.restore_button.setObjectName("primary")
        self.rows.itemSelectionChanged.connect(lambda: self.restore_button.setEnabled(self.rows.currentRow() >= 0))
        self.restore_button.clicked.connect(self.restore_selected)
        layout.addWidget(self.restore_button)
        self.reload()

    def reload(self):
        from .ui import fill
        entries = sorted(self.store.trash.values(), key=lambda e: datetime.fromisoformat(e.deleted_at), reverse=True)
        self.ids = [e.entry_id for e in entries]
        fill(self.rows, [(e.record.name, e.record.url, e.record.username, e.deleted_at)
                         for e in entries])
        self.rows.setCurrentCell(-1, -1)
        self.restore_button.setEnabled(False)

    def restore_selected(self):
        index = self.rows.currentRow()
        if not 0 <= index < len(self.ids):
            return
        try:
            action = TrashAction(self.store, self.ids[index], restore=True)
            assessment = action.conflicts()
            conflict = bool(assessment.matches)
            message = (assessment.message + f"（匹配 {len(assessment.matches)} 条）。确认独立恢复并标记待核对？不会覆盖其他账号。"
                       if conflict else "确认将此账号恢复到账号列表？")
            if QMessageBox.question(self, "确认恢复", message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if getattr(self.store, "persistent", False):
                from .ui import run_job
                run_job(self, lambda: action.commit(confirmed=True, keep_independent=conflict), "正在备份并恢复账号……")
            else:
                action.commit(confirmed=True, keep_independent=conflict)
            self.reload()
        except ImportProblem as exc:
            QMessageBox.warning(self, "未恢复", str(exc))
