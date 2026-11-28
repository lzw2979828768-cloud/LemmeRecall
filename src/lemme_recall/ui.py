"""中文桌面原型；所有已确认记录仅留在本次进程内存。"""

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .application import MemoryStore
from .domain import FIELDS, LABELS, ImportProblem, validate
from .importers import candidates, parse_file


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.verticalHeader().setVisible(False)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def fill(widget, rows):
    widget.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            widget.setItem(i, j, QTableWidgetItem(str(value)))


class Parser(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path

    def run(self):
        try:
            self.loaded.emit(parse_file(self.path))
        except ImportProblem as exc:
            self.failed.emit(str(exc))
        except Exception:
            self.failed.emit("文件处理失败，请检查格式；未修改任何资料")


class MappingDialog(QDialog):
    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle("字段映射 · 未知列默认忽略")
        self.resize(520, 390)
        self.source = source
        self.rows = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"共 {len(source.rows)} 条输入。请核对每个字段的来源列。"))
        form = QFormLayout()
        self.boxes = {}
        for key in FIELDS:
            box = QComboBox()
            box.addItem("不导入／未提供", None)
            for header in source.headers:
                box.addItem(header, header)
            index = box.findData(key)
            if index >= 0:
                box.setCurrentIndex(index)
            self.boxes[key] = box
            form.addRow(LABELS[key], box)
        self.separator = QComboBox()
        self.separator.addItems([";", ",", "|", "不拆分"])
        form.addRow("标签分隔方式", self.separator)
        layout.addLayout(form)
        button = QPushButton("生成导入预览")
        button.clicked.connect(self.preview)
        layout.addWidget(button)

    def preview(self):
        mapping = {key: box.currentData() for key, box in self.boxes.items() if box.currentData() is not None}
        try:
            self.rows = candidates(self.source, mapping, self.separator.currentText())
        except ImportProblem as exc:
            QMessageBox.warning(self, "映射需要调整", str(exc))
            return
        self.accept()


class ManualDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("手动添加 · 仅使用虚构数据")
        self.resize(520, 400)
        self.row = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.inputs = {}
        for key in FIELDS:
            editor = QLineEdit()
            if key == "password":
                editor.setEchoMode(QLineEdit.EchoMode.Password)
            self.inputs[key] = editor
            form.addRow(LABELS[key] + ("（分号分隔）" if key == "tags" else ""), editor)
        self.missing = QCheckBox("密码未提供（与空密码区分）")
        self.missing.toggled.connect(lambda checked: self.inputs["password"].setDisabled(checked))
        form.addRow(self.missing)
        layout.addLayout(form)
        button = QPushButton("预览并核对")
        button.clicked.connect(self.preview)
        layout.addWidget(button)

    def preview(self):
        values = {k: edit.text() for k, edit in self.inputs.items()}
        values["tags"] = values["tags"].split(";") if values["tags"] else []
        if self.missing.isChecked():
            values["password"] = None
        self.row = validate(1, values)
        if self.row.errors:
            QMessageBox.warning(self, "请修正输入", "；".join(self.row.errors))
            return
        self.accept()


class ReviewDialog(QDialog):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review = review
        self.invalid_count = sum(bool(row.errors) for row in review.rows)
        self.setWindowTitle("导入预览与冲突核对 · 尚未写入会话")
        self.resize(1040, 760)
        layout = QVBoxLayout(self)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        self.preview = table(["序号", "名称", "网址", "用户名", "密码状态", "处理状态"])
        fill(self.preview, [(r.index, r.record.name if r.record else "—", r.record.url if r.record else "—",
                             r.record.username if r.record else "—", r.record.password_status if r.record else "—",
                             "；".join(r.errors) if r.errors else "等待顺序核对") for r in review.rows])
        layout.addWidget(self.preview, 2)
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        self.target = QComboBox()
        self.target.currentIndexChanged.connect(self.show_comparison)
        layout.addWidget(self.target)
        self.details = table(["字段", "已有／前面已接受的记录", "当前导入记录"])
        layout.addWidget(self.details, 2)
        self.reveal = QCheckBox("临时显示本条虚构密码（切换记录后自动隐藏）")
        self.reveal.toggled.connect(self.show_comparison)
        layout.addWidget(self.reveal)
        actions = QHBoxLayout()
        self.buttons = {}
        for code, label in [("add", "新增／另存为独立记录"), ("update", "用本条替换所选目标"),
                            ("skip", "跳过／保留已有记录"), ("exclude", "明确不导入错误行")]:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, action=code: self.decide(action))
            self.buttons[code] = button
            actions.addWidget(button)
        layout.addLayout(actions)
        bottom = QHBoxLayout()
        cancel = QPushButton("取消整个批次")
        cancel.clicked.connect(self.reject)
        self.confirm = QPushButton("确认汇总并应用到本次会话")
        self.confirm.clicked.connect(self.commit)
        bottom.addWidget(cancel)
        bottom.addWidget(self.confirm)
        layout.addLayout(bottom)
        self.refresh()

    def refresh(self):
        self.reveal.setChecked(False)
        self.confirm.setEnabled(self.review.ready)
        self.target.clear()
        if self.review.ready:
            self.progress.setText("核对完成。" + self.review.summary().summary())
            self.explanation.setText("确认后仅应用到本次会话；退出程序即清空。取消将丢弃整个批次。")
            self.details.setRowCount(0)
            for button in self.buttons.values():
                button.setEnabled(False)
            self.reveal.setEnabled(False)
            return
        row, assessment = self.review.current()
        self.progress.setText(f"来源：{self.review.source} · 共 {len(self.review.rows)} 条（字段校验通过 {len(self.review.rows) - self.invalid_count}，错误 {self.invalid_count}）"
                              f" · 正在核对第 {row.index} 条。前面的选择仅在草稿中生效。")
        self.preview.selectRow(self.review.position)
        self.explanation.setText(assessment.message + ("；差异字段：" + "、".join(LABELS[k] for k in assessment.differences) if assessment.differences else ""))
        for entry_id in assessment.matches:
            entry = self.review.draft[entry_id]
            self.target.addItem(f"{entry.record.name or entry.record.url} · {entry.record.username} · {entry_id[:8]}", entry_id)
        allowed = {"invalid": {"exclude"}, "new": {"add", "skip"}, "duplicate": {"skip"},
                   "incomplete": {"add", "skip"}, "conflict": {"add", "update", "skip"}, "metadata": {"add", "update", "skip"}}
        for code, button in self.buttons.items():
            button.setEnabled(code in allowed[assessment.kind])
        self.show_comparison()

    def show_comparison(self):
        if self.review.ready or self.review.cancelled:
            return
        row, _ = self.review.current()
        old = self.review.draft.get(self.target.currentData())
        def display(record, key):
            if record is None:
                return "—"
            value = getattr(record, key)
            if key == "password":
                return value if self.reveal.isChecked() and value is not None else record.password_status
            return "；".join(value) if key == "tags" else value
        fill(self.details, [(LABELS[k], display(old.record if old else None, k), display(row.record, k)) for k in FIELDS])

    def decide(self, action):
        try:
            index = self.review.position
            self.review.decide(action, self.target.currentData())
            self.preview.setItem(index, 5, QTableWidgetItem({"add": "新增／另存", "update": "替换", "skip": "跳过", "exclude": "未导入"}[action]))
            self.refresh()
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法继续", str(exc))

    def commit(self):
        answer = QMessageBox.question(self, "确认本批次结果", self.review.summary().summary() + "\n仅在内存中保留。确认应用？",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.review.commit(confirmed=True)
        except ImportProblem as exc:
            QMessageBox.warning(self, "未应用", str(exc))
            return
        self.accept()

    def reject(self):
        self.review.cancel()
        super().reject()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.store = MemoryStore()
        self.worker = None
        self.setWindowTitle("LemmeRecall · 账密导入整理原型")
        self.resize(1120, 720)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        title = QLabel("LemmeRecall  /  导入整理")
        title.setStyleSheet("font-size: 25px; font-weight: 600; padding: 12px 0;")
        layout.addWidget(title)
        warning = QLabel("演示原型：仅使用虚构数据。尚无加密存储和备份恢复；关闭程序后全部记录消失。")
        warning.setWordWrap(True)
        warning.setStyleSheet("background: #fff2ce; color: #684c14; padding: 12px;")
        layout.addWidget(warning)
        self.demo = QCheckBox("我确认本次仅使用虚构数据")
        self.demo.toggled.connect(self.set_actions)
        layout.addWidget(self.demo)
        controls = QHBoxLayout()
        self.manual = QPushButton("手动添加")
        self.manual.clicked.connect(self.add_manual)
        self.file = QPushButton("选择 CSV / JSON 文件")
        self.file.clicked.connect(self.choose_file)
        controls.addWidget(self.manual)
        controls.addWidget(self.file)
        self.source = QComboBox()
        self.source.addItems(["通用 CSV／JSON", "Edge 格式演示（未核验实机）", "手机来源待确认"])
        controls.addWidget(self.source)
        layout.addLayout(controls)
        self.status = QLabel("从手动添加或选择文件开始。CSV 先映射字段；JSON 使用标准格式 v1。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.accounts = table(["名称", "网址", "用户名", "密码状态", "核对状态", "来源"])
        layout.addWidget(self.accounts)
        self.set_actions()

    def set_actions(self):
        enabled = self.demo.isChecked() and not (self.worker and self.worker.isRunning())
        self.manual.setEnabled(enabled)
        self.file.setEnabled(enabled)

    def add_manual(self):
        dialog = ManualDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.start_review((dialog.row,), "手动录入")

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择虚构导入样本", "", "导入文件 (*.csv *.json)")
        if path:
            self.load_file(path)

    def load_file(self, path):
        if self.worker and self.worker.isRunning():
            return
        self.import_source = self.source.currentText()
        self.worker = Parser(path, self)
        self.worker.loaded.connect(self.loaded)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.set_actions)
        self.worker.start()
        self.set_actions()
        self.status.setText("正在本地解析文件……")

    def failed(self, message):
        self.status.setText(message)
        QMessageBox.warning(self, "导入未开始", message)

    def loaded(self, source):
        try:
            if source.kind == "csv":
                dialog = MappingDialog(source, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    self.status.setText("已取消字段映射，会话数据未改变。")
                    return
                rows = dialog.rows
            else:
                rows = candidates(source)
            self.start_review(rows, self.import_source)
        except ImportProblem as exc:
            self.failed(str(exc))

    def start_review(self, rows, source):
        if not rows:
            self.status.setText("文件中没有记录，会话数据未改变。")
            return
        review = self.store.begin(rows, source)
        dialog = ReviewDialog(review, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.status.setText("已应用到本次会话。" + review.result.summary())
            fill(self.accounts, [(e.record.name, e.record.url, e.record.username, e.record.password_status,
                                  "待核对" if e.needs_review else "已核对", "\n".join(e.sources)) for e in self.store.entries.values()])
        else:
            self.status.setText("已取消整个批次，会话数据未改变。")

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.status.setText("文件仍在解析，请完成后关闭。")
            event.ignore()
            return
        if self.store.entries:
            answer = QMessageBox.question(self, "退出演示原型", "退出后本次会话记录将全部清空，确认退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()
