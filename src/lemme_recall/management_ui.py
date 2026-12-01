"""Rounded, revision-bound organization, backup and transfer dialogs."""
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QSize, QPointF
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLineEdit, QListWidget,
    QFileDialog, QMessageBox, QAbstractItemView, QCheckBox, QScrollArea, QWidget, QFrame)
from .appearance import DesignDialog, RoundedComboBox, error_label, COLORS, RADIUS
from .shell import button, label, NavigationDelegate
from .application import OrganizationEdit, CategoryAssignment
from .domain import ImportProblem
from .vault import VaultStore


def confirmed(parent, title, message):
    return QMessageBox.question(parent, title, message,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


class ManagedDialog(DesignDialog):
    def __init__(self, owner, title, hint):
        super().__init__(owner)
        self.owner, self.store = owner, owner.store
        self.setWindowTitle(title)
        self.resize(620, 480)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(24, 24, 24, 24)
        self.body.setSpacing(16)
        self.body.addWidget(label(title, "pageTitle"))
        description = label(hint, "muted")
        description.setWordWrap(True)
        self.body.addWidget(description)
        self.error = error_label(self.body)

    def perform(self, callback):
        from .ui import run_job
        if self.owner._locked_view or getattr(self.store, "locked", False):
            return False
        try:
            if isinstance(self.store, VaultStore):
                run_job(self, callback)
            else:
                callback()
            self.error.clear()
            self.owner.refresh_accounts()
            return True
        except ImportProblem as exc:
            self.error.setText(str(exc))
            return False


class NewCategoryDialog(ManagedDialog):
    def __init__(self, owner):
        super().__init__(owner, "新建分类", "分类创建后会直接出现在左侧，暂时没有账号也会保留。")
        self.resize(440, 250)
        self.edit = OrganizationEdit(self.store)
        self.created = None
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText("例如：工作、学习、个人")
        self.name.setAccessibleName("新分类名称")
        self.body.addWidget(label("分类名称", "section"))
        self.body.addWidget(self.name)
        actions = QHBoxLayout()
        actions.addWidget(button("取消", "arrow", self.reject))
        save = button("创建分类", "plus", self.save, "primary")
        save.setDefault(True)
        actions.addWidget(save)
        self.body.addLayout(actions)
        self.name.setFocus()

    def save(self):
        name = self.name.text().strip()
        if self.perform(lambda: self.edit.commit("create", target=name)):
            self.created = name
            self.accept()


class CategoryCheckBox(QCheckBox):
    """Keep native check state, keyboard and accessibility with a legible indicator."""
    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text().replace("&&", "&")) + 48, 40)

    def minimumSizeHint(self):
        return QSize(100, 40)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        row = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(COLORS["accent"]), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["hover"] if self.underMouse() else COLORS["surface"]))
        painter.drawRoundedRect(row, RADIUS["control"], RADIUS["control"])
        box = QRectF(10, (self.height() - 18) / 2, 18, 18)
        state = self.checkState()
        active = state != Qt.CheckState.Unchecked
        painter.setPen(QPen(QColor(COLORS["accent"] if active else COLORS["input_border"]), 1.2))
        painter.setBrush(QColor(COLORS["accent"] if active else COLORS["surface"]))
        painter.drawRoundedRect(box, 5, 5)
        if active:
            painter.setPen(QPen(QColor(COLORS["surface"]), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            y = box.center().y()
            if state == Qt.CheckState.PartiallyChecked:
                painter.drawLine(QPointF(15, y), QPointF(23, y))
            else:
                painter.drawLine(QPointF(14, y), QPointF(18, y + 4))
                painter.drawLine(QPointF(18, y + 4), QPointF(24, y - 4))
        painter.setFont(self.font())
        painter.setPen(QColor(COLORS["text"]))
        rect = row.adjusted(38, 0, -8, 0)
        text = painter.fontMetrics().elidedText(self.text().replace("&&", "&"), Qt.TextElideMode.ElideRight, int(rect.width()))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class AssignCategoriesDialog(ManagedDialog):
    def __init__(self, owner, ids):
        super().__init__(owner, "设置账号分类", f"已选择 {len(ids)} 个账号。勾选添加分类，取消勾选移除分类；未调整的分类保持原样。")
        self.resize(540, 480)
        self.assignment = CategoryAssignment(self.store, ids)
        self.changed = False
        self.search = QLineEdit()
        self.search.setPlaceholderText("查找分类")
        self.search.setAccessibleName("查找分类")
        self.body.addWidget(self.search)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QFrame()
        content.setObjectName("card")
        choices = QVBoxLayout(content)
        choices.setContentsMargins(16, 12, 16, 12)
        self.checks, self.initial = {}, {}
        for category in self.store.categories:
            count = sum(category in self.store.entries[key].record.tags for key in ids)
            state = Qt.CheckState.Checked if count == len(ids) else Qt.CheckState.PartiallyChecked if count else Qt.CheckState.Unchecked
            check = CategoryCheckBox(category.replace("&", "&&"))
            check.setToolTip(category)
            check.setAccessibleName(category)
            check.setMinimumHeight(36)
            check.setTristate(state == Qt.CheckState.PartiallyChecked)
            check.setCheckState(state)
            if state == Qt.CheckState.PartiallyChecked:
                check.setToolTip("部分账号已有此分类；保持横线不改变，勾选添加到全部，取消勾选从全部移除")
            self.checks[category], self.initial[category] = check, state
            choices.addWidget(check)
        self.empty = label("还没有分类，请先点击左侧分类标题旁的 ＋ 新建。" if not self.checks else "没有匹配的分类", "muted")
        self.empty.setWordWrap(True)
        choices.addWidget(self.empty)
        self.empty.setVisible(not self.checks)
        choices.addStretch()
        scroll.setWidget(content)
        self.body.addWidget(scroll, 1)
        if len(ids) > 1:
            hint = label("横线表示仅部分账号属于此分类；不调整时保留各自归属。", "caption")
            hint.setWordWrap(True)
            self.body.addWidget(hint)
        actions = QHBoxLayout()
        actions.addWidget(button("取消", "arrow", self.reject))
        actions.addStretch()
        self.save_button = button("保存分类", "tag", self.save, "primary")
        self.save_button.setEnabled(bool(self.checks))
        actions.addWidget(self.save_button)
        self.body.addLayout(actions)
        self.search.textChanged.connect(self.filter)

    def filter(self, query):
        matches = 0
        for name, check in self.checks.items():
            visible = query.casefold() in name.casefold()
            check.setVisible(visible)
            matches += visible
        self.empty.setVisible(not matches)

    def save(self):
        add, remove = [], []
        for name, check in self.checks.items():
            state = check.checkState()
            if state == self.initial[name] or state == Qt.CheckState.PartiallyChecked:
                continue
            (add if state == Qt.CheckState.Checked else remove).append(name)
        def commit():
            self.changed = self.assignment.commit(add=add, remove=remove)
        if self.perform(commit):
            self.owner.status.setText("分类已保存，其他分类保持不变。" if self.changed else "分类未变化。")
            self.accept()


class CategoriesDialog(ManagedDialog):
    def __init__(self, owner):
        super().__init__(owner, "管理分类", "空分类也会保留。删除分类只移除当前账号上的对应标签，不删除账号；历史和回收站保留原内容。")
        self.rows = QListWidget()
        self.rows.setObjectName("navigation")
        self.rows.setItemDelegate(NavigationDelegate(self.rows))
        self.body.addWidget(self.rows, 1)
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText("输入新分类名称，或选择分类后重命名")
        self.name.setAccessibleName("分类名称")
        self.body.addWidget(self.name)
        self.rows.currentTextChanged.connect(self.name.setText)
        actions = QHBoxLayout()
        for text, glyph, action in (("新建分类", "plus", "create"), ("重命名", "edit", "rename"), ("删除分类", "trash", "remove")):
            actions.addWidget(button(text, glyph, lambda checked=False, a=action: self.change(a)))
        self.body.addLayout(actions)
        self.reload()

    def reload(self):
        self.rows.clear()
        self.rows.addItems(self.store.categories)
        self.name.clear()

    def change(self, action):
        selected = self.rows.currentItem()
        name = selected.text() if selected else ""
        edit = OrganizationEdit(self.store)
        if action == "remove" and not confirmed(self, "删除分类", "移除所选分类及当前账号上的对应标签？账号、历史和回收站均保留。"):
            return
        target = self.name.text()
        if self.perform(lambda: edit.commit(action, name=name, target=target)):
            self.reload()


class BatchDialog(ManagedDialog):
    def __init__(self, owner, ids):
        super().__init__(owner, "批量管理账号", f"已选择 {len(ids)} 个账号。替换分类将清除这些账号的现有分类，再设置为目标分类，旧分类保留在账号历史中。")
        self.resize(560, 320)
        self.ids = tuple(ids)
        self.edit = OrganizationEdit(self.store)
        self.target = RoundedComboBox()
        self.target.addItem("默认分组（清除分类）", "")
        for category in self.store.categories:
            self.target.addItem(category, category)
        self.body.addWidget(label("目标分类", "section"))
        self.body.addWidget(self.target)
        self.body.addStretch()
        actions = QHBoxLayout()
        actions.addWidget(button("移入回收站", "trash", lambda: self.change("trash"), "danger"))
        actions.addStretch()
        actions.addWidget(button("替换全部分类", "folder", lambda: self.change("move"), "primary"))
        self.body.addLayout(actions)

    def change(self, action):
        message = (f"将 {len(self.ids)} 个账号移入回收站？回收站最多保留最近 30 条，超出部分不能从回收站恢复。"
                   if action == "trash" else f"替换所选 {len(self.ids)} 个账号的全部分类？账号内容不会合并或覆盖其他账号。")
        if not confirmed(self, "确认批量操作", message):
            return
        target = self.target.currentData()
        if self.perform(lambda: self.edit.commit(action, ids=self.ids, target=target)):
            self.owner.clipboard_guard.clear_owned()
            self.accept()


class BackupsDialog(ManagedDialog):
    def __init__(self, owner):
        super().__init__(owner, "备份管理", "仅列出已核实属于当前库的备份。清理移入系统回收站；手动备份和已登记为独立保险库的文件不参与自动清理。")
        from .ui import table
        self.resize(760, 520)
        self.rows = table(["时间（本地）", "大小", "类型"])
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.body.addWidget(self.rows, 1)
        retention = QHBoxLayout()
        retention.addWidget(label("自动备份保留数量", "section"))
        self.keep = RoundedComboBox()
        for title, value in (("全部保留", 0), ("最近 5 份", 5), ("最近 10 份", 10), ("最近 30 份", 30)):
            self.keep.addItem(title, value)
        self.keep.setCurrentIndex(self.keep.findData(self.store.backup_keep))
        retention.addWidget(self.keep, 1)
        retention.addWidget(button("应用", "settings", self.policy))
        self.body.addLayout(retention)
        actions = QHBoxLayout()
        actions.addWidget(button("立即备份", "copy", self.backup, "primary"))
        actions.addWidget(button("恢复所选", "import", self.restore))
        actions.addWidget(button("删除所选", "trash", self.remove, "danger"))
        actions.addWidget(button("刷新", "more", self.reload))
        self.body.addLayout(actions)
        self.items = []
        self.reload()

    def reload(self):
        from .ui import fill, run_job
        try:
            self.items = run_job(self, self.store.list_backups, "正在核对备份归属……")
            fill(self.rows, [(datetime.fromtimestamp(r[2]).strftime("%Y-%m-%d %H:%M:%S"),
                f"{r[3] / 1024:.1f} KiB", "自动备份" if r[4] else "手动备份") for r in self.items])
            for i, row in enumerate(self.items):
                self.rows.item(i, 0).setToolTip(row[0])
            self.error.setText(self.store.backup_warning or ("尚无备份，点击“立即备份”创建。" if not self.items else ""))
        except ImportProblem as exc:
            self.items = []
            self.rows.setRowCount(0)
            self.error.setText(str(exc))

    def selected(self):
        i = self.rows.currentRow()
        if 0 <= i < len(self.items):
            return self.items[i]
        self.error.setText("请先选择一份备份")

    def backup(self):
        if self.perform(lambda: self.store.backup(self.store.path.parent / "手动备份")):
            self.reload()

    def remove(self):
        row = self.selected()
        if row and confirmed(self, "删除备份", "将所选备份移入系统回收站？当前保险库保持不变。"):
            self.perform(lambda: self.store.remove_backups([row]))
            if not self.owner._locked_view:
                self.reload()

    def restore(self):
        row = self.selected()
        if row:
            self.owner.restore_vault(row[0])
            if not self.owner._locked_view:
                self.reload()

    def policy(self):
        keep = self.keep.currentData()
        revision = self.store.revision
        if keep and not confirmed(self, "确认备份保留策略", f"立即清理超出最近 {keep} 份的自动备份，后续保存时继续清理。手动备份保留。继续？"):
            return
        if self.perform(lambda: self.store.set_backup_keep(keep, revision)):
            self.reload()


class ExportDialog(ManagedDialog):
    def __init__(self, owner):
        super().__init__(owner, "导出与迁移", "加密迁移保留全部账号、分类、历史和回收站，沿用当前主密码。在另一台电脑通过“我的保险库 → 添加已有”打开。")
        self.resize(600, 360)
        if not isinstance(self.store, VaultStore):
            self.body.itemAt(1).widget().setText("体验模式可将当前账号导出为 JSON / CSV，再导入保险库。完整加密迁移需先打开保险库。")
        self.kind = RoundedComboBox()
        if isinstance(self.store, VaultStore):
            self.kind.addItem("加密迁移 · 完整保险库（推荐）", "lmr")
        self.kind.addItem("明文 JSON · 当前账号，字段完整保留", "json")
        self.kind.addItem("明文 CSV · 当前账号，未提供密码转为空值", "csv")
        self.body.addWidget(self.kind)
        warning = label("明文文件包含可直接读取的密码，请妥善保管。CSV 不宜用电子表格打开；需要保留历史、回收站和空分类时请选择加密迁移。", "muted")
        warning.setWordWrap(True)
        self.body.addWidget(warning)
        self.body.addStretch()
        self.body.addWidget(button("选择位置并导出", "copy", self.export, "primary"))

    def export(self):
        from .transfers import export_plain
        kind = self.kind.currentData()
        revision = self.store.revision
        if kind != "lmr" and not confirmed(self, "确认明文导出", f"导出全部 {len(self.store.entries)} 个当前账号的明文密码？文件不会加密，不包含历史和回收站。"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出到新文件（不覆盖已有文件）", f"LemmeRecall导出.{kind}",
            f"导出文件 (*.{kind})", options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        if not Path(path).suffix:
            path += "." + kind
        callback = (lambda: self.store.export_encrypted(path)) if kind == "lmr" else (
            lambda: export_plain(self.store, path, kind, confirmed=True, expected_revision=revision))
        if self.perform(callback):
            self.owner.status.setText("导出完成：" + path)
            self.accept()


class HealthDialog(ManagedDialog):
    def __init__(self, owner):
        super().__init__(owner, "密码健康检查", "在本机检查当前账号的重复密码、短密码和常见模式，不联网、不显示密码。此规则检查不代表完整安全评估或泄露检测。")
        from .ui import table
        self.resize(760, 500)
        self.summary = label("", "section")
        self.body.addWidget(self.summary)
        self.rows = table(["账号", "用户名", "需要关注"])
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.body.addWidget(self.rows, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("重新检查", "search", self.reload))
        actions.addStretch()
        self.edit_button = button("修改所选账号", "edit", self.edit_selected, "primary")
        actions.addWidget(self.edit_button)
        self.body.addLayout(actions)
        self.rows.itemSelectionChanged.connect(lambda: self.edit_button.setEnabled(self.rows.currentRow() >= 0))
        self.reload()

    def reload(self):
        from .health import password_health
        from .ui import fill
        if self.owner._locked_view or getattr(self.store, "locked", False):
            return
        self.findings = password_health(self.store)
        self.ids = [f.entry_id for f in self.findings]
        self.revision = self.store.revision
        fill(self.rows, [(self.store.entries[f.entry_id].record.name or self.store.entries[f.entry_id].record.url,
                         self.store.entries[f.entry_id].record.username, "；".join(f.reasons)) for f in self.findings])
        for row in range(self.rows.rowCount()):
            for column in range(self.rows.columnCount()):
                self.rows.item(row, column).setToolTip(self.rows.item(row, column).text())
        self.rows.resizeRowsToContents()
        self.rows.clearSelection()
        self.rows.setCurrentCell(-1, -1)
        self.summary.setText(f"检查 {len(self.store.entries)} 个账号，{len(self.findings)} 个需要关注。" if self.findings else
            f"已检查 {len(self.store.entries)} 个账号，未发现当前规则覆盖的问题。")
        self.edit_button.setEnabled(False)

    def edit_selected(self):
        row = self.rows.currentRow()
        if self.owner._locked_view or not 0 <= row < len(self.ids):
            return
        if self.revision != self.store.revision:
            self.reload()
            self.error.setText("资料已变化，请重新选择检查结果")
            return
        self.owner.edit_entry(self.ids[row])
        self.reload()


class RenameCategoryDialog(ManagedDialog):
    def __init__(self, owner, category):
        super().__init__(owner, "重命名分类", "修改当前账号的分类名称，账号内容与历史保留。")
        self.resize(440, 260)
        self.category = category
        self.edit = OrganizationEdit(self.store)
        self.name = QLineEdit(category)
        self.name.setMaxLength(80)
        self.name.setAccessibleName("分类新名称")
        self.body.addWidget(self.name)
        self.body.addWidget(button("保存名称", "edit", self.save, "primary"))
        self.name.selectAll()

    def save(self):
        target = self.name.text()
        if self.perform(lambda: self.edit.commit("rename", name=self.category, target=target)):
            self.accept()
