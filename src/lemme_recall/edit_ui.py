"""账号编辑、差异预览和明确核对；持久化复用现有存储事务。"""
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from .application import EntryEdit, incomplete
from .domain import FIELDS, LABELS, ImportProblem


class EditDialog(QDialog):
    def __init__(self, store, entry_id, parent=None):
        super().__init__(parent)
        # 延后导入，避免主窗口与编辑窗口的循环依赖。
        from .ui import table
        self.edit = EntryEdit(store, entry_id)
        self.original = self.edit.original.record
        self.preview_values = None
        self.changed = False
        self.setWindowTitle("编辑账号 · 先预览，再确认保存")
        self.resize(900, 720)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.inputs = {}
        self.initial_text = {}
        for key in FIELDS:
            value = getattr(self.original, key)
            if key in ("notes", "tags"):
                editor = QPlainTextEdit()
                editor.setMaximumHeight(70)
                editor.setPlainText("\n".join(value) if key == "tags" else value)
                editor.document().setModified(False)
                self.initial_text[key] = editor.toPlainText()
            else:
                editor = QLineEdit(value or "")
                if key == "password":
                    editor.setEchoMode(QLineEdit.EchoMode.Password)
            self.inputs[key] = editor
            form.addRow(LABELS[key] + ("（每行一个）" if key == "tags" else ""), editor)
            editor.textChanged.connect(self.invalidate)
        self.missing = QCheckBox("密码未提供（区别于空密码）")
        self.missing.setChecked(self.original.password is None)
        self.inputs["password"].setDisabled(self.missing.isChecked())
        self.missing.toggled.connect(self.password_missing)
        form.addRow(self.missing)
        layout.addLayout(form)
        self.preview_button = QPushButton("预览修改与冲突")
        self.preview_button.clicked.connect(self.preview)
        layout.addWidget(self.preview_button)
        self.details = table(["字段", "修改前", "修改后"])
        layout.addWidget(self.details)
        self.summary = QLabel("填写后点击预览；取消不会改变账号。")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        # 多个冲突可滚动查看，不让超长外部字段撑开整个窗口。
        self.conflicts = QPlainTextEdit()
        self.conflicts.setReadOnly(True)
        self.conflicts.setMaximumHeight(65)
        layout.addWidget(self.conflicts)
        self.independent = QCheckBox("已核对上述其他账号，确认本条仍作为独立账号保留（不修改其他账号）")
        self.independent.setVisible(False)
        layout.addWidget(self.independent)
        self.resolved = QCheckBox("我已核对，标记为已核对；不勾选则保留为待核对")
        self.resolved.setChecked(not self.edit.original.needs_review)
        layout.addWidget(self.resolved)
        actions = QHBoxLayout()
        cancel = QPushButton("取消编辑")
        cancel.clicked.connect(self.reject)
        self.save = QPushButton("确认并加密保存" if getattr(store, "persistent", False) else "确认修改")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.commit)
        actions.addWidget(cancel)
        actions.addWidget(self.save)
        layout.addLayout(actions)

    def password_missing(self, checked):
        self.inputs["password"].setDisabled(checked)
        self.invalidate()

    def invalidate(self, *args):
        self.preview_values = None
        if hasattr(self, "save"):
            self.save.setEnabled(False)
            self.details.setRowCount(0)
            self.summary.setText("输入已修改，请重新预览。")
            self.conflicts.clear()
            self.independent.setChecked(False)
            self.independent.setVisible(False)

    def values(self):
        values = {}
        for key, editor in self.inputs.items():
            original = getattr(self.original, key)
            # 保留未修改字段的精确原值，包括 CRLF 备注、复杂标签和密码空格。
            if isinstance(editor, QPlainTextEdit):
                value = editor.toPlainText()
                values[key] = original if value == self.initial_text[key] else (value.splitlines() if key == "tags" else value)
            else:
                text = editor.text()
                values[key] = original if text == (original or "") else text
        if self.missing.isChecked():
            values["password"] = None
        elif values["password"] is None:
            values["password"] = ""
        return values

    def preview(self):
        from .ui import fill
        try:
            values = self.values()
            record, assessment, changes = self.edit.preview(values)
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法预览", str(exc))
            return
        self.preview_values = values
        def display(r, key):
            if key == "password":
                return r.password_status
            return "；".join(r.tags) if key == "tags" else getattr(r, key)
        fill(self.details, [(LABELS[k] + ("（已修改）" if k in changes else ""), display(self.original, k), display(record, k)) for k in FIELDS])
        self.summary.setText("修改字段：" + ("、".join(LABELS[k] for k in changes) or "无，可单独调整核对状态")
                             + ("。资料不足，保存后仍为待核对。" if incomplete(record) else "。请核对后确认状态。"))
        labels = []
        for entry_id in assessment.matches:
            other = self.edit.store.entries[entry_id].record
            labels.append(f"{other.name or other.url} · {other.url} · {other.username}")
        self.conflicts.setPlainText((assessment.message + "\n" + "\n".join(labels)) if labels else
                              ("资料不足，暂不能完整判定冲突；请补全后重新预览。" if incomplete(record) else "未发现与其他账号的完全重复或同身份冲突。"))
        self.independent.setVisible(bool(labels))
        self.independent.setChecked(False)
        self.resolved.setEnabled(not incomplete(record))
        if incomplete(record):
            self.resolved.setChecked(False)
        self.save.setEnabled(True)

    def commit(self):
        if self.preview_values is None:
            return
        if QMessageBox.question(self, "确认账号修改", "保存当前预览的字段与核对状态？其他账号保持不变。",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            def save():
                return self.edit.commit(self.preview_values, confirmed=True,
                                        resolve_review=self.resolved.isChecked(),
                                        keep_independent=self.independent.isChecked())
            if getattr(self.edit.store, "persistent", False):
                from .ui import run_job
                # 控件值只在主线程读取；后台操作不访问 Qt 控件。
                values = self.preview_values
                resolved, independent = self.resolved.isChecked(), self.independent.isChecked()
                self.changed = run_job(self, lambda: self.edit.commit(values, confirmed=True,
                    resolve_review=resolved, keep_independent=independent), "正在备份并保存账号修改……")
            else:
                self.changed = save()
        except ImportProblem as exc:
            QMessageBox.warning(self, "未保存", str(exc))
            return
        self.accept()

    def reject(self):
        self.edit.cancel()
        super().reject()

    def clear_sensitive(self):
        self.preview_values = None
        self.original = None
        self.edit.cancel()
        for editor in self.inputs.values():
            editor.clear()
        self.details.clearContents()
