"""直接编辑账号；仅身份冲突需要额外确认。"""
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from .appearance import Button as QPushButton, DesignDialog as QDialog, error_label

from .generator_ui import password_row
from .application import EntryEdit, incomplete
from .domain import FIELDS, LABELS, ImportProblem


class EditDialog(QDialog):
    def __init__(self, store, entry_id, parent=None):
        super().__init__(parent)
        self.edit = EntryEdit(store, entry_id)
        self.original = self.edit.original.record
        self.preview_values = None
        self.changed = False
        self.setWindowTitle("编辑账号")
        self.resize(560, 560)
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
            form.addRow(("分类（每行一个）" if key == "tags" else LABELS[key]), password_row(self, editor) if key == "password" else editor)
            editor.textChanged.connect(self.invalidate)
        self.missing = QCheckBox("尚未设置密码")
        self.missing.setChecked(self.original.password is None)
        self.inputs["password"].setDisabled(self.missing.isChecked())
        self.missing.toggled.connect(self.password_missing)
        form.addRow(self.missing)
        layout.addLayout(form)
        self.summary = QLabel("修改后保存即可。分类每行一个，可填写工作、学习或自定义名称。")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.error = error_label(layout)
        actions = QHBoxLayout()
        cancel = QPushButton("取消编辑")
        cancel.clicked.connect(self.reject)
        self.save = QPushButton("保存修改")
        self.save.setObjectName("primary")
        self.save.setDefault(True)
        self.save.clicked.connect(self.commit)
        actions.addWidget(cancel)
        actions.addWidget(self.save)
        layout.addLayout(actions)

    def password_missing(self, checked):
        self.inputs["password"].setDisabled(checked)
        self.invalidate()

    def invalidate(self, *args):
        self.preview_values = None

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

    def commit(self):
        from .ui import run_job
        try:
            values = self.values()
            record, assessment, changes = self.edit.preview(values)
            independent = False
            if assessment.matches:
                names = [self.edit.store.entries[key].record.name for key in assessment.matches]
                if QMessageBox.question(self, "存在相同账号", "与以下账号重复或冲突：\n" + "\n".join(names)
                    + "\n仍将当前账号独立保存？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                independent = True
            resolved = not incomplete(record)
            callback = lambda: self.edit.commit(values, confirmed=True,
                resolve_review=resolved, keep_independent=independent)
            self.changed = run_job(self, callback) if getattr(self.edit.store, "persistent", False) else callback()
        except ImportProblem as exc:
            self.error.setText(str(exc))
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
