"""Single-entry history restore reuses the normal revision-checked edit transaction."""
from dataclasses import asdict
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QCheckBox, QMessageBox
from .appearance import DesignDialog, Button, error_label, RoundedComboBox
from .application import EntryEdit, incomplete
from .domain import FIELDS, LABELS, ImportProblem


class HistoryDialog(DesignDialog):
    def __init__(self, store, entry_id, parent=None):
        super().__init__(parent)
        from .ui import table
        self.edit = EntryEdit(store, entry_id)
        self.versions = self.edit.original.history
        self.changed = False
        self.setWindowTitle("账号历史 · 查看与恢复")
        self.resize(760, 500)
        layout = QVBoxLayout(self)
        note = QLabel("按保存顺序显示旧版本。只恢复此账号；当前内容会保留为新历史。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.choice = RoundedComboBox()
        self.choice.setAccessibleName("历史版本")
        for i in reversed(range(len(self.versions))):
            self.choice.addItem(f"历史版本 {i+1}" + (" · 最近一次修改前" if i == len(self.versions)-1 else ""), i)
        layout.addWidget(self.choice)
        self.comparison = table(["字段", "当前内容", "所选历史内容", "差异"])
        layout.addWidget(self.comparison, 1)
        self.reveal = QCheckBox("显示密码")
        layout.addWidget(self.reveal)
        self.error = error_label(layout)
        actions = QHBoxLayout()
        close = Button("关闭")
        close.clicked.connect(self.reject)
        self.restore = Button("恢复所选版本")
        self.restore.setObjectName("primary")
        self.restore.clicked.connect(self.restore_version)
        actions.addWidget(close)
        actions.addWidget(self.restore)
        layout.addLayout(actions)
        self.choice.currentIndexChanged.connect(self.selection_changed)
        self.reveal.toggled.connect(self.refresh)
        self.selection_changed()

    def selection_changed(self, *args):
        self.reveal.setChecked(False)
        self.refresh()

    def refresh(self, *args):
        from .ui import fill
        index = self.choice.currentData()
        self.restore.setEnabled(index is not None and not self.edit.cancelled)
        if index is None or self.edit.cancelled:
            self.comparison.setRowCount(0)
            self.error.setText("此账号暂无历史记录。")
            return
        current, old = self.edit.original.record, self.versions[index]
        def display(record, key):
            value = getattr(record, key)
            if key == "password" and not self.reveal.isChecked():
                return record.password_status
            return "；".join(value) if key == "tags" else ("未提供" if value is None else value)
        fill(self.comparison, [(LABELS[key], display(current, key), display(old, key),
            "已变化" if getattr(current, key) != getattr(old, key) else "相同") for key in FIELDS])

    def restore_version(self):
        from .ui import run_job
        index = self.choice.currentData()
        if index is None:
            return
        try:
            values = asdict(self.versions[index])
            record, assessment, _ = self.edit.preview(values)
            message = "恢复此账号的所选历史版本？当前内容会保留在历史中，其他账号不会改变。"
            if assessment.matches:
                message += "\n与其他账号重复或冲突，将独立保留此账号，不覆盖其他账号。"
            if QMessageBox.question(self, "确认恢复账号", message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            callback = lambda: self.edit.commit(values, confirmed=True,
                resolve_review=not incomplete(record), keep_independent=bool(assessment.matches))
            self.changed = run_job(self, callback, "正在加密保存账号历史恢复……") if getattr(self.edit.store, "persistent", False) else callback()
        except ImportProblem as exc:
            self.error.setText(str(exc))
            return
        self.accept()

    def clear_sensitive(self):
        self.choice.hidePopup()
        self.reveal.blockSignals(True)
        self.reveal.setChecked(False)
        self.versions = ()
        self.restore.setEnabled(False)
        self.edit.cancel()
        self.comparison.clearContents()
        self.comparison.setRowCount(0)

    def reject(self):
        self.clear_sensitive()
        super().reject()
