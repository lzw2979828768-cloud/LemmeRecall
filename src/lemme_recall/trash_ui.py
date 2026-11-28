from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout
from .application import TrashAction
from .domain import ImportProblem


class TrashDialog(QDialog):
    def __init__(self, store, parent=None):
        super().__init__(parent)
        from .ui import table
        self.store = store
        self.setWindowTitle("回收站 · 删除的账号仍加密保留")
        self.resize(800, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选择账号恢复；重复或冲突时需明确确认独立保留。当前不提供永久删除。"))
        self.rows = table(["名称", "网址", "用户名", "删除时间（UTC）"])
        layout.addWidget(self.rows)
        self.restore_button = QPushButton("恢复所选账号")
        self.restore_button.clicked.connect(self.restore_selected)
        layout.addWidget(self.restore_button)
        self.reload()

    def reload(self):
        from .ui import fill
        self.ids = list(self.store.trash)
        fill(self.rows, [(e.record.name, e.record.url, e.record.username, e.deleted_at)
                         for e in self.store.trash.values()])
        self.rows.setCurrentCell(-1, -1)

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
