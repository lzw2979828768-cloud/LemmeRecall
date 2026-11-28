"""原生桌面视觉系统：本地图标、浅色层次和统一组件样式。"""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPixmap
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


def icon(name, color="#71809a", size=20):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


STYLE = """
QMainWindow, QDialog { background: #f4f6fa; color: #26334d; }
QWidget { font-family: 'Microsoft YaHei UI'; font-size: 13px; color: #26334d; }
QLabel { background: transparent; }
QLabel#brand { font-size: 19px; font-weight: 700; color: #244c9f; }
QLabel#brandMark { background: #4275df; color: white; border-radius: 12px; font-size: 18px; font-weight: 700; }
QLabel#caption { color: #8793a7; font-size: 11px; }
QLabel#muted { color: #7b879a; }
QLabel#pageTitle { font-size: 22px; font-weight: 700; }
QLabel#detailTitle { font-size: 24px; font-weight: 700; }
QLabel#section { color: #62738e; font-weight: 600; font-size: 12px; }
QLabel#notice { color: #6480a9; padding: 5px 0; }
QLabel#error { color: #bd4545; }
QFrame#sidebar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #edf3ff,stop:1 #f2f4f9); border-right: 1px solid #e5eaf3; }
QFrame#listPanel, QFrame#detailPanel, QFrame#card { background: white; border: 1px solid #e5eaf2; border-radius: 14px; }
QFrame#fieldCard { background: #f8faff; border: 1px solid #edf0f6; border-radius: 10px; }
QFrame#rule { background: #eef1f6; max-height: 1px; }
QPushButton { border: 1px solid #e0e6f0; border-radius: 8px; background: white; padding: 8px 13px; min-height: 19px; }
QPushButton:hover { background: #edf3ff; border-color: #b8cdf3; color: #315fb3; }
QPushButton:pressed { background: #dde9fd; }
QPushButton:disabled { color: #aab3c2; border-color: #edf0f4; background: #f8f9fc; }
QPushButton#primary { background: #4678e0; color: white; border-color: #4678e0; font-weight: 600; }
QPushButton#primary:hover { background: #3567ce; border-color: #3567ce; }
QPushButton#primary:disabled { background: #c2d1ef; border-color: #c2d1ef; }
QPushButton#quiet { background: transparent; border-color: transparent; text-align: left; color: #61728e; }
QPushButton#quiet:hover { background: #e4ecfa; color: #3868c8; }
QPushButton#icon { border: none; background: transparent; padding: 7px; }
QPushButton#icon:hover { background: #eaf0fc; }
QPushButton#chip { background: #ecf2ff; color: #4974bc; border: none; border-radius: 6px; padding: 4px 8px; min-height: 15px; font-size: 12px; }
QLineEdit, QPlainTextEdit, QComboBox { background: #fafbfe; border: 1px solid #e2e8f2; border-radius: 8px; padding: 8px 11px; selection-background-color: #dce8ff; selection-color: #214c9e; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border: 1px solid #7ca3ef; background: white; }
QComboBox::drop-down { border: none; width: 20px; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget#navigation::item { min-height: 37px; border-radius: 8px; padding: 0 10px; margin: 2px 0; color: #64738b; }
QListWidget#navigation::item:selected { background: #dfeaff; color: #3869ca; font-weight: 600; }
QListWidget#navigation::item:hover:!selected { background: #e9eff9; }
QListWidget#accounts::item { border-radius: 10px; margin: 3px 7px; border: 1px solid transparent; }
QListWidget#accounts::item:selected { background: #edf3ff; border: 1px solid #d3e2ff; }
QListWidget#accounts::item:hover:!selected { background: #f7f9fd; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 7px; margin: 3px; }
QScrollBar::handle:vertical { background: #ced7e6; border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSplitter::handle { background: transparent; width: 12px; }
QTableWidget { background: white; border: 1px solid #e5eaf2; border-radius: 8px; gridline-color: #edf0f6; selection-background-color: #edf3ff; selection-color: #315caa; }
QHeaderView::section { background: #f5f8fd; color: #77869d; border: none; padding: 8px; font-weight: 400; }
QMenu { background: white; border: 1px solid #e2e7f0; padding: 6px; border-radius: 8px; }
QMenu::item { padding: 8px 24px; border-radius: 5px; }
QMenu::item:selected { background: #edf3ff; color: #3868c8; }
QToolTip { background: #263c60; color: white; border: none; padding: 6px; }
"""
