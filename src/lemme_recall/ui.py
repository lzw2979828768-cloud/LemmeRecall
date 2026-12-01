"""中文桌面原型：内存演示与本地加密保险库。"""
from .generator_ui import password_row

from PySide6.QtCore import QThread, Signal, Qt, QItemSelectionModel
from uuid import uuid4
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QInputDialog, QProgressDialog, QApplication, QPlainTextEdit,
)

from PySide6.QtWidgets import QDialog as NativeDialog
from .appearance import Button as QPushButton, DesignDialog as QDialog, RoundedComboBox, error_label, mark_invalid

from .application import MemoryStore, search_entries, TrashAction, order_summaries, set_entry_flag, OrganizationEdit
from .domain import FIELDS, LABELS, ImportProblem, validate
from .importers import candidates, parse_file, suggested_mapping, browser_format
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
        self.setWindowTitle("导入 · 对应字段")
        self.resize(520, 390)
        self.source = source
        self.rows = None
        layout = QVBoxLayout(self)
        notice = QLabel(f"共 {len(source.rows)} 条输入，识别为 {browser_format(source)}。请核对字段映射。")
        notice.setTextFormat(Qt.TextFormat.PlainText)
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.mapping_hint = QLabel()
        self.mapping_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.mapping_hint.setWordWrap(True)
        layout.addWidget(self.mapping_hint)
        form = QFormLayout()
        self.boxes = {}
        for key in FIELDS:
            box = RoundedComboBox()
            box.addItem("不导入／未提供", None)
            for header in source.headers:
                box.addItem(header, header)
            index = box.findData(suggested_mapping(source).get(key))
            if index >= 0:
                box.setCurrentIndex(index)
            self.boxes[key] = box
            form.addRow(LABELS[key], box)
        for box in self.boxes.values():
            box.currentIndexChanged.connect(self.mapping_summary)
        self.mapping_summary()
        self.separator = RoundedComboBox()
        self.separator.addItems([";", ",", "|", "不拆分"])
        form.addRow("标签分隔方式", self.separator)
        layout.addLayout(form)
        self.error = error_label(layout)
        button = QPushButton("生成导入预览")
        button.setObjectName("primary")
        button.clicked.connect(self.preview)
        layout.addWidget(button)

    def mapping_summary(self, *args):
        used = {box.currentData() for box in self.boxes.values()}
        preserved = {h for h in self.source.headers if h.strip().casefold() in ("httprealm", "formactionorigin")} if browser_format(self.source) == "Firefox" else set()
        ignored = [h for h in self.source.headers if h not in used | preserved]
        self.mapping_hint.setText(("Firefox 登录范围会保留到备注；浏览器 GUID 和原始时间不作为本应用标识与修改时间。\n" if preserved else "") + ("不导入的列：" + "、".join(ignored) if ignored else "所有来源列均已映射或保留。"))

    def preview(self):
        mapping = {key: box.currentData() for key, box in self.boxes.items() if box.currentData() is not None}
        try:
            self.rows = candidates(self.source, mapping, self.separator.currentText())
        except ImportProblem as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class ManualDialog(QDialog):
    def __init__(self, parent=None, default_categories=()):
        super().__init__(parent)
        self.default_categories = tuple(default_categories)
        self.initial_categories_text = ";".join(self.default_categories)
        self.setWindowTitle("新增账号")
        self.resize(560, 470)
        self.row = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.inputs = {}
        for key in FIELDS:
            editor = QPlainTextEdit() if key == "notes" else QLineEdit()
            if key == "notes":
                editor.setMaximumHeight(90)
            if key == "tags":
                editor.setPlaceholderText("例如：工作;学习，可自定义")
                editor.setText(self.initial_categories_text)
            if key == "password":
                editor.setEchoMode(QLineEdit.EchoMode.Password)
            self.inputs[key] = editor
            form.addRow(("分类（分号分隔）" if key == "tags" else LABELS[key]), password_row(self, editor) if key == "password" else editor)
        self.missing = QCheckBox("尚未设置密码")
        self.missing.toggled.connect(lambda checked: self.inputs["password"].setDisabled(checked))
        form.addRow(self.missing)
        layout.addLayout(form)
        self.error = error_label(layout)
        actions = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        button = QPushButton("保存账号")
        button.setDefault(True)
        button.setObjectName("primary")
        button.clicked.connect(self.preview)
        actions.addWidget(button)
        layout.addLayout(actions)

    def preview(self):
        values = {k: edit.toPlainText() if isinstance(edit, QPlainTextEdit) else edit.text() for k, edit in self.inputs.items()}
        values["tags"] = (list(self.default_categories) if values["tags"] == self.initial_categories_text
                          else values["tags"].split(";") if values["tags"] else [])
        if self.missing.isChecked():
            values["password"] = None
        self.row = validate(1, values)
        if self.row.errors:
            self.error.setText("；".join(self.row.errors))
            mark_invalid(self.inputs["name"], True)
            self.inputs["name"].setFocus()
            return
        mark_invalid(self.inputs["name"], False)
        self.error.clear()
        self.accept()


class ReviewDialog(QDialog):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review = review
        self.persistent = getattr(review.store, "persistent", False)
        self.invalid_count = sum(bool(row.errors) for row in review.rows)
        self.setWindowTitle("导入预览")
        self.resize(1040, 760)
        layout = QVBoxLayout(self)
        self.progress = QLabel()
        self.progress.setObjectName("section")
        self.progress.setWordWrap(True)
        layout.addWidget(self.progress)
        self.preview = table(["序号", "名称", "网址", "用户名", "密码状态", "处理状态"])
        fill(self.preview, [(r.index, r.record.name if r.record else "—", r.record.url if r.record else "—",
                             r.record.username if r.record else "—", r.record.password_status if r.record else "—",
                             "；".join(r.errors) if r.errors else "等待顺序核对") for r in review.rows])
        layout.addWidget(self.preview, 2)
        self.bulk_add = QPushButton("一键新增剩余记录（不覆盖已有）")
        self.bulk_add.clicked.connect(self.add_remaining)
        layout.addWidget(self.bulk_add)
        bulk_hint = QLabel("批量规则：缺字段也新增；冲突独立保留；完全重复跳过；错误行不导入。最后统一确认保存。")
        bulk_hint.setWordWrap(True)
        layout.addWidget(bulk_hint)
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        self.target = QComboBox()
        self.target.currentIndexChanged.connect(self.show_comparison)
        layout.addWidget(self.target)
        self.details = table(["字段", "已有／前面已接受的记录", "当前导入记录"])
        layout.addWidget(self.details, 2)
        self.reveal = QCheckBox("显示密码")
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
        self.error = error_label(layout)
        self.confirm = QPushButton("确认导入")
        self.confirm.setObjectName("primary")
        self.confirm.clicked.connect(self.commit)
        bottom.addWidget(cancel)
        bottom.addWidget(self.confirm)
        layout.addLayout(bottom)
        self.refresh()

    def refresh(self):
        self.reveal.setChecked(False)
        while not self.review.ready:
            _, assessment = self.review.current()
            action = {"new": "add", "duplicate": "skip"}.get(assessment.kind)
            if action is None:
                break
            index = self.review.position
            self.review.decide(action)
            self.preview.setItem(index, 5, QTableWidgetItem("新增" if action == "add" else "重复，已跳过"))
        self.confirm.setEnabled(self.review.ready)
        self.bulk_add.setEnabled(not self.review.ready)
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

    def add_remaining(self):
        """只处理剩余草稿，保留前面的选择；绝不批量覆盖已有账号。"""
        try:
            while not self.review.ready:
                _, assessment = self.review.current()
                action = {"duplicate": "skip", "invalid": "exclude"}.get(assessment.kind, "add")
                index = self.review.position
                self.review.decide(action)
                text = {"add": "新增／独立保留", "skip": "重复，已跳过", "exclude": "错误行，未导入"}[action]
                self.preview.setItem(index, 5, QTableWidgetItem(text))
            self.refresh()
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法批量新增", str(exc))

    def commit(self):
        try:
            if self.persistent:
                run_job(self, lambda: self.review.commit(confirmed=True), "正在备份并加密保存……")
            else:
                self.review.commit(confirmed=True)
        except ImportProblem as exc:
            self.error.setText(str(exc))
            return
        self.accept()

    def reject(self):
        self.review.cancel()
        super().reject()


class MainWindow(QMainWindow):
    def __init__(self, catalog=None, preferences=None):
        super().__init__()
        self.store = MemoryStore()
        self.catalog = catalog
        self.preferences = preferences
        self.current_vault_name = "保险库"
        self._jobs = 0
        self._lock_pending = False
        self._locked_view = False
        self.epoch = 0
        self.visible_ids = []
        self.worker = None
        from .shell import build_shell
        build_shell(self)
        self.clipboard_guard = ClipboardGuard(QApplication.clipboard(), self)
        self.idle_guard = IdleGuard(self, self.lock_vault,
            lambda: isinstance(self.store, VaultStore) and not self.store.locked and not self._locked_view)
        self.idle_choice.currentIndexChanged.connect(lambda: self.idle_guard.set_seconds(self.idle_choice.currentData()))
        if preferences is not None:
            saved = preferences.values
            self.idle_choice.setCurrentIndex((60, 300, 600, 900).index(saved.get("idle_seconds", 300)))
            self.reduce_motion.setChecked(saved.get("reduce_motion", False))
            self.sort_order.setCurrentIndex(max(0, self.sort_order.findData(saved.get("sort_order", "name_asc"))))
            if "window_size" in saved:
                available = self.screen().availableGeometry()
                self.resize(min(saved["window_size"][0], available.width()), min(saved["window_size"][1], available.height()))
            if "splitter_sizes" in saved:
                self.content_splitter.setSizes(saved["splitter_sizes"])
            if preferences.error:
                self.status.setText(preferences.error)
                self.preference_notice.setText(preferences.error)
        self.idle_guard.set_seconds(self.idle_choice.currentData())
        self.idle_choice.currentIndexChanged.connect(self.save_preferences)
        self.reduce_motion.toggled.connect(self.save_preferences)
        self.sort_order.currentIndexChanged.connect(self.save_preferences)
        self.set_actions()
        self.setup_shortcuts()

    def save_preferences(self, *args):
        if self.preferences is None:
            return
        size = self.normalGeometry().size() if self.isMaximized() else self.size()
        try:
            self.preferences.update(idle_seconds=self.idle_choice.currentData(),
                reduce_motion=self.reduce_motion.isChecked(), window_size=[size.width(), size.height()],
                splitter_sizes=self.content_splitter.sizes(), sort_order=self.sort_order.currentData())
            self.preference_notice.clear()
        except ImportProblem as exc:
            self.preference_notice.setText(str(exc))
            self.status.setText(str(exc))

    def management_dialog(self, kind, *args):
        if self._locked_view or getattr(self.store, "locked", False):
            return
        from . import management_ui
        dialog = getattr(management_ui, kind)(self, *args)
        try:
            if not self._locked_view and not getattr(self.store, "locked", False):
                dialog.exec()
        finally:
            from PySide6.QtWidgets import QListWidget
            for widget in dialog.findChildren(QLineEdit):
                widget.clear()
            for widget in dialog.findChildren(QListWidget):
                widget.clear()
            if hasattr(dialog, "rows") and isinstance(dialog.rows, QTableWidget):
                dialog.rows.setRowCount(0)
            dialog.deleteLater()
            self.refresh_accounts()

    def setup_shortcuts(self):
        from PySide6.QtGui import QShortcut, QKeySequence
        self.shortcuts = []
        actions = (("Ctrl+F", lambda: self.search.setFocus()), ("Ctrl+N", self.manual.click),
                   ("Ctrl+E", self.edit_button.click), ("Ctrl+Shift+U", self.copy_user.click),
                   ("Ctrl+Shift+P", self.copy_password.click), ("Ctrl+Shift+O", self.website_button.click))
        for sequence, callback in actions:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(lambda cb=callback: cb() if not self._locked_view and not self._jobs and
                QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None else None)
            self.shortcuts.append(shortcut)
        lock = QShortcut(QKeySequence("Ctrl+L"), self)
        lock.setContext(Qt.ShortcutContext.ApplicationShortcut)
        lock.activated.connect(self.lock_vault)
        self.shortcuts.append(lock)
        context = QShortcut(QKeySequence("Shift+F10"), self.navigation)
        context.setContext(Qt.ShortcutContext.WidgetShortcut)
        context.activated.connect(lambda: self.category_menu(self.navigation.visualItemRect(self.navigation.currentItem()).center())
                                  if self.navigation.currentItem() else None)
        self.shortcuts.append(context)

    def show_health(self):
        self.management_dialog("HealthDialog")

    def selected_entry(self):
        row = self.accounts.currentRow()
        if self._locked_view or getattr(self.store, "locked", False) or not 0 <= row < len(self.visible_ids):
            return None
        return self.store.entries.get(self.visible_ids[row])

    def toggle_entry_flag(self, field):
        entry = self.selected_entry()
        if entry is None or self._jobs:
            return
        store, revision = self.store, self.store.revision
        value = not getattr(entry, field)
        try:
            callback = lambda: set_entry_flag(store, entry.entry_id, field, value, revision)
            run_job(self, callback) if isinstance(store, VaultStore) else callback()
            self.refresh_accounts()
            self.status.setText(("已收藏" if value else "已取消收藏") if field == "favorite" else ("已置顶" if value else "已取消置顶"))
        except ImportProblem as exc:
            self.status.setText(str(exc))

    def open_website(self):
        entry = self.selected_entry()
        if entry is None or self._jobs:
            return
        from .health import website_url
        from PySide6.QtGui import QDesktopServices
        try:
            url = website_url(entry.record.url)
            if not QDesktopServices.openUrl(url):
                raise ImportProblem("无法打开默认浏览器，请检查系统浏览器设置")
            self.status.setText("已在默认浏览器打开网站")
        except ImportProblem as exc:
            self.status.setText(str(exc))

    def drop_into_category(self, assignment, category):
        if self._locked_view or self._jobs or assignment.store is not self.store:
            return False
        try:
            callback = lambda: assignment.commit(add=(category,))
            changed = run_job(self, callback) if isinstance(self.store, VaultStore) else callback()
            self.refresh_accounts()
            self.status.setText("分类已添加，其他分类保持不变。" if changed else "所选账号已有此分类。")
            return True
        except ImportProblem as exc:
            self.status.setText(str(exc))
            return False

    def category_menu(self, position):
        if self._locked_view or self._jobs:
            return
        item = self.navigation.itemAt(position)
        if item is None:
            return
        category = item.data(Qt.ItemDataRole.UserRole)
        if not category:
            return
        from .appearance import RoundedMenu
        from .management_ui import confirmed
        edit, epoch = OrganizationEdit(self.store), self.epoch
        menu = RoundedMenu(self)
        rename = menu.addAction("重命名分类")
        remove = menu.addAction("删除分类（保留账号）")
        chosen = menu.exec(self.navigation.viewport().mapToGlobal(position))
        menu.deleteLater()
        if epoch != self.epoch or self._locked_view:
            return
        if chosen is rename:
            self.management_dialog("RenameCategoryDialog", category)
        elif chosen is remove and confirmed(self, "删除分类", "删除分类并移除当前账号上的对应标签？账号和历史均保留。"):
            try:
                callback = lambda: edit.commit("remove", name=category)
                run_job(self, callback) if isinstance(self.store, VaultStore) else callback()
                self.refresh_accounts()
            except ImportProblem as exc:
                self.status.setText(str(exc))

    def new_category(self):
        self.management_dialog("NewCategoryDialog")

    def assign_categories(self):
        ids = [self.visible_ids[index.row()] for index in self.accounts.selectionModel().selectedRows()
               if index.row() < len(self.visible_ids)]
        if ids:
            self.management_dialog("AssignCategoriesDialog", ids)

    def manage_categories(self):
        self.management_dialog("CategoriesDialog")

    def manage_batch(self):
        ids = [self.visible_ids[index.row()] for index in self.accounts.selectionModel().selectedRows()
               if index.row() < len(self.visible_ids)]
        if ids:
            self.management_dialog("BatchDialog", ids)

    def manage_backups(self):
        if isinstance(self.store, VaultStore):
            self.management_dialog("BackupsDialog")

    def export_data(self):
        self.management_dialog("ExportDialog")

    def show_history(self):
        from .history_ui import HistoryDialog
        row = self.accounts.currentRow()
        if self._locked_view or not 0 <= row < len(self.visible_ids):
            return
        try:
            dialog = HistoryDialog(self.store, self.visible_ids[row], self)
        except ImportProblem as exc:
            self.status.setText(str(exc))
            return
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refresh_accounts()
                self.status.setText("账号历史已恢复，恢复前内容已保留。" if dialog.changed else "内容相同，无需恢复。")
        finally:
            dialog.clear_sensitive()
            dialog.deleteLater()

    def set_actions(self):
        from .shell import refresh_vault_identity
        refresh_vault_identity(self)
        warning = getattr(self.store, "backup_warning", "") if not self._locked_view else ""
        self.backup_notice.setText(warning)
        self.backup_notice.setVisible(bool(warning))
        busy = bool(self._jobs or (self.worker and self.worker.isRunning()))
        unlocked = not getattr(self.store, "locked", False) and not self._locked_view
        enabled = not busy and unlocked
        self.new_category_button.setEnabled(enabled)
        self.assign_categories_button.setEnabled(enabled and bool(self.accounts.selectionModel().selectedRows()))
        self.categories_button.setEnabled(enabled)
        self.export_button.setEnabled(enabled)
        self.batch_button.setEnabled(enabled and bool(self.accounts.selectionModel().selectedRows()))
        self.accounts.setDragEnabled(enabled)
        self.manual.setEnabled(enabled)
        self.file.setEnabled(enabled)
        self.search.setEnabled(unlocked)
        self.edit_button.setEnabled(enabled and 0 <= self.accounts.currentRow() < len(self.visible_ids))
        selected = enabled and 0 <= self.accounts.currentRow() < len(self.visible_ids)
        entry = self.store.entries.get(self.visible_ids[self.accounts.currentRow()]) if selected else None
        self.copy_user.setEnabled(bool(entry and entry.record.username))
        self.copy_password.setEnabled(bool(entry and entry.record.password not in (None, "")))
        self.delete_button.setEnabled(bool(entry))
        self.history_button.setEnabled(bool(entry))
        self.trash_button.setEnabled(enabled)
        self.health_button.setEnabled(enabled)
        self.favorites_only.setEnabled(enabled)
        self.sort_order.setEnabled(enabled)
        self.favorite_button.setEnabled(bool(entry))
        self.pin_button.setEnabled(bool(entry))
        self.website_button.setEnabled(bool(entry and entry.record.url))
        persistent_unlocked = isinstance(self.store, VaultStore) and unlocked
        self.vault_manager_button.setEnabled(not busy)
        self.open_vault_button.setEnabled(not busy)
        for action, button in self.vault_buttons.items():
            button.setEnabled(persistent_unlocked if action == "lock" else
                              not busy and (action == "restore" or persistent_unlocked))

    def _switch_allowed(self):
        if not isinstance(self.store, VaultStore) and self.store.entries:
            return QMessageBox.question(self, "切换模式", "切换将丢弃当前内存演示数据，继续？") == QMessageBox.StandardButton.Yes
        return True

    def use_vault(self, store):
        self.clipboard_guard.clear_owned()
        if isinstance(self.store, VaultStore):
            self.store.lock()
        self.store = store
        if self.catalog is not None:
            store.backup_exclusions = self.catalog.entries
        self.current_vault_name = store.path.stem
        if self.catalog is not None:
            try:
                self.catalog.register(store.path)
                self.current_vault_name = self.catalog.entries()[self.catalog.key(store.path)]
            except ImportProblem as exc:
                QMessageBox.warning(self, "保险库已打开，但未记入列表", str(exc))
        self._locked_view = False
        self._lock_pending = False
        self.idle_guard.touch()
        self.epoch += 1
        self.vault_label.setToolTip(str(store.path))
        self.refresh_accounts()
        self.set_actions()

    def show_vault_manager(self):
        from .catalog import VaultCatalog
        from .vault_manager_ui import VaultManagerDialog
        if self._jobs:
            return
        if self.catalog is None:
            self.catalog = VaultCatalog()
        dialog = VaultManagerDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def create_vault(self):
        if not self._switch_allowed():
            return
        from .catalog import VaultCatalog
        from .vault_manager_ui import CreateVaultDialog
        catalog = self.catalog or VaultCatalog()
        dialog = CreateVaultDialog(catalog.new_path(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            dialog.password.clear()
            dialog.repeated.clear()
            dialog.deleteLater()
            return
        path, password, name = dialog.path.text(), dialog.password.text(), dialog.name.text().strip()
        dialog.password.clear()
        dialog.repeated.clear()
        dialog.deleteLater()
        try:
            store = run_job(self, lambda: VaultStore.create(path, password), "正在创建加密保险库……")
            self.use_vault(store)
            self.current_vault_name = name
            if self.catalog is not None:
                try:
                    self.catalog.register(store.path, name)
                except ImportProblem as exc:
                    QMessageBox.warning(self, "保险库已创建，但名称未保存", str(exc))
            self.refresh_accounts()
            self.status.setText("保险库已创建，账号将保存到此保险库。")
        except ImportProblem as exc:
            QMessageBox.warning(self, "创建失败", str(exc))

    def add_existing_vault(self):
        """Only the manager's Add Existing action opens a file chooser."""
        path, _ = QFileDialog.getOpenFileName(self, "添加已有保险库", str(data_root()),
            "保险库 (*.lmr)", options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            return self.open_vault(path)

    def open_vault(self, path=None):
        if not path or isinstance(path, bool):
            return self.show_vault_manager()
        if not self._switch_allowed():
            return
        password, ok = QInputDialog.getText(self, "解锁保险库", "主密码：", QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            self.use_vault(run_job(self, lambda: VaultStore.unlock(path, password), "正在验证主密码与文件……"))
            self.status.setText("已打开保险库，选择账号即可查看详情。")
            return True
        except ImportProblem as exc:
            QMessageBox.warning(self, "无法解锁", str(exc))

    def lock_vault(self):
        if isinstance(self.store, VaultStore) and not self._locked_view:
            self._locked_view = True
            from PySide6.QtGui import QDrag
            from PySide6.QtWidgets import QMenu
            if self.accounts.drag_assignment is not None:
                QDrag.cancel()
            for menu in self.findChildren(QMenu):
                menu.close()
            self.store.request_lock()
            self.epoch += 1
            self.clipboard_guard.clear_owned()
            for dialog in self.findChildren(NativeDialog):
                if not getattr(dialog, "vault_overview", False):
                    dialog.hide()
            self.accounts.setRowCount(0)
            self.visible_ids = []
            from .shell import show_details, refresh_navigation
            show_details(self)
            refresh_navigation(self)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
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
        for dialog in reversed(self.findChildren(NativeDialog)):
            if getattr(dialog, "vault_overview", False):
                continue
            dialog.reject()
            if dialog is self.settings:
                continue
            from PySide6.QtWidgets import QListWidget
            for widget in dialog.findChildren(QWidget):
                if isinstance(widget, (QLineEdit, QPlainTextEdit, QLabel, QComboBox)):
                    widget.blockSignals(True)
                    widget.clear()
                elif isinstance(widget, QCheckBox):
                    widget.blockSignals(True)
                    widget.setText("")
                    widget.setChecked(False)
                elif isinstance(widget, QListWidget):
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
            self.status.flash("已复制，30 秒后仅清理本次复制的内容。")

    def delete_selected(self):
        row = self.accounts.currentRow()
        if not 0 <= row < len(self.visible_ids) or self._locked_view:
            return
        try:
            action = TrashAction(self.store, self.visible_ids[row])
            if QMessageBox.question(self, "移入回收站", "确认移入回收站？只保留最近 30 条，超出的最早记录将自动清除；旧备份不受影响。",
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

    def restore_vault(self, path=None):
        if not isinstance(self.store, VaultStore) or self.store.locked:
            self.recover_vault()
            return
        if not path or isinstance(path, bool):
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
                       "恢复会替换整个账号集合、回收站、分类及备份保留设置，并先备份当前保险库。备份内启用的自动清理策略也会生效，当前主密码保持不变。确认恢复？")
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
            checked = run_job(self, lambda: VaultStore.unlock(path, password, enforce_trash_limit=False), "正在检查备份……")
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
            self.empty_state.hide()
            self.clear_search.hide()
            self.set_actions()
            return
        row = self.accounts.currentRow()
        selected_ids = {self.visible_ids[index.row()] for index in self.accounts.selectionModel().selectedRows()
                        if index.row() < len(self.visible_ids)}
        selected = self.visible_ids[row] if 0 <= row < len(self.visible_ids) else None
        from .shell import refresh_navigation, show_details
        refresh_navigation(self)
        rows = search_entries(self.store, self.search.text())
        category = self.navigation.currentItem().data(Qt.ItemDataRole.UserRole) if self.navigation.currentItem() else None
        rows = [e for e in rows if category is None or
                (category == "" and not self.store.entries[e.entry_id].record.tags) or
                category in self.store.entries[e.entry_id].record.tags]
        rows = order_summaries(rows, self.store.entries, self.sort_order.currentData(), self.favorites_only.isChecked())
        self.visible_ids = [entry.entry_id for entry in rows]
        self.accounts.blockSignals(True)
        fill(self.accounts, [(f"{'↑ ' if self.store.entries[e.entry_id].pinned else ''}{'★ ' if self.store.entries[e.entry_id].favorite else ''}{e.name or e.url or '未命名账号'}\n{e.username or '未填写用户名'}",) for e in rows])
        for i, entry in enumerate(rows):
            self.accounts.item(i, 0).setData(Qt.ItemDataRole.UserRole, (entry.name or entry.url or "未")[:1])
        self.accounts.clearSelection()
        self.accounts.setCurrentCell(-1, -1)
        for index, entry_id in enumerate(self.visible_ids):
            if entry_id in selected_ids:
                self.accounts.selectionModel().select(self.accounts.model().index(index, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if selected in self.visible_ids:
            self.accounts.selectionModel().setCurrentIndex(
                self.accounts.model().index(self.visible_ids.index(selected), 0),
                QItemSelectionModel.SelectionFlag.NoUpdate)
        self.accounts.blockSignals(False)
        if selected not in self.visible_ids and rows:
            self.accounts.selectRow(0)
        show_details(self)
        self.result_count.setText(f"显示 {len(rows)} / {len(self.store.entries)} 条账号" + (" · 没有匹配结果" if not rows and self.store.entries else ""))
        if isinstance(self.store, VaultStore) and not self.store.locked:
            self.vault_label.setText(f"{self.current_vault_name} · 已解锁")
        self.set_actions()

    def edit_selected(self):
        index = self.accounts.currentRow()
        if 0 <= index < len(self.visible_ids):
            self.edit_entry(self.visible_ids[index])

    def edit_entry(self, entry_id):
        from .edit_ui import EditDialog
        if getattr(self.store, "locked", False) or self._locked_view:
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

    def add_manual(self):
        current = self.navigation.currentItem()
        category = current.data(Qt.ItemDataRole.UserRole) if current else None
        dialog = ManualDialog(self, default_categories=(category,) if category else ())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            review = self.store.begin((dialog.row,), "手动录入")
            _, assessment = review.current()
            if assessment.kind in ("new", "incomplete"):
                review.decide("add")
                try:
                    if isinstance(self.store, VaultStore):
                        run_job(self, lambda: review.commit(confirmed=True))
                    else:
                        review.commit(confirmed=True)
                    self.refresh_accounts()
                    self.status.setText("账号已保存")
                except ImportProblem as exc:
                    QMessageBox.warning(self, "未保存", str(exc))
                finally:
                    review.cancel()
            else:
                review.cancel()
                self.start_review((dialog.row,), "手动录入")
        for editor in dialog.inputs.values():
            editor.clear()
        dialog.row = None
        dialog.deleteLater()

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入 CSV / JSON", "", "导入文件 (*.csv *.json)", options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            self.load_file(path)

    def load_file(self, path):
        if self.worker and self.worker.isRunning():
            return
        self.import_source = "CSV / JSON"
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
        self.save_preferences()
        self.clipboard_guard.clear_owned()
        self.idle_guard.timer.stop()
        event.accept()
