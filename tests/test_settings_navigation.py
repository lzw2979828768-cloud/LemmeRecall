"""Vault entry points and duration controls use fictional, isolated data."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QPushButton, QDialog

from lemme_recall.catalog import VaultCatalog
from lemme_recall.ui import MainWindow
from lemme_recall.vault_manager_ui import VaultManagerDialog


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = MainWindow(VaultCatalog(tmp_path))
    yield window
    window.close()


def test_open_entry_uses_catalog_without_file_or_password_prompt(window, monkeypatch):
    calls = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: pytest.fail("No file picker for Open"))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: pytest.fail("Select a vault before prompting"))
    def show(dialog):
        assert dialog.catalog is window.catalog
        calls.append(True)
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(VaultManagerDialog, "exec", show)
    window.open_vault_button.click()
    window.vault_manager_button.click()
    assert len(calls) == 2
    assert not any("创建" in b.text() or "解锁" in b.text() for b in window.settings.findChildren(QPushButton))


def test_add_existing_is_the_explicit_file_picker(window, monkeypatch, tmp_path):
    path = str(tmp_path / "fictional.lmr")
    opened = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (path, ""))
    monkeypatch.setattr(window, "open_vault", lambda chosen: opened.append(chosen))
    manager = VaultManagerDialog(window)
    manager.add_existing()
    assert opened == [path]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    manager.add_existing()
    assert opened == [path]
    manager.close()


def test_duration_choices_update_timer_and_support_keyboard(window):
    window.settings.show()
    assert window.idle_guard.seconds == 300
    fifteen = window.idle_choice.group.button(3)
    QTest.mouseClick(fifteen, Qt.MouseButton.LeftButton)
    assert window.idle_guard.seconds == 900
    assert "15 分钟" in window.idle_hint.text()
    first = window.idle_choice.group.button(0)
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Space)
    assert window.idle_guard.seconds == 60
    assert sum(b.isChecked() for b in window.idle_choice.group.buttons()) == 1
    window.settings.close()
