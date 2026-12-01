"""简洁的原生三栏界面，低频操作集中到设置。"""
from PySide6.QtCore import Qt, QRectF, QSize, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QLineEdit, QComboBox, QListWidget, QListWidgetItem,
    QCheckBox, QSplitter, QDialog, QScrollArea, QAbstractItemView, QStyledItemDelegate, QStyle, QLayout,
)
from .appearance import Button as QPushButton, DesignDialog as QDialog

from .appearance import STYLE, icon, COLORS, RADIUS, card_shadow, NoticeLabel, set_reduced_motion, motion_enabled, DurationChoice, RoundedComboBox


def label(text, role=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setObjectName(role)
    return widget


def button(text, glyph, callback, role=None):
    widget = QPushButton(text)
    widget.setIcon(icon(glyph, COLORS["surface"] if role == "primary" else COLORS["danger"] if role == "danger" else COLORS["secondary"]))
    if role:
        widget.setObjectName(role)
    widget.setAccessibleName(text.strip() or {"eye": "显示密码", "copy": "复制", "more": "更多操作"}.get(glyph, glyph))
    if role == "icon":
        widget.setFixedSize(36, 36)
    widget.clicked.connect(callback)
    return widget


class NavigationDelegate(QStyledItemDelegate):
    """Draw one rounded focus outline instead of the native text-only rectangle."""
    def sizeHint(self, option, index):
        return QSize(156, 40)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(1, 2, -1, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["selection"] if selected else COLORS["hover"] if hovered else "transparent"))
        painter.drawRoundedRect(rect, RADIUS["row"], RADIUS["row"])
        if selected:
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawRoundedRect(QRectF(rect.left()+1, rect.top()+8, 3, rect.height()-16), 1.5, 1.5)
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(COLORS["accent"]), 1.5))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), RADIUS["row"], RADIUS["row"])
        glyph = index.data(Qt.ItemDataRole.DecorationRole)
        if glyph is not None:
            glyph.paint(painter, int(rect.left()+12), int(rect.center().y()-10), 20, 20)
        painter.setFont(option.font)
        painter.setPen(QColor(COLORS["accent"] if selected else COLORS["secondary"]))
        text_rect = rect.adjusted(40, 0, -8, 0)
        text = painter.fontMetrics().elidedText(str(index.data()), Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class AccountDelegate(QStyledItemDelegate):
    """同一列表项内区分名称和用户名，保留原生键盘与无障碍数据。"""
    def __init__(self, parent):
        super().__init__(parent)
        self.view = parent
        self.progress = 1.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(150)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.advance)
        parent.itemSelectionChanged.connect(self.selection_changed)

    def advance(self, value):
        self.progress = value
        self.view.viewport().update()

    def selection_changed(self):
        self.animation.stop()
        if motion_enabled() and self.view.isVisible():
            self.animation.setStartValue(0.0)
            self.animation.setEndValue(1.0)
            self.animation.start()
        else:
            self.advance(1.0)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(6, 4, -6, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(Qt.PenStyle.NoPen)
        background = QColor(COLORS["selection"] if selected else COLORS["hover"] if hovered else COLORS["surface"])
        if selected and motion_enabled():
            background.setAlphaF(self.progress)
        painter.setBrush(background)
        painter.drawRoundedRect(QRectF(rect), RADIUS["row"], RADIUS["row"])
        if selected:
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawRoundedRect(QRectF(rect.left() + 2, rect.top() + 10, 3, rect.height() - 20), 1.5, 1.5)
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(COLORS["accent"]), 1.5))
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), RADIUS["row"], RADIUS["row"])
            painter.setPen(Qt.PenStyle.NoPen)
        title, _, subtitle = str(index.data()).partition("\n")
        avatar = QRectF(rect.left() + 10, rect.top() + (rect.height() - 36) / 2, 36, 36)
        painter.setBrush(QColor(COLORS["pressed"] if selected else COLORS["canvas"]))
        painter.drawRoundedRect(avatar, RADIUS["row"], RADIUS["row"])
        painter.setPen(QColor(COLORS["accent"]))
        font = QFont(option.font)
        font.setPixelSize(16)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(avatar, Qt.AlignmentFlag.AlignCenter, str(index.data(Qt.ItemDataRole.UserRole) or title[:1]).upper())
        text_rect = rect.adjusted(57, 10, -10, -10)
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(COLORS["accent"] if selected else COLORS["text"]))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignTop,
                         painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, text_rect.width()))
        font.setPixelSize(12)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(COLORS["secondary"]))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignBottom,
                         painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight, text_rect.width()))
        painter.restore()


def build_shell(w):
    from .ui import table
    from . import __version__
    w.setWindowTitle(f"LemmeRecall · 个人密码库 · v{__version__}")
    w.resize(1200, 780)
    available = w.screen().availableGeometry()
    w.setMinimumSize(min(980, max(878, available.width() - 32)), min(650, max(501, available.height() - 80)))
    w.setStyleSheet(STYLE)
    root = QWidget()
    w.setCentralWidget(root)
    shell = QHBoxLayout(root)
    shell.setContentsMargins(0, 0, 0, 0)
    shell.setSpacing(0)
    sidebar = QFrame()
    sidebar.setObjectName("sidebar")
    sidebar.setFixedWidth(196)
    side = QVBoxLayout(sidebar)
    side.setContentsMargins(16, 24, 16, 24)
    side.setSpacing(12)
    side.addWidget(label("LemmeRecall", "brand"))
    side.addWidget(label("记住生活，密码交给这里", "caption"))
    side.addSpacing(16)
    w.vault_manager_button = button(" 我的保险库", "folder", w.show_vault_manager, "quiet")
    side.addWidget(w.vault_manager_button)
    side.addSpacing(6)
    category_header = QHBoxLayout()
    category_header.addWidget(label("分类", "section"), 1)
    w.new_category_button = button("", "plus", w.new_category, "icon")
    w.new_category_button.setAccessibleName("新建分类")
    w.new_category_button.setToolTip("新建分类")
    category_header.addWidget(w.new_category_button)
    side.addLayout(category_header)
    from .usability_ui import CategoryNavigation, AccountTable
    w.navigation = CategoryNavigation(w)
    w.navigation.setObjectName("navigation")
    w.navigation.setItemDelegate(NavigationDelegate(w.navigation))
    w.navigation.setMouseTracking(True)
    w.navigation.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    w.navigation.customContextMenuRequested.connect(w.category_menu)
    w.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    side.addWidget(w.navigation, 1)
    w.categories_button = button(" 管理分类", "tag", w.manage_categories, "quiet")
    side.addWidget(w.categories_button)
    w.trash_button = button(" 回收站", "trash", w.show_trash, "quiet")
    side.addWidget(w.trash_button)
    side.addWidget(button(" 设置", "settings", lambda: w.settings.exec(), "quiet"))
    w.vault_buttons = {}
    w.settings = QDialog(w)
    w.settings.setWindowTitle(f"设置 · LemmeRecall v{__version__}")
    w.settings.resize(500, 570)
    settings = QVBoxLayout(w.settings)
    settings.setContentsMargins(24, 24, 24, 24)
    settings.setSpacing(16)
    settings.addWidget(label("设置", "pageTitle"))

    def settings_card(title):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(label(title, "section"))
        settings.addWidget(card)
        return layout

    backup = settings_card("备份与恢复")
    backup_actions = QHBoxLayout()
    for key, text, glyph, callback in [
        ("backup", "备份管理", "copy", w.manage_backups),
        ("restore", "从备份恢复", "import", w.restore_vault),
    ]:
        b = button(text, glyph, callback)
        w.vault_buttons[key] = b
        backup_actions.addWidget(b)
    backup.addLayout(backup_actions)
    w.export_button = button("导出与迁移", "copy", w.export_data)
    backup.addWidget(w.export_button)
    security = settings_card("安全")
    w.health_button = button("密码健康检查", "search", w.show_health)
    security.addWidget(w.health_button)
    change = button("修改主密码", "lock", w.change_password)
    w.vault_buttons["password"] = change
    security.addWidget(change)
    security.addWidget(label("无操作自动锁定", "caption"))
    w.idle_choice = DurationChoice()
    security.addWidget(w.idle_choice)
    w.idle_hint = label("连续 5 分钟无操作后锁定。偏好会自动保存。", "caption")
    w.idle_hint.setWordWrap(True)
    w.idle_choice.currentIndexChanged.connect(lambda _: w.idle_hint.setText(
        f"连续 {w.idle_choice.currentData() // 60} 分钟无操作后锁定。偏好会自动保存。"))
    security.addWidget(w.idle_hint)
    interface = settings_card("界面")
    w.reduce_motion = QCheckBox("减少动态效果")
    w.reduce_motion.setChecked(not motion_enabled())
    w.reduce_motion.toggled.connect(set_reduced_motion)
    interface.addWidget(w.reduce_motion)
    interface.addWidget(label("关闭颜色过渡，保留即时操作反馈。", "caption"))
    shortcut_hint = label("快捷键：Ctrl+F 搜索 · Ctrl+N 新增 · Ctrl+E 编辑\nCtrl+Shift+U 复制用户名 · Ctrl+Shift+P 复制密码\nCtrl+Shift+O 打开网站 · Ctrl+L 锁定", "caption")
    shortcut_hint.setWordWrap(True)
    interface.addWidget(shortcut_hint)
    w.preference_notice = label("", "error")
    w.preference_notice.setWordWrap(True)
    settings.addWidget(w.preference_notice)
    settings.addWidget(label(f"LemmeRecall v{__version__}", "caption"))
    lock = button("立即锁定", "lock", w.lock_vault)
    w.vault_buttons["lock"] = lock
    side.addWidget(lock)
    w.vault_label = label("体验模式 · 退出不保存", "caption")
    w.vault_label.setWordWrap(True)
    side.addWidget(w.vault_label)
    shell.addWidget(sidebar)
    main = QVBoxLayout()
    main.setContentsMargins(24, 24, 24, 16)
    main.setSpacing(16)
    header = QHBoxLayout()
    title = QVBoxLayout()
    w.page_title = label("全部账号", "pageTitle")
    title.addWidget(w.page_title)
    w.vault_heading = label("体验模式 · 未打开保险库", "section")
    w.vault_heading.setWordWrap(True)
    title.addWidget(w.vault_heading)
    header.addLayout(title)
    header.addStretch()
    w.file = button(" 导入", "import", w.choose_file)
    w.manual = button(" 新增账号", "plus", w.add_manual, "primary")
    header.addWidget(w.file)
    header.addWidget(w.manual)
    main.addLayout(header)
    w.session_banner = QFrame()
    w.session_banner.setObjectName("hint")
    banner = QHBoxLayout(w.session_banner)
    w.session_message = label("体验模式：内容仅保留到退出。创建或打开保险库即可保存。", "muted")
    w.session_message.setWordWrap(True)
    banner.addWidget(w.session_message, 1)
    w.open_vault_button = button("打开 / 解锁", "folder", w.open_vault)
    banner.addWidget(w.open_vault_button)
    main.addWidget(w.session_banner)
    splitter = QSplitter()
    w.content_splitter = splitter
    splitter.setHandleWidth(14)
    splitter.setChildrenCollapsible(False)
    list_panel = QFrame()
    list_panel.setObjectName("listPanel")
    left = QVBoxLayout(list_panel)
    left.setContentsMargins(14, 16, 14, 12)
    w.search = QLineEdit()
    w.search.setPlaceholderText("搜索账号、网址、用户名")
    w.search.setClearButtonEnabled(True)
    w.search.setAccessibleName("搜索账号、网址、用户名")
    search_label = label("搜索账号", "caption")
    search_label.setBuddy(w.search)
    left.addWidget(search_label)
    left.addWidget(w.search)
    w.result_count = label("0 个账号", "caption")
    left.addWidget(w.result_count)
    category_actions = QHBoxLayout()
    w.assign_categories_button = QPushButton("添加到分类")
    w.assign_categories_button.clicked.connect(w.assign_categories)
    w.assign_categories_button.setToolTip("设置所选账号的分类；按 Ctrl / Shift 可多选账号")
    category_actions.addWidget(w.assign_categories_button, 1)
    w.batch_button = button("更多", "more", w.manage_batch)
    w.batch_button.setToolTip("批量移入回收站或替换全部分类")
    category_actions.addWidget(w.batch_button)
    left.addLayout(category_actions)
    # 只显示两行摘要；沿用表格的稳定行选择和键盘导航。
    filters = QHBoxLayout()
    from .management_ui import CategoryCheckBox
    w.favorites_only = CategoryCheckBox("仅收藏")
    filters.addWidget(w.favorites_only)
    w.sort_order = RoundedComboBox()
    for text, mode in (("名称 A → Z", "name_asc"), ("名称 Z → A", "name_desc"), ("最近修改", "modified")):
        w.sort_order.addItem(text, mode)
    w.sort_order.setAccessibleName("账号排序，置顶账号始终优先")
    filters.addWidget(w.sort_order, 1)
    left.addLayout(filters)
    w.accounts = AccountTable(w)
    w.accounts.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    w.accounts.horizontalHeader().hide()
    w.accounts.setShowGrid(False)
    w.accounts.setObjectName("accounts")
    w.accounts.setAccessibleName("账号列表")
    w.accounts.verticalHeader().setDefaultSectionSize(72)
    w.accounts.setItemDelegate(AccountDelegate(w.accounts))
    w.accounts.setMouseTracking(True)
    left.addWidget(w.accounts, 1)
    w.empty_state = label("还没有账号，点击上方新增或导入。", "muted")
    w.empty_state.setWordWrap(True)
    left.addWidget(w.empty_state)
    w.clear_search = button("清除搜索和分类", "search", lambda: clear_filters(w))
    w.clear_search.hide()
    left.addWidget(w.clear_search)
    list_panel.setMinimumWidth(270)
    card_shadow(list_panel)
    splitter.addWidget(list_panel)
    panel = QFrame()
    panel.setObjectName("detailPanel")
    outer = QVBoxLayout(panel)
    outer.setContentsMargins(0, 0, 0, 0)
    detail_scroll = QScrollArea()
    detail_scroll.setWidgetResizable(True)
    detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    content.setStyleSheet("background:transparent;")
    detail_scroll.setWidget(content)
    outer.addWidget(detail_scroll)
    detail = QVBoxLayout(content)
    detail.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    detail.setContentsMargins(24, 24, 24, 24)
    detail.setSpacing(16)
    top = QHBoxLayout()
    w.detail_title = label("欢迎使用", "detailTitle")
    w.detail_title.setWordWrap(True)
    top.addWidget(w.detail_title, 1)
    w.edit_button = button("编辑", "edit", w.edit_selected)
    w.history_button = button("历史", "more", w.show_history)
    top.addWidget(w.history_button)
    top.addWidget(w.edit_button)
    detail.addLayout(top)
    w.detail_tags = label("从左侧选择账号查看详情", "muted")
    w.detail_tags.setWordWrap(True)
    detail.addWidget(w.detail_tags)
    quick_actions = QHBoxLayout()
    w.favorite_button = QPushButton("收藏")
    w.favorite_button.clicked.connect(lambda: w.toggle_entry_flag("favorite"))
    w.pin_button = QPushButton("置顶")
    w.pin_button.clicked.connect(lambda: w.toggle_entry_flag("pinned"))
    w.website_button = QPushButton("打开网站")
    w.website_button.clicked.connect(w.open_website)
    for action in (w.favorite_button, w.pin_button, w.website_button):
        quick_actions.addWidget(action)
    detail.addLayout(quick_actions)
    w.modified_label = label("", "caption")
    detail.addWidget(w.modified_label)
    w.detail_fields = {}
    for key, text in (("username", "用户名"), ("password", "密码"), ("url", "网站")):
        card = QFrame()
        card.setObjectName("fieldCard")
        card.setMinimumHeight(64)
        row = QHBoxLayout(card)
        col = QVBoxLayout()
        col.addWidget(label(text, "caption"))
        value = QLineEdit()
        value.setReadOnly(True)
        value.setFrame(False)
        value.setObjectName("detailValue")
        value.setAccessibleName(text)
        if key == "password":
            value.setEchoMode(QLineEdit.EchoMode.Password)
        w.detail_fields[key] = value
        col.addWidget(value)
        row.addLayout(col, 1)
        if key == "password":
            w.reveal = button("", "eye", lambda: toggle_password(w), "icon")
            w.reveal.setToolTip("显示密码")
            row.addWidget(w.reveal)
        if key in ("username", "password"):
            b = button("", "copy", lambda checked=False, f=key: w.copy_selected(f), "icon")
            b.setToolTip("复制" + text)
            b.setAccessibleName("复制" + text)
            setattr(w, "copy_user" if key == "username" else "copy_password", b)
            row.addWidget(b)
        detail.addWidget(card)
    detail.addWidget(label("备注", "section"))
    w.detail_notes = label("新增账号，或从 CSV / JSON 导入已有资料。", "muted")
    w.detail_notes.setWordWrap(True)
    w.detail_notes.setAlignment(Qt.AlignmentFlag.AlignTop)
    w.detail_notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    w.detail_notes.setMinimumHeight(65)
    detail.addWidget(w.detail_notes, 1)
    w.delete_button = button("移入回收站", "trash", w.delete_selected, "danger")
    detail.addWidget(w.delete_button, 0, Qt.AlignmentFlag.AlignRight)
    panel.setMinimumWidth(350)
    card_shadow(panel)
    splitter.addWidget(panel)
    splitter.setSizes([340, 580])
    main.addWidget(splitter, 1)
    w.status = NoticeLabel()
    w.status.setWordWrap(True)
    main.addWidget(w.status)
    w.backup_notice = label("", "error")
    w.backup_notice.setWordWrap(True)
    w.backup_notice.hide()
    main.addWidget(w.backup_notice)
    shell.addLayout(main, 1)
    refresh_navigation(w)
    w.navigation.currentRowChanged.connect(w.refresh_accounts)
    w.search.textChanged.connect(w.refresh_accounts)
    w.favorites_only.toggled.connect(w.refresh_accounts)
    w.sort_order.currentIndexChanged.connect(w.refresh_accounts)
    w.accounts.itemSelectionChanged.connect(lambda: show_details(w))
    w.accounts.itemSelectionChanged.connect(w.set_actions)


def refresh_navigation(w):
    current = w.navigation.currentItem()
    category = current.data(Qt.ItemDataRole.UserRole) if current else None
    tags = list(w.store.categories) if not w._locked_view else []
    choices = [("全部账号", None), ("默认分组", "")] + [(tag, tag) for tag in tags]
    w.navigation.blockSignals(True)
    w.navigation.clear()
    for title, value in choices:
        item = QListWidgetItem(icon("grid" if value is None else "folder"), title)
        item.setData(Qt.ItemDataRole.UserRole, value)
        w.navigation.addItem(item)
    index = next((i for i, (_, value) in enumerate(choices) if value == category), 0)
    w.navigation.setCurrentRow(index)
    w.page_title.setText(choices[index][0])
    w.navigation.blockSignals(False)


def refresh_vault_identity(w):
    if getattr(w.store, "persistent", False):
        state = "已锁定" if w._locked_view or w.store.locked else "已解锁"
        w.vault_heading.setText(f"当前保险库：{w.current_vault_name} · {state}")
        w.vault_heading.setToolTip(str(w.store.path))
    else:
        w.vault_heading.setText("体验模式 · 未打开保险库")
        w.vault_heading.setToolTip("体验内容仅保留到退出；打开保险库后可持久保存。")


def show_details(w):
    index = w.accounts.currentRow()
    entry = w.store.entries.get(w.visible_ids[index]) if not w._locked_view and 0 <= index < len(w.visible_ids) else None
    w.detail_fields["password"].setEchoMode(QLineEdit.EchoMode.Password)
    w.reveal.setAccessibleName("显示密码")
    w.reveal.setToolTip("显示密码")
    w.reveal.setEnabled(bool(entry and entry.record.password))
    w.detail_title.setText((entry.record.name or "未命名账号") if entry else ("已锁定" if w._locked_view else "选择一个账号"))
    w.favorite_button.setText("取消收藏" if entry and entry.favorite else "收藏")
    w.pin_button.setText("取消置顶" if entry and entry.pinned else "置顶")
    from datetime import datetime
    w.modified_label.setText(("最近修改：" + datetime.fromisoformat(entry.modified_at).astimezone().strftime("%Y-%m-%d %H:%M") if entry.modified_at else "最近修改：未知（旧记录）") if entry else "")
    w.detail_tags.setText(("  /  ".join(entry.record.tags) or "默认分组") if entry else ("打开保险库后继续使用" if w._locked_view else "在左侧查找，或添加你的第一个账号"))
    empty = not w.visible_ids and not w._locked_view
    w.empty_state.setVisible(empty)
    filtered = bool(w.favorites_only.isChecked() or w.search.text() or (w.navigation.currentItem() and w.navigation.currentItem().data(Qt.ItemDataRole.UserRole) is not None))
    w.empty_state.setText("没有匹配结果，可清除搜索和分类重试。" if filtered else "还没有账号，点击上方新增或导入。")
    w.clear_search.setVisible(empty and filtered)
    for key, field in w.detail_fields.items():
        field.setText((getattr(entry.record, key) or "") if entry else "")
    w.detail_notes.setText((entry.record.notes or "暂无备注") if entry else "")
    persistent = getattr(w.store, "persistent", False)
    w.session_banner.setVisible(not persistent or w._locked_view)
    w.session_message.setText("保险库已锁定，打开后继续使用。" if w._locked_view else "体验模式：内容仅保留到退出。创建或打开保险库即可保存。")
    if persistent and not w._locked_view:
        w.vault_label.setText(f"{w.current_vault_name} · 已解锁")


def toggle_password(w):
    field = w.detail_fields["password"]
    field.setEchoMode(QLineEdit.EchoMode.Normal if field.echoMode() == QLineEdit.EchoMode.Password else QLineEdit.EchoMode.Password)

    action = "隐藏密码" if field.echoMode() == QLineEdit.EchoMode.Normal else "显示密码"
    w.reveal.setToolTip(action)
    w.reveal.setAccessibleName(action)


def clear_filters(w):
    w.favorites_only.setChecked(False)
    w.search.clear()
    w.navigation.setCurrentRow(0)
