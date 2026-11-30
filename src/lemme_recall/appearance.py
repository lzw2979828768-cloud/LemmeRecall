"""原生桌面视觉系统：本地图标、浅色层次和统一组件样式。"""
from PySide6.QtCore import QByteArray, Qt, QEvent, QRectF, QVariantAnimation, QEasingCurve, QTimer, Signal, QSize
from PySide6.QtGui import QIcon, QPixmap, QColor, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtGui import QPainter

PATHS = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9H3Z"/>',
    "tag": '<path d="M3 3h8l10 10-8 8L3 11Z"/><circle cx="7.5" cy="7.5" r="1"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "copy": '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V3H3v13h5"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    "edit": '<path d="m15 4 5 5M4 20l5-1L21 7l-5-5L4 14Z"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
    "lock": '<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
    "import": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="m10 2 4 0 1 3 3 1 3 3-2 3 1 3-3 3-3-1-2 3-4-1-1-3-3-1-1-4 3-2V6l3-1Z"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    "arrow": '<path d="m9 5 7 7-7 7"/>',
}


def icon(name, color=None, size=20):
    color = color or COLORS["secondary"]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


# Shared semantic tokens also used by custom delegates and animated controls.
COLORS = {
    "canvas": "#F4F6FA", "surface": "#FFFFFF", "text": "#26334D",
    "secondary": "#59677D", "accent": "#3567CE", "accent_hover": "#2C58B4",
    "selection": "#E8F0FF", "hover": "#F1F5FC", "border": "#DCE3EE",
    "input_border": "#8491A5", "danger": "#B83737", "success": "#237A49",
    "warning": "#875B0A", "disabled": "#66748A", "pressed": "#D9E5FB",
}
RADIUS = {"control": 8, "row": 10, "card": 14}

STYLE = """
QMainWindow, QDialog, QWidget#dialogContent { background: @canvas; }
QWidget { font-family: 'Microsoft YaHei UI'; font-size: 13px; color: @text; }
QLabel { background: transparent; }
QLabel#brand { font-size: 19px; font-weight: 700; color: @accent; }
QLabel#caption, QLabel#muted { color: @secondary; font-size: 12px; }
QLabel#pageTitle { font-size: 22px; font-weight: 600; }
QLabel#detailTitle { font-size: 24px; font-weight: 600; }
QLabel#section { color: @secondary; font-weight: 600; font-size: 14px; }
QLabel#notice { color: @accent; padding: 6px 8px; }
QLabel#error { color: @danger; padding: 4px 0; }
QFrame#sidebar { background: #EDF2FA; border-right: 1px solid @border; }
QFrame#listPanel, QFrame#detailPanel, QFrame#card { background: @surface; border: 1px solid @border; border-radius: @card_radius; }
QFrame#fieldCard { background: transparent; border: none; border-bottom: 1px solid @border; }
QFrame#hint { background: @selection; border-left: 3px solid @accent; border-radius: @control_radius; }
QFrame#rule { background: @border; max-height: 1px; }
QPushButton { border: 1px solid @input_border; border-radius: @control_radius; background: @surface; padding: 7px 12px; min-height: 20px; }
QPushButton:hover { background: @hover; border-color: @accent; }
QPushButton:pressed { background: @pressed; }
QPushButton:focus { border: 1px solid @accent; }
QPushButton:disabled { color: @disabled; background: @canvas; border-color: @border; }
QPushButton#primary { background: @accent; color: white; border-color: @accent; font-weight: 600; }
QPushButton#primary:hover { background: @accent_hover; }
QPushButton#primary:disabled { background: @border; color: @disabled; }
QPushButton#quiet, QPushButton#icon { background: transparent; border-color: transparent; }
QPushButton#danger { color: @danger; border-color: @danger; }
QLineEdit, QPlainTextEdit, QComboBox { background: @surface; border: 1px solid @input_border; border-radius: @control_radius; padding: 7px 10px; selection-background-color: @selection; selection-color: @text; }
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover { border-color: @accent; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: @accent; background: @surface; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled { color: @disabled; background: @canvas; border-color: @border; }
QLineEdit[invalid="true"], QPlainTextEdit[invalid="true"] { border-color: @danger; }
QLineEdit#detailValue { background: transparent; border: 1px solid transparent; padding: 2px 0; }
QLineEdit#detailValue:focus { border-color: @accent; }
QComboBox::drop-down { border: none; width: 20px; }
QListWidget { background: transparent; border: none; }
QListWidget#navigation { selection-background-color: transparent; outline: none; }
QListWidget#navigation::item, QListWidget#navigation::item:selected, QListWidget#navigation::item:hover { background: transparent; border: none; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @input_border; border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSplitter::handle { background: transparent; width: 12px; }
QTableWidget { background: @surface; border: 1px solid @border; border-radius: @row_radius; gridline-color: @border; selection-background-color: @selection; selection-color: @text; }
QTableWidget#accounts { border: none; selection-background-color: transparent; }
QTableWidget#accounts::item, QTableWidget#accounts::item:selected, QTableWidget#accounts::item:hover { background: transparent; border: none; }
QTableWidget::item { padding: 4px; }
QHeaderView::section { background: @canvas; color: @secondary; border: none; padding: 8px; font-weight: 400; }
QMenu { background: @surface; border: 1px solid @border; padding: 6px; }
QMenu::item { padding: 8px 24px; }
QMenu::item:selected { background: @selection; color: @accent; }
QMenu::item:disabled { color: @disabled; }
QToolTip { background: @text; color: white; border: none; padding: 6px; }
QRadioButton#duration { background: @surface; color: @secondary; border: 1px solid @border; border-radius: @control_radius; padding: 9px 6px; }
QRadioButton#duration::indicator { width: 0; height: 0; }
QRadioButton#duration:hover { background: @hover; border-color: @accent; }
QRadioButton#duration:checked { background: @selection; color: @accent; border-color: @accent; font-weight: 600; }
QRadioButton#duration:focus { border: 2px solid @accent; padding: 8px 5px; }
QCheckBox { spacing: 8px; padding: 4px 0; }
QCheckBox:focus { color: @accent; }
"""
for _name, _value in RADIUS.items():
    STYLE = STYLE.replace("@" + _name + "_radius", str(_value) + "px")
for _name, _value in COLORS.items():
    STYLE = STYLE.replace("@" + _name + ";", _value + ";")

from PySide6.QtWidgets import (
    QApplication, QPushButton, QDialog, QFormLayout, QLabel,
    QGraphicsDropShadowEffect, QScrollArea, QWidget, QVBoxLayout, QLayout,
    QRadioButton, QButtonGroup, QHBoxLayout, QMenu, QComboBox,
)


def motion_enabled():
    return not bool(QApplication.instance().property("reduceMotion"))


def set_reduced_motion(reduced):
    QApplication.instance().setProperty("reduceMotion", reduced)
    for widget in QApplication.allWidgets():
        if isinstance(widget, Button):
            widget.sync_state(animate=False)


class Button(QPushButton):
    """Native button semantics; animate only its paint, never its hit area/data."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(36)
        self._background = QColor(COLORS["surface"])
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_background)
        self.pressed.connect(self.sync_state)
        self.released.connect(self.sync_state)

    def sizeHint(self):
        self.ensurePolished()
        if not self.text():
            return QSize(36, 36)
        text_size = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, self.text())
        # Match paintEvent exactly: a 20 px icon, 6 px gap, 12 px padding on each side.
        width = text_size.width() + (26 if not self.icon().isNull() else 0) + 28
        return QSize(width, max(36, text_size.height() + 16))

    def minimumSizeHint(self):
        return self.sizeHint()

    def _set_background(self, value):
        self._background = value
        self.update()

    def target_color(self):
        if not self.isEnabled():
            return QColor(COLORS["canvas"])
        if self.isDown():
            return QColor(COLORS["accent_hover"] if self.objectName() == "primary" else COLORS["pressed"])
        if self.objectName() == "primary":
            return QColor(COLORS["accent_hover"] if self.underMouse() else COLORS["accent"])
        if self.underMouse():
            return QColor(COLORS["hover"])
        return QColor("transparent" if self.objectName() in ("quiet", "icon") else COLORS["surface"])

    def sync_state(self, *args, animate=True):
        self._animation.stop()
        target = self.target_color()
        if animate and motion_enabled() and self.isVisible() and self.isEnabled():
            self._animation.setDuration(80 if self.isDown() else 140)
            self._animation.setStartValue(self._background)
            self._animation.setEndValue(target)
            self._animation.start()
        else:
            self._set_background(target)

    def event(self, event):
        result = super().event(event)
        if hasattr(self, "_animation"):
            if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
                self.sync_state()
            elif event.type() in (QEvent.Type.Show, QEvent.Type.EnabledChange, QEvent.Type.Hide):
                self.sync_state(animate=False)
        return result

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self.font())
        role = self.objectName()
        color = COLORS["disabled"] if not self.isEnabled() else (
            COLORS["surface"] if role == "primary" else COLORS["danger"] if role == "danger" else COLORS["text"])
        border = COLORS["border"] if not self.isEnabled() else (
            COLORS["danger"] if role == "danger" else COLORS["accent"] if self.underMouse() or role == "primary" else COLORS["input_border"])
        if role in ("quiet", "icon") and not self.hasFocus():
            border = "transparent"
        painter.setPen(QPen(QColor(border), 1))
        painter.setBrush(self._background)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), RADIUS["control"], RADIUS["control"])
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(COLORS["surface"] if role == "primary" and self.isEnabled() else COLORS["accent"]), 1.5))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), RADIUS["control"] - 2, RADIUS["control"] - 2)
        painter.setPen(QColor(color))
        rect = self.rect().adjusted(12, 0, -12, 0)
        text = self.text()
        width = painter.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, text).width()
        has_icon = not self.icon().isNull()
        total = width + (26 if has_icon and text else 20 if has_icon else 0)
        x = rect.left() if role == "quiet" and text else (self.width() - total) // 2
        if has_icon:
            self.icon().paint(painter, x, (self.height()-20)//2, 20, 20,
                              mode=QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)
            x += 26 if text else 20
        rect.setLeft(x)
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextShowMnemonic, text)
        painter.end()


class DesignDialog(QDialog):
    """The same spacing, input and focus treatment for all business dialogs."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)

    def showEvent(self, event):
        if self.layout() and not getattr(self, "_scroll_wrapped", False):
            self.layout().setContentsMargins(24, 24, 24, 24)
            self.layout().setSpacing(12)
        for form in self.findChildren(QFormLayout):
            form.setVerticalSpacing(12)
            form.setHorizontalSpacing(16)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        available = self.screen().availableGeometry()
        limit_w, limit_h = max(320, available.width() - 40), max(240, available.height() - 80)
        if not getattr(self, "_scroll_wrapped", False) and (self.minimumSizeHint().height() > limit_h or self.height() > limit_h or self.width() > limit_w):
            content = QWidget()
            content.setObjectName("dialogContent")
            content.setLayout(self.layout())
            content.layout().setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(scroll)
            self._scroll_wrapped = True
        self.resize(min(self.width(), limit_w), min(self.height(), limit_h))
        super().showEvent(event)


class NoticeLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("notice")
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.clear)

    def setText(self, text):
        self.timer.stop()
        super().setText(text)

    def flash(self, text):
        self.setText(text)
        self.timer.start(2800)


def card_shadow(widget):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(12)
    effect.setOffset(0, 2)
    effect.setColor(QColor(38, 51, 77, 18))
    widget.setGraphicsEffect(effect)


def error_label(layout):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName("error")
    label.setWordWrap(True)
    layout.addWidget(label)
    return label


def mark_invalid(editor, invalid):
    editor.setProperty("invalid", invalid)
    editor.style().unpolish(editor)
    editor.style().polish(editor)


class DurationChoice(QWidget):
    """Exclusive, keyboard-accessible duration choices without a popup menu."""
    currentIndexChanged = Signal(int)
    minutes = (1, 5, 10, 15)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName("无操作自动锁定时间")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.group = QButtonGroup(self)
        for index, minutes in enumerate(self.minutes):
            choice = QRadioButton(f"{minutes} 分钟")
            choice.setObjectName("duration")
            choice.setAccessibleName(f"无操作 {minutes} 分钟后自动锁定")
            self.group.addButton(choice, index)
            layout.addWidget(choice, 1)
        self.group.button(1).setChecked(True)
        self.group.idToggled.connect(self._changed)

    def _changed(self, index, checked):
        if checked:
            self.currentIndexChanged.emit(index)

    def count(self):
        return len(self.minutes)

    def currentData(self):
        return self.minutes[self.group.checkedId()] * 60

    def setCurrentIndex(self, index):
        button = self.group.button(index)
        if button is not None:
            button.setChecked(True)


class RoundedMenu(QMenu):
    """Translucent popup corners with native QAction and keyboard semantics."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("roundedMenu")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("""
            QMenu#roundedMenu { background: transparent; border: none; padding: 8px; }
            QMenu#roundedMenu::item { padding: 10px 24px; border-radius: 8px; margin: 2px 0; }
            QMenu#roundedMenu::item:selected { background: #E8F0FF; color: #3567CE; }
            QMenu#roundedMenu::item:disabled { color: #66748A; }
        """)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.setBrush(QColor(COLORS["surface"]))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), RADIUS["card"], RADIUS["card"])
        painter.end()
        super().paintEvent(event)


class RoundedComboBox(QComboBox):
    """Keep combobox selection semantics while replacing its native square popup."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.popup_menu = RoundedMenu(self)
        self.popup_menu.aboutToHide.connect(super().hidePopup)

    def showPopup(self):
        if not self.count():
            return
        menu = self.popup_menu
        menu.clear()
        for index in range(self.count()):
            action = menu.addAction(self.itemText(index))
            action.setCheckable(True)
            action.setChecked(index == self.currentIndex())
            action.triggered.connect(lambda checked=False, row=index: self.setCurrentIndex(row))
        menu.setMinimumWidth(self.width())
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))
        menu.setActiveAction(menu.actions()[self.currentIndex()])

    def hidePopup(self):
        self.popup_menu.hide()
        super().hidePopup()
