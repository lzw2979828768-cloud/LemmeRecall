"""Interaction regressions for the shared desktop controls; fictional data only."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QAbstractAnimation
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from lemme_recall.appearance import Button, set_reduced_motion
from lemme_recall.domain import validate
from lemme_recall.ui import MainWindow, ManualDialog


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    yield app
    set_reduced_motion(False)


def test_motion_can_stop_mid_press_without_delaying_click(app):
    button = Button("保存")
    clicked = []
    button.clicked.connect(lambda: clicked.append(True))
    button.show()
    QTest.qWait(20)
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    set_reduced_motion(True)
    assert button._animation.state() == QAbstractAnimation.State.Stopped
    assert button._background == button.target_color()
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
    assert clicked == [True]
    button.setEnabled(False)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicked == [True]
    button.close()


def test_inline_validation_retains_input_and_enter_saves(app, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail("Validation should remain inline"))
    dialog = ManualDialog()
    dialog.show()
    dialog.inputs["password"].setText("FICTIONAL_ONLY")
    dialog.preview()
    assert dialog.error.text() == "名称和网址至少填写一项"
    assert dialog.inputs["password"].text() == "FICTIONAL_ONLY"
    assert dialog.result() != QDialog.DialogCode.Accepted
    dialog.inputs["name"].setText("虚构账号")
    QTest.keyClick(dialog.inputs["name"], Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert not dialog.error.text()


def test_empty_search_recovers_and_password_action_resets(app):
    window = MainWindow()
    review = window.store.begin((validate(1, {"name": "虚构账号", "password": "FICTIONAL_ONLY", "tags": ["学习"]}),), "虚构测试")
    review.decide("add")
    review.commit(confirmed=True)
    window.refresh_accounts()
    window.show()
    set_reduced_motion(True)
    QTest.qWait(30)
    # Verify the actual viewport: native selection must not square off rounded corners.
    rect = window.accounts.visualRect(window.accounts.model().index(0, 0))
    image = window.accounts.viewport().grab().toImage()
    scale = image.devicePixelRatio()
    corner = image.pixelColor(int((rect.left() + 6) * scale), int((rect.top() + 4) * scale))
    center = image.pixelColor(int((rect.right() - 15) * scale), int(rect.center().y() * scale))
    assert corner.name().lower() == "#ffffff"
    assert center.name().lower() == "#e8f0ff"
    window.reveal.click()
    assert window.reveal.accessibleName() == "隐藏密码"
    window.search.setText("不会匹配的关键词")
    assert window.empty_state.isVisible()
    assert window.clear_search.isVisible()
    assert window.detail_fields["password"].text() == ""
    window.clear_search.click()
    assert window.accounts.rowCount() == 1
    assert not window.empty_state.isVisible()
    assert window.reveal.accessibleName() == "显示密码"
    from lemme_recall.application import MemoryStore
    window.store = MemoryStore()
    window.close()
