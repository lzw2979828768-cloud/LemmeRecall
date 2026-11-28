"""多保险库管理与默认路径创建表单。"""
from pathlib import Path
from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
    QPushButton, QLabel, QFileDialog, QInputDialog, QMessageBox,
    QAbstractItemView, QHeaderView, QCheckBox, QMenu,
)
from .appearance import Button as QPushButton, DesignDialog as QDialog, mark_invalid, RoundedMenu

from .domain import ImportProblem
from .shell import label, button


class CreateVaultDialog(QDialog):
    def __init__(self, default_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle('创建保险库')
        self.resize(620, 350)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(label('一个保险库，一个独立空间', 'pageTitle'))
        form = QFormLayout()
        self.name = QLineEdit('个人保险库')
        self.path = QLineEdit(str(default_path))
        self.path.setReadOnly(True)
        self.path.setCursorPosition(0)
        self.path.setToolTip(str(default_path))
        location = QHBoxLayout()
        location.addWidget(self.path, 1)
        location.addWidget(button('更改位置', 'folder', self.choose_path))
        form.addRow('名称', self.name)
        form.addRow('保存到', location)
        self.password = QLineEdit()
        self.repeated = QLineEdit()
        for field in (self.password, self.repeated):
            field.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText('至少 12 个字符')
        form.addRow('主密码', self.password)
        form.addRow('再次输入', self.repeated)
        layout.addLayout(form)
        self.error = label('', 'error')
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addWidget(button('取消', 'arrow', self.reject))
        self.create = button('创建保险库', 'plus', self.validate, 'primary')
        self.create.setDefault(True)
        actions.addWidget(self.create)
        layout.addLayout(actions)

    def choose_path(self):
        path, _ = QFileDialog.getSaveFileName(self, '选择保险库位置', self.path.text(),
            '保险库 (*.lmr)', options=QFileDialog.Option.DontUseNativeDialog)
        if path:
            self.path.setText(path if path.lower().endswith('.lmr') else path + '.lmr')
            self.path.setCursorPosition(0)
            self.path.setToolTip(self.path.text())

    def validate(self):
        for field in (self.name, self.password, self.repeated):
            mark_invalid(field, False)
        invalid = None
        if not self.name.text().strip():
            self.error.setText('请输入保险库名称')
            invalid = self.name
        elif len(self.password.text()) < 12:
            self.error.setText('主密码至少需要 12 个字符')
            invalid = self.password
        elif self.password.text() != self.repeated.text():
            self.error.setText('两次主密码不一致')
            invalid = self.repeated
        else:
            self.error.clear()
            self.accept()
        if invalid is not None:
            mark_invalid(invalid, True)
            invalid.setFocus()


class DeleteVaultDialog(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setWindowTitle('删除保险库')
        self.resize(620, 300)
        self.directories = []
        layout = QVBoxLayout(self)
        info = label(f'将所选保险库移入系统回收站：\n{path}')
        info.setWordWrap(True)
        layout.addWidget(info)
        self.with_backups = QCheckBox('同步删除属于此保险库的备份')
        layout.addWidget(self.with_backups)
        hint = label('核对自动备份和已登记的手动备份。以前另存的备份可补选目录；不会删除其他保险库或无法识别的文件。', 'muted')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(button('补选其他备份目录', 'folder', self.add_directory))
        self.directory_label = label('', 'muted')
        self.directory_label.setWordWrap(True)
        layout.addWidget(self.directory_label)
        actions = QHBoxLayout()
        actions.addWidget(button('取消', 'arrow', self.reject))
        confirm = button('删除文件', 'trash', self.accept, 'danger')
        self.with_backups.toggled.connect(lambda checked: confirm.setText('核对备份并继续' if checked else '删除文件'))
        actions.addWidget(confirm)
        layout.addLayout(actions)

    def add_directory(self):
        directory = QFileDialog.getExistingDirectory(self, '选择备份目录', '',
            options=QFileDialog.Option.DontUseNativeDialog)
        if directory and directory not in self.directories:
            self.directories.append(directory)
            self.with_backups.setChecked(True)
            self.directory_label.setText('补选目录：' + '；'.join(self.directories))


class VaultManagerDialog(QDialog):
    vault_overview = True  # 名称和位置不含解锁内容；锁定时可保留此管理窗口。

    def __init__(self, owner):
        super().__init__(owner)
        from .ui import table
        self.owner = owner
        self.catalog = owner.catalog
        self.paths = []
        self.setWindowTitle('我的保险库')
        self.resize(900, 570)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(label('我的保险库', 'pageTitle'))
        location = label('默认位置：' + str(self.catalog.default_directory), 'muted')
        location.setWordWrap(True)
        layout.addWidget(location)
        header = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索保险库名称或位置')
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName('搜索保险库名称或位置')
        header.addWidget(self.search, 1)
        header.addWidget(button('添加已有', 'folder', self.add_existing))
        header.addWidget(button('创建保险库', 'plus', self.create_vault, 'primary'))
        layout.addLayout(header)
        self.rows = table(['名称', '位置', '状态'])
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.rows.setWordWrap(False)
        self.rows.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.rows.verticalHeader().setDefaultSectionSize(44)
        self.rows.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.rows.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.rows.setColumnWidth(0, 180)
        self.rows.setColumnWidth(2, 120)
        self.rows.setAccessibleName("保险库列表")
        self.rows.cellDoubleClicked.connect(lambda *_: self.open_selected())
        layout.addWidget(self.rows, 1)
        self.notice = label('', 'notice')
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        actions = QHBoxLayout()
        self.open_button = button('打开 / 解锁', 'lock', self.open_selected, 'primary')
        self.rename_button = button('重命名', 'edit', self.rename)
        self.delete_button = button('删除文件', 'trash', self.delete)
        self.forget_button = button('从列表移除', 'more', self.forget)
        actions.addWidget(self.open_button)
        self.more_menu = RoundedMenu(self)
        self.more_actions = []
        for widget, callback in ((self.rename_button, self.rename), (self.delete_button, self.delete), (self.forget_button, self.forget)):
            widget.setParent(self)
            widget.hide()
            action = self.more_menu.addAction(widget.text())
            action.triggered.connect(callback)
            self.more_actions.append((widget, action))
        more = button('更多操作', 'more', lambda: self.more_menu.exec(more.mapToGlobal(more.rect().bottomLeft())))
        actions.addWidget(more)
        actions.addStretch()
        actions.addWidget(button('刷新', 'folder', self.refresh))
        layout.addLayout(actions)
        self.search.textChanged.connect(self.refresh)
        self.rows.itemSelectionChanged.connect(self.set_actions)
        self.refresh()

    def selected(self):
        row = self.rows.currentRow()
        return self.paths[row] if 0 <= row < len(self.paths) else None

    def set_actions(self):
        path = self.selected()
        exists = bool(path and Path(path).is_file())
        self.open_button.setEnabled(exists)
        self.delete_button.setEnabled(exists)
        self.rename_button.setEnabled(bool(path))
        self.forget_button.setEnabled(bool(path))
        for widget, action in self.more_actions:
            action.setEnabled(widget.isEnabled())

    def refresh(self, *args):
        from .ui import fill
        selected = self.selected()
        try:
            entries = self.catalog.entries()
        except ImportProblem as exc:
            self.notice.setText(str(exc))
            return
        query = self.search.text().strip().casefold()
        self.paths = [p for p, name in entries.items() if query in (name + ' ' + p).casefold()]
        self.rows.blockSignals(True)
        active = getattr(self.owner.store, 'path', None)
        fill(self.rows, [(entries[p], p, '文件不存在' if not Path(p).is_file() else
            ('当前 · 已锁定' if self.owner._locked_view else '当前 · 已解锁') if active and self.catalog.key(active) == p else '未打开')
            for p in self.paths])
        for row, path in enumerate(self.paths):
            self.rows.item(row, 1).setToolTip(path)
        self.rows.blockSignals(False)
        if self.paths:
            self.rows.selectRow(self.paths.index(selected) if selected in self.paths else 0)
        self.notice.setText(f'共 {len(self.paths)} 个保险库。双击打开，重命名只修改显示名称。')
        self.set_actions()

    def create_vault(self):
        self.owner.create_vault()
        self.refresh()

    def add_existing(self):
        self.owner.add_existing_vault()
        self.refresh()

    def open_selected(self):
        path = self.selected()
        active = getattr(self.owner.store, 'path', None)
        if path and active and self.catalog.key(active) == path and not self.owner._locked_view:
            self.accept()
        elif path and self.owner.open_vault(path):
            self.accept()

    def rename(self):
        path = self.selected()
        if not path:
            return
        try:
            name, ok = QInputDialog.getText(self, '重命名保险库', '显示名称（不改变文件位置）：',
                text=self.catalog.entries()[path])
            if ok:
                self.catalog.register(path, name)
                active = getattr(self.owner.store, 'path', None)
                if active and self.catalog.key(active) == path:
                    self.owner.current_vault_name = name.strip()
                    self.owner.refresh_accounts()
                self.refresh()
        except ImportProblem as exc:
            QMessageBox.warning(self, '未重命名', str(exc))

    def forget(self):
        path = self.selected()
        if not path:
            return
        if Path(path).is_file() and Path(path).is_relative_to(self.catalog.default_directory.resolve()):
            self.notice.setText('默认目录中的文件会被自动发现；如需移除，请使用删除文件。')
            return
        if QMessageBox.question(self, '从列表移除', '仅移除列表记录，保留保险库文件及备份。继续？') != QMessageBox.StandardButton.Yes:
            return
        try:
            self.catalog.remove(path)
            self.refresh()
        except ImportProblem as exc:
            QMessageBox.warning(self, '未移除', str(exc))

    def delete(self):
        path = self.selected()
        if not path:
            return
        dialog = DeleteVaultDialog(path, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        with_backups, directories = dialog.with_backups.isChecked(), tuple(dialog.directories)
        dialog.deleteLater()
        if not accepted:
            return
        if self.owner._jobs:
            self.notice.setText('当前操作仍在进行，请完成后再删除。')
            return
        active = getattr(self.owner.store, 'path', None)
        plan = None
        try:
            if with_backups:
                from .ui import run_job
                from .vault import VaultStore
                excluded = tuple(self.catalog.entries())
                if active and self.catalog.key(active) == path and not self.owner._locked_view:
                    plan = run_job(self, lambda: self.owner.store.deletion_plan(directories, excluded), '正在核对备份归属……')
                else:
                    password, ok = QInputDialog.getText(self, '验证备份归属', '所选保险库的主密码：', QLineEdit.EchoMode.Password)
                    if not ok:
                        return
                    plan = run_job(self, lambda: VaultStore.inspect_deletion(path, password, directories, excluded), '正在核对备份归属……')
                message = (f'将删除所选保险库和 {len(plan.backups)} 份对应备份，均移入系统回收站。'
                           f'\n另有 {plan.unrecognized} 个其他库或无法识别的文件会保留。确认删除？')
                if QMessageBox.question(self, '确认删除范围', message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
            if active and self.catalog.key(active) == path:
                self.owner.lock_vault()
            self.catalog.delete_file(path, QFile.moveToTrash, plan=plan)
            self.refresh()
            self.notice.setText(f'保险库及 {len(plan.backups)} 份备份已移入系统回收站。' if plan else '已移入系统回收站，备份仍保留。')
        except ImportProblem as exc:
            self.refresh()
            QMessageBox.warning(self, '删除未完成', str(exc))
