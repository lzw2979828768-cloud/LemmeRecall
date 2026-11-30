import sys

from PySide6.QtGui import QFont
from PySide6.QtCore import QTimer
from .catalog import VaultCatalog
from PySide6.QtWidgets import QApplication

from .ui import MainWindow
from . import __version__
from .preferences import Preferences
from .vault import data_root
from .system_lock import SystemLockMonitor


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LemmeRecall")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = MainWindow(catalog=VaultCatalog(), preferences=Preferences(data_root() / "设置" / "preferences.json"))
    window.show()
    monitor = SystemLockMonitor(window)
    if not monitor.start():
        window.status.setText("系统锁屏通知注册失败；闲置自动锁定仍有效，请退出后重试。")
    app.aboutToQuit.connect(monitor.stop)
    QTimer.singleShot(0, window.show_vault_manager)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
