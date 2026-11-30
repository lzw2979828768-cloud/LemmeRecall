"""Generate passwords locally using the OS-backed secrets module."""
import secrets
import string

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QCheckBox
from .appearance import DesignDialog, Button, error_label
from .domain import ImportProblem

GROUPS = {"大写字母": string.ascii_uppercase, "小写字母": string.ascii_lowercase,
          "数字": string.digits, "符号": "!@#$%^&*()-_=+[]{}:,.?"}


def generate_password(length=20, groups=None, exclude_similar=True):
    names = tuple(GROUPS) if groups is None else tuple(groups)
    if type(length) is not int or not 12 <= length <= 128 or not names or any(n not in GROUPS for n in names):
        raise ImportProblem("请选择至少一种字符类型，长度应为 12–128。")
    pools = ["".join(c for c in GROUPS[n] if not exclude_similar or c not in "Il1O0o") for n in dict.fromkeys(names)]
    alphabet = "".join(pools)
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in pool for c in value) for pool in pools):
            return value


class PasswordLength(QLineEdit):
    def __init__(self):
        super().__init__("20")
        self.setValidator(QIntValidator(12, 128, self))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(80)

    def value(self):
        return int(self.text()) if self.text().isascii() and self.text().isdigit() and self.hasAcceptableInput() else 0

    def stepDown(self):
        self.setText(str(max(12, (self.value() or 20) - 1)))

    def stepUp(self):
        self.setText(str(min(128, (self.value() or 20) + 1)))


class GeneratorDialog(DesignDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("生成密码")
        self.resize(480, 360)
        layout = QVBoxLayout(self)
        hint = QLabel("在本机生成。点击“使用此密码”只填入编辑框，保存账号后才写入保险库。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QHBoxLayout()
        row.addWidget(QLabel("密码长度"))
        self.length = PasswordLength()
        self.length.setAccessibleName("密码长度")
        row.addStretch()
        decrease = Button("−")
        decrease.setFixedWidth(36)
        decrease.setAccessibleName("减少密码长度")
        decrease.clicked.connect(self.length.stepDown)
        increase = Button("+")
        increase.setFixedWidth(36)
        increase.setAccessibleName("增加密码长度")
        increase.clicked.connect(self.length.stepUp)
        row.addWidget(decrease)
        row.addWidget(self.length)
        row.addWidget(increase)
        layout.addLayout(row)
        options = QHBoxLayout()
        self.groups = {}
        for name in GROUPS:
            box = QCheckBox(name)
            box.setChecked(True)
            self.groups[name] = box
            options.addWidget(box)
        layout.addLayout(options)
        self.exclude = QCheckBox("排除易混淆字符 I、l、1、O、0、o")
        self.exclude.setChecked(True)
        layout.addWidget(self.exclude)
        self.preview = QLineEdit()
        self.preview.setReadOnly(True)
        self.preview.setEchoMode(QLineEdit.EchoMode.Password)
        self.preview.setAccessibleName("生成的密码")
        layout.addWidget(self.preview)
        self.reveal = QCheckBox("显示生成的密码")
        self.reveal.toggled.connect(lambda on: self.preview.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        layout.addWidget(self.reveal)
        self.error = error_label(layout)
        actions = QHBoxLayout()
        for text, callback in (("取消", self.reject), ("重新生成", self.generate)):
            button = Button(text)
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.use = Button("使用此密码")
        self.use.setObjectName("primary")
        self.use.clicked.connect(self.accept)
        actions.addWidget(self.use)
        layout.addLayout(actions)
        self.length.textChanged.connect(self.generate)
        self.exclude.toggled.connect(self.generate)
        for box in self.groups.values():
            box.toggled.connect(self.generate)
        self.generate()

    def generate(self, *args):
        self.reveal.setChecked(False)
        self.preview.clear()
        try:
            self.preview.setText(generate_password(self.length.value(),
                [name for name, box in self.groups.items() if box.isChecked()], self.exclude.isChecked()))
            self.error.clear()
            self.use.setEnabled(True)
        except ImportProblem as exc:
            self.error.setText(str(exc))
            self.use.setEnabled(False)

    def reject(self):
        self.preview.clear()
        super().reject()


def password_row(owner, field):
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addWidget(field, 1)
    button = Button("生成密码")
    def choose():
        dialog = GeneratorDialog(owner)
        if dialog.exec() == DesignDialog.DialogCode.Accepted and dialog.preview.text():
            owner.missing.setChecked(False)
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setText(dialog.preview.text())
        dialog.preview.clear()
        dialog.deleteLater()
    button.clicked.connect(choose)
    row.addWidget(button)
    return row
