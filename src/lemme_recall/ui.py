"""中文桌面原型：内存演示与本地加密保险库。"""

from PySide6.QtCore import QThread, Signal, Qt
from uuid import uuid4
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QInputDialog, QProgressDialog, QApplication, QPlainTextEdit,
)

from .application import MemoryStore, search_entries, source_labels, TrashAction
from .domain import FIELDS, LABELS, ImportProblem, validate
from .importers import candidates, parse_file
from .vault import VaultStore, data_root
from .session_ui import ClipboardGuard, IdleGuard


class Job(QThread):
    def __init__(self, callback):
        super().__init__()
        self.callback, self.value, self.error = callback, None, None

    def run(self):
        try:
            self.value = self.callback()
        except ImportProblem as exc:
            self.error = str(exc)
        except Exception:
            self.error = "操作未完成，请检查文件权限与可用空间；请重新打开保险库核实状态"
        finally:
            self.callback = None


def run_job(parent, callback, title="正在处理加密资料……"):
    owner = parent
    while owner is not None and not hasattr(owner, "_jobs"):
        owner = owner.parentWidget()
    if owner is not None:
        owner._jobs += 1
    progress = QProgressDialog(title, "", 0, 0, parent)
    progress.setCancelButton(None)
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
    job = Job(callback)
    job.finished.connect(progress.accept)
    job.start()
    progress.exec()
    job.wait()
    progress.deleteLater()
    if owner is not None:
        owner._jobs -= 1
        if owner._lock_pending and owner._jobs == 0:
            owner.finish_lock()
            if isinstance(job.value, VaultStore):
                job.value.lock()
            raise ImportProblem("保险库已锁定。已确认的后台操作可能已完成，请重新解锁检查结果")
    if job.error:
        raise ImportProblem(job.error)
    return job.value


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
        self.persistent = getattr(review.store, "persistent", False)
        self.invalid_count = sum(bool(row.errors) for row in review.rows)
        self.setWindowTitle("导入预览与冲突核对 · 尚未保存")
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
        self.confirm = QPushButton("确认并加密保存" if self.persistent else "确认汇总并应用到本次会话")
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
            self.explanation.setText("确认后先创建加密备份，再保存到保险库。取消将丢弃整个批次。" if self.persistent else "确认后仅应用到本次会话；退出程序即清空。取消将丢弃整个批次。")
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
        answer = QMessageBox.question(self, "确认本批次结果", self.review.summary().summary() + ("\n确认加密保存到保险库？" if self.persistent else "\n仅在内存中保留。确认应用？"),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if self.persistent:
                run_job(self, lambda: self.review.commit(confirmed=True), "正在备份并加密保存……")
            else:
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
        self._jobs = 0
        self._lock_pending = False
        self._locked_view = False
        self.epoch = 0
        self.visible_ids = []
        self.worker = None
        self.setWindowTitle("LemmeRecall · 账密导入整理原型")
        self.resize(1120, 720)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        title = QLabel("LemmeRecall  /  导入整理")
        title.setStyleSheet("font-size: 25px; font-weight: 600; padding: 12px 0;")
        layout.addWidget(title)
        warning = QLabel("测试版本：请继续使用虚构数据验证。加密保险库可持久保存；内存演示模式退出即清空。主密码无法找回。")
        warning.setWordWrap(True)
        warning.setStyleSheet("background: #fff2ce; color: #684c14; padding: 12px;")
        layout.addWidget(warning)
        vault_controls = QHBoxLayout()
        self.vault_buttons = []
        for label, callback in [("创建保险库", self.create_vault), ("打开／解锁", self.open_vault),
                                ("立即锁定", self.lock_vault), ("加密备份", self.backup_vault),
                                ("从备份恢复", self.restore_vault), ("修改主密码", self.change_password)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            vault_controls.addWidget(button)
            self.vault_buttons.append(button)
        layout.addLayout(vault_controls)
        security = QHBoxLayout()
        security.addWidget(QLabel("无操作自动锁定："))
        self.idle_choice = QComboBox()
        for minutes in (1, 5, 10, 15):
            self.idle_choice.addItem(f"{minutes} 分钟", minutes * 60)
        self.idle_choice.setCurrentIndex(1)
        security.addWidget(self.idle_choice)
        security.addWidget(QLabel("复制内容 30 秒后清理；此处设置仅本次运行有效。"))
        security.addStretch()
        layout.addLayout(security)
        self.vault_label = QLabel("当前：内存演示模式。需要持久保存时，请先创建或打开保险库。")
        self.vault_label.setWordWrap(True)
        layout.addWidget(self.vault_label)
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
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索名称、网址或用户名（不搜索密码）")
        self.source_filter = QComboBox()
        self.source_filter.addItem("全部来源", None)
        self.review_filter = QComboBox()
        self.review_filter.addItem("全部状态", None)
        self.review_filter.addItem("待核对", True)
        self.review_filter.addItem("已核对", False)
        self.edit_button = QPushButton("编辑所选账号")
        self.edit_button.clicked.connect(self.edit_selected)
        filters.addWidget(self.search, 3)
        filters.addWidget(self.source_filter, 2)
        filters.addWidget(self.review_filter)
        filters.addWidget(self.edit_button)
        layout.addLayout(filters)
        self.search.textChanged.connect(self.refresh_accounts)
        self.source_filter.currentIndexChanged.connect(self.refresh_accounts)
        self.review_filter.currentIndexChanged.connect(self.refresh_accounts)
        self.result_count = QLabel("显示 0 / 0 条账号")
        layout.addWidget(self.result_count)
        account_actions = QHBoxLayout()
        self.copy_user = QPushButton("复制用户名")
        self.copy_password = QPushButton("复制密码")
        self.delete_button = QPushButton("移入回收站")
        self.trash_button = QPushButton("回收站")
        self.copy_user.clicked.connect(lambda: self.copy_selected("username"))
        self.copy_password.clicked.connect(lambda: self.copy_selected("password"))
        self.delete_button.clicked.connect(self.delete_selected)
        self.trash_button.clicked.connect(self.show_trash)
        for button in (self.copy_user, self.copy_password, self.delete_button, self.trash_button):
            account_actions.addWidget(button)
        layout.addLayout(account_actions)
        self.accounts = table(["名称", "网址", "用户名", "密码状态", "核对状态", "来源"])
        self.accounts.cellDoubleClicked.connect(self.view_entry)
        self.accounts.itemSelectionChanged.connect(self.set_actions)
        layout.addWidget(self.accounts)
        self.clipboard_guard = ClipboardGuard(QApplication.clipboard(), self)
        self.idle_guard = IdleGuard(self, self.lock_vault,
            lambda: isinstance(self.store, VaultStore) and not self.store.locked and not self._locked_view)
        self.idle_choice.currentIndexChanged.connect(lambda: self.idle_guard.set_seconds(self.idle_choice.currentData()))
        self.set_actions()

    def set_actions(self):
        busy = bool(self._jobs or (self.worker and self.worker.isRunning()))
        unlocked = not getattr(self.store, "locked", False) and not self._locked_view
        enabled = self.demo.isChecked() and not busy and unlocked
        self.manual.setEnabled(enabled)
        self.file.setEnabled(enabled)
        self.search.setEnabled(unlocked)
        self.source_filter.setEnabled(unlocked)
        self.review_filter.setEnabled(unlocked)
        self.edit_button.setEnabled(enabled and 0 <= self.accounts.currentRow() < len(self.visible_ids))
        selected = enabled and 0 <= self.accounts.currentRow() < len(self.visible_ids)
        entry = self.store.entries.get(self.visible_ids[self.accounts.currentRow()]) if selected else None
        self.copy_user.setEnabled(bool(entry and entry.record.username))
        self.copy_password.setEnabled(bool(entry and entry.record.password not in (None, "")))
        self.delete_button.setEnabled(bool(entry))
        self.trash_button.setEnabled(enabled)
        for i, button in enumerate(self.vault_buttons):
            button.setEnabled((not busy if i != 2 else True) and (i < 2 or i == 4 or (isinstance(self.store, VaultStore) and unlocked)))

    def _switch_allowed(self):
        if not isinstance(self.store, VaultStore) and self.store.entries:
            return QMessageBox.question(self, "切换模式", "切换将丢弃当前内存演示数据，继续？") == QMessageBox.StandardButton.Yes
        return True

    def use_vault(self, store):
        self.clipboard_guard.clear_owned()
        if isinstance(self.store, VaultStore):
            self.store.lock()
        self.store = store
        self._locked_view = False
        self._lock_pending = False
        self.idle_guard.touch()
        self.epoch += 1
        self.vault_label.setText(f"已解锁：{store.path} · 修订 {store.revision}")
        self.refresh_accounts()
        self.set_actions()

    def create_vault(self):
        if not self._switch_allowed():
            return
        default = data_root() / "保险库" / str(uuid4()) / "保险库.lmr"
        path, _ = QFileDialog.getSaveFileName(self, "创建加密保险库（不覆盖现有文件）", str(default), "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        password, ok = QInputDialog.getText(self, "设置主密码", "至少 12 个字符。忘记主密码无法恢复：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        repeated, ok = QInputDialog.getText(self, "确认主密码", "请再次输入主密码：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        if password != repeated:
            QMessageBox.warning(self, "未创建", "两次主密码不一致")
            return
        try:
            store = run_job(self, lambda: VaultStore.create(path, password), "正在创建加密保险库……")
            self.use_vault(store)
            self.status.setText("保险库已创建。核对确认后的账号将加密保存。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "创建失败", str(exc))

    def open_vault(self):
        if not self._switch_allowed():
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开加密保险库", str(data_root()), "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        password, ok = QInputDialog.getText(self, "解锁保险库", "主密码：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            self.use_vault(run_job(self, lambda: VaultStore.unlock(path, password), "正在验证主密码与文件……"))
            self.status.setText("已读取加密保存的账号。双击列表可核对详情。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法解锁", str(exc))

    def lock_vault(self):
        if isinstance(self.store, VaultStore) and not self._locked_view:
            self._locked_view = True
            self.store.request_lock()
            self.epoch += 1
            self.clipboard_guard.clear_owned()
            for dialog in self.findChildren(QDialog):
                dialog.hide()
            self.accounts.setRowCount(0)
            self.visible_ids = []
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.source_filter.blockSignals(True)
            self.source_filter.clear()
            self.source_filter.addItem("全部来源", None)
            self.source_filter.blockSignals(False)
            self.result_count.setText("已锁定")
            self.vault_label.setText("保险库已锁定。请使用打开／解锁重新输入主密码。")
            self.status.setText("账号已隐藏，未完成的文件解析结果不会应用。")
            self.set_actions()
            if self._jobs:
                self._lock_pending = True
            else:
                self.finish_lock()

    def finish_lock(self):
        # 先关闭并遮蔽敏感弹窗；后台临界操作完成后再销毁会话密钥。
        for dialog in reversed(self.findChildren(QDialog)):
            dialog.reject()
            for widget in dialog.findChildren(QWidget):
                if isinstance(widget, (QLineEdit, QPlainTextEdit, QLabel, QComboBox)):
                    widget.blockSignals(True)
                    widget.clear()
                elif isinstance(widget, QTableWidget):
                    widget.blockSignals(True)
                    widget.setRowCount(0)
            dialog.hide()
        self.store.lock()
        self._lock_pending = False
        self.set_actions()

    def copy_selected(self, field):
        row = self.accounts.currentRow()
        if 0 <= row < len(self.visible_ids):
            self.copy_entry(self.visible_ids[row], field)

    def copy_entry(self, entry_id, field):
        if self._locked_view or getattr(self.store, "locked", False) or field not in ("username", "password"):
            return
        entry = self.store.entries.get(entry_id)
        value = getattr(entry.record, field) if entry else None
        if value not in (None, ""):
            self.clipboard_guard.copy(value)
            self.status.setText("已复制，30 秒后仅清理本次复制的内容。")

    def delete_selected(self):
        row = self.accounts.currentRow()
        if not 0 <= row < len(self.visible_ids) or self._locked_view:
            return
        try:
            action = TrashAction(self.store, self.visible_ids[row])
            if QMessageBox.question(self, "移入回收站", "确认将所选账号移入回收站？可在回收站恢复，旧备份仍保留原数据。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if isinstance(self.store, VaultStore):
                run_job(self, lambda: action.commit(confirmed=True), "正在备份并移入回收站……")
            else:
                action.commit(confirmed=True)
            self.clipboard_guard.clear_owned()
            self.refresh_accounts()
            self.status.setText("账号已移入回收站，可恢复。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "未删除", str(exc))

    def show_trash(self):
        if self._locked_view or getattr(self.store, "locked", False):
            return
        from .trash_ui import TrashDialog
        dialog = TrashDialog(self.store, self)
        dialog.exec()
        dialog.rows.setRowCount(0)
        dialog.deleteLater()
        self.refresh_accounts()

    def change_password(self):
        if not isinstance(self.store, VaultStore) or self.store.locked or self._locked_view:
            return
        epoch = self.epoch
        values = []
        for title in ("当前主密码", "新主密码（至少 12 个字符）", "再次输入新主密码"):
            value, ok = QInputDialog.getText(self, "修改主密码", title, QLineEdit.EchoMode.Password)
            if not ok or epoch != self.epoch:
                return
            values.append(value)
        old, new, repeated = values
        if new != repeated:
            QMessageBox.warning(self, "未修改", "两次新主密码不一致")
            return
        if QMessageBox.question(self, "确认修改主密码", "当前保险库将使用新主密码。旧备份仍需旧主密码，此操作无法撤销已泄露的旧备份。确认修改？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            run_job(self, lambda: self.store.change_password(old, new, confirmed=True), "正在验证、备份并修改主密码……")
            self.lock_vault()
            self.status.setText("主密码已修改并锁定，请使用新主密码解锁；旧备份仍用旧主密码。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "请检查主密码修改结果", str(exc))

    def backup_vault(self):
        directory = QFileDialog.getExistingDirectory(self, "选择加密备份目录", str(data_root()), options=QFileDialog.Option.DontUseNativeDialog)
        if not directory:
            return
        try:
            path = run_job(self, lambda: self.store.backup(directory), "正在创建加密备份……")
            self.status.setText(f"加密备份已创建：{path}")
        except ImportProblem as exc:
            QMessageBox.warning(self, "备份未完成", str(exc))

    def restore_vault(self):
        if not isinstance(self.store, VaultStore) or self.store.locked:
            self.recover_vault()
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择同一保险库的加密备份", str(self.store.path.parent / "备份"), "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        password, ok = QInputDialog.getText(self, "验证备份", "备份对应的主密码：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            preview = run_job(self, lambda: self.store.inspect_backup(path, password), "正在验证备份……")
            backup_trash = sum(e.get("deleted_at") is not None for e in preview.state["entries"])
            message = (f"当前在用 {len(self.store.entries)} 条、回收站 {len(self.store.trash)} 条；"
                       f"备份在用 {len(preview.state['entries']) - backup_trash} 条、回收站 {backup_trash} 条，修订 {preview.state['revision']}。\n"
                       "恢复会替换整个账号集合及回收站，并先备份当前保险库。当前主密码保持不变。确认恢复？")
            if QMessageBox.question(self, "确认恢复范围", message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            run_job(self, lambda: self.store.restore(preview, confirmed=True), "正在备份当前资料并恢复……")
            self.refresh_accounts()
            self.status.setText("恢复完成；恢复前的加密资料已保存在保险库旁的“备份”目录。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "恢复未完成", str(exc))

    def recover_vault(self):
        if not self._switch_allowed():
            return
        path, _ = QFileDialog.getOpenFileName(self, "原库丢失或损坏：选择加密备份", str(data_root()), "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        password, ok = QInputDialog.getText(self, "验证备份", "备份对应的主密码：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        checked = None
        try:
            checked = run_job(self, lambda: VaultStore.unlock(path, password), "正在检查备份……")
            if QMessageBox.question(self, "恢复到新文件", f"备份有 {len(checked.entries)} 条账号。将恢复到新文件，保留原库和备份，主密码沿用备份。继续？",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            target, _ = QFileDialog.getSaveFileName(self, "选择新的保险库文件", str(data_root() / "保险库" / str(uuid4()) / "保险库.lmr"), "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
            if not target:
                return
            self.use_vault(run_job(self, lambda: checked.recover_to(target), "正在恢复到新文件……"))
            self.status.setText("已恢复到新保险库文件，原文件和备份均保持不变。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "恢复未完成", str(exc))
        finally:
            if checked is not None:
                checked.lock()

    def refresh_accounts(self, *args):
        if self._locked_view:
            self.accounts.setRowCount(0)
            self.visible_ids = []
            self.set_actions()
            return
        row = self.accounts.currentRow()
        selected = self.visible_ids[row] if 0 <= row < len(self.visible_ids) else None
        current_source = self.source_filter.currentData()
        labels = sorted({label for e in self.store.entries.values() for label in source_labels(e)})
        self.source_filter.blockSignals(True)
        self.source_filter.clear()
        self.source_filter.addItem("全部来源", None)
        for label in labels:
            self.source_filter.addItem(label, label)
        index = self.source_filter.findData(current_source)
        self.source_filter.setCurrentIndex(max(0, index))
        self.source_filter.blockSignals(False)
        rows = search_entries(self.store, self.search.text(), self.source_filter.currentData(), self.review_filter.currentData())
        self.visible_ids = [entry.entry_id for entry in rows]
        fill(self.accounts, [(e.name, e.url, e.username, e.password_status,
                              "待核对" if e.needs_review else "已核对", "\n".join(e.sources)) for e in rows])
        self.accounts.clearSelection()
        self.accounts.setCurrentCell(-1, -1)
        if selected in self.visible_ids:
            self.accounts.selectRow(self.visible_ids.index(selected))
        self.result_count.setText(f"显示 {len(rows)} / {len(self.store.entries)} 条账号" + (" · 没有匹配结果" if not rows and self.store.entries else ""))
        if isinstance(self.store, VaultStore) and not self.store.locked:
            self.vault_label.setText(f"已解锁：{self.store.path} · 修订 {self.store.revision}")
        self.set_actions()

    def edit_selected(self):
        index = self.accounts.currentRow()
        if 0 <= index < len(self.visible_ids):
            self.edit_entry(self.visible_ids[index])

    def edit_entry(self, entry_id):
        from .edit_ui import EditDialog
        if not self.demo.isChecked() or getattr(self.store, "locked", False) or self._locked_view:
            return
        try:
            dialog = EditDialog(self.store, entry_id, self)
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法编辑", str(exc))
            return
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.status.setText(("账号修改已加密保存。" if isinstance(self.store, VaultStore) else "账号修改已应用到内存会话。")
                                if dialog.changed else "字段和核对状态均未变化，无需保存。")
            self.refresh_accounts()
        else:
            self.status.setText("已锁定，请重新解锁检查已确认操作结果。" if self._locked_view else "已取消编辑，账号未改变。")
        dialog.clear_sensitive()
        dialog.deleteLater()

    def view_entry(self, index, column):
        if getattr(self.store, "locked", False) or not 0 <= index < len(self.visible_ids):
            return
        entry_id = self.visible_ids[index]
        entry = self.store.entries[entry_id]
        dialog = QDialog(self)
        dialog.setWindowTitle("账号详情")
        dialog.resize(650, 440)
        layout = QVBoxLayout(dialog)
        details = table(["字段", "内容"])
        reveal = QCheckBox("临时显示密码")
        def refresh():
            fill(details, [(LABELS[k], (entry.record.password if reveal.isChecked() else entry.record.password_status)
                           if k == "password" else ("；".join(entry.record.tags) if k == "tags" else getattr(entry.record, k))) for k in FIELDS])
        reveal.toggled.connect(refresh)
        layout.addWidget(details)
        layout.addWidget(reveal)
        copies = QHBoxLayout()
        for field, label in (("username", "复制用户名"), ("password", "复制密码")):
            button = QPushButton(label)
            button.setEnabled(getattr(entry.record, field) not in (None, ""))
            button.clicked.connect(lambda checked=False, f=field: self.copy_entry(entry_id, f))
            copies.addWidget(button)
        layout.addLayout(copies)
        edit = QPushButton("编辑此账号／处理待核对")
        edit.setEnabled(self.demo.isChecked())
        edit.clicked.connect(dialog.accept)
        layout.addWidget(edit)
        refresh()
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        details.clearContents()
        dialog.deleteLater()
        if accepted:
            self.edit_entry(entry_id)

    def add_manual(self):
        dialog = ManualDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.start_review((dialog.row,), "手动录入")
        for editor in dialog.inputs.values():
            editor.clear()
        dialog.row = None
        dialog.deleteLater()

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择虚构导入样本", "", "导入文件 (*.csv *.json)", options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            self.load_file(path)

    def load_file(self, path):
        if self.worker and self.worker.isRunning():
            return
        self.import_source = self.source.currentText()
        self.parse_epoch = self.epoch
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
        if self.parse_epoch != self.epoch or getattr(self.store, "locked", False):
            return
        try:
            if source.kind == "csv":
                dialog = MappingDialog(source, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    self.status.setText("已取消字段映射，会话数据未改变。")
                    dialog.source = None
                    dialog.deleteLater()
                    return
                rows = dialog.rows
                dialog.rows = None
                dialog.source = None
                dialog.deleteLater()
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
            self.status.setText(("已加密保存。" if isinstance(self.store, VaultStore) else "已应用到本次会话。") + review.result.summary())
            self.refresh_accounts()
        else:
            self.status.setText("已锁定，请重新解锁检查已确认操作结果。" if self._locked_view else "已取消整个批次，会话数据未改变。")
        dialog.preview.clearContents()
        dialog.details.clearContents()
        review.cancel()
        dialog.deleteLater()

    def closeEvent(self, event):
        if self._jobs:
            self.lock_vault()
            event.ignore()
            return
        if self.worker and self.worker.isRunning():
            self.status.setText("文件仍在解析，请完成后关闭。")
            event.ignore()
            return
        if isinstance(self.store, VaultStore):
            self.store.lock()
        elif self.store.entries:
            answer = QMessageBox.question(self, "退出演示原型", "退出后本次会话记录将全部清空，确认退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.clipboard_guard.clear_owned()
        self.idle_guard.timer.stop()
        event.accept()
