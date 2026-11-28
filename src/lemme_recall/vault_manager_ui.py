"""多保险库管理与默认路径创建表单。"""
from pathlib import Path
from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit,
    QPushButton, QLabel, QFileDialog, QInputDialog, QMessageBox,
    QAbstractItemView, QHeaderView,
)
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
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addWidget(button('取消', 'arrow', self.reject))
        self.create = button('创建保险库', 'plus', self.validate, 'primary')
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
        if not self.name.text().strip():
            self.error.setText('请输入保险库名称')
        elif len(self.password.text()) < 12:
            self.error.setText('主密码至少需要 12 个字符')
        elif self.password.text() != self.repeated.text():
            self.error.setText('两次主密码不一致')
        else:
            self.accept()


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
        for widget in (self.open_button, self.rename_button, self.delete_button, self.forget_button):
            actions.addWidget(widget)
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
        self.owner.open_vault()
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
        answer = QMessageBox.question(self, '删除保险库文件',
            f'将以下文件移入系统回收站：\n{path}\n\n该库会关闭，备份仍保留。确认删除？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.owner._jobs:
            self.notice.setText('当前操作仍在进行，请完成后再删除。')
            return
        active = getattr(self.owner.store, 'path', None)
        if active and self.catalog.key(active) == path:
            self.owner.lock_vault()
        try:
            self.catalog.delete_file(path, QFile.moveToTrash)
            self.refresh()
            self.notice.setText('已移入系统回收站，备份仍保留。')
        except ImportProblem as exc:
            QMessageBox.warning(self, '删除未完成', str(exc))
