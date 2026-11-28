import sys

from PySide6.QtGui import QFont
from PySide6.QtCore import QTimer
from .catalog import VaultCatalog
from PySide6.QtWidgets import QApplication

from .ui import MainWindow
from . import __version__


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LemmeRecall")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = MainWindow(catalog=VaultCatalog())
    window.show()
    QTimer.singleShot(0, window.show_vault_manager)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
