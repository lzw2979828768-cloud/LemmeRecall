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


@pytest.mark.parametrize("text", ["新增账号", "打开 / 解锁", "一键新增剩余记录（不覆盖已有）"])
def test_button_foreground_is_not_clipped_at_preferred_size(app, text):
    from lemme_recall.appearance import STYLE, icon
    button = Button(text)
    button.setObjectName("primary")
    button.setStyleSheet(STYLE)
    button.setIcon(icon("plus", "#ffffff"))
    button.resize(button.sizeHint())
    button.show()
    button.clearFocus()
    set_reduced_motion(True)
    QTest.qWait(20)

    def white_pixels():
        image = button.grab().toImage()
        inset = int(6 * image.devicePixelRatio())  # Exclude the independent keyboard focus ring.
        return sum(image.pixelColor(x, y).red() > 240 and
                   image.pixelColor(x, y).green() > 240 and
                   image.pixelColor(x, y).blue() > 240
                   for y in range(inset, image.height()-inset) for x in range(inset, image.width()-inset))

    compact = white_pixels()
    button.resize(button.width() + 80, button.height())
    QTest.qWait(20)
    assert compact > 0
    assert compact == white_pixels(), "Widening a button must not reveal previously clipped text"
    button.close()


def test_rounded_menu_preserves_keyboard_actions_and_transparent_corners(app):
    from lemme_recall.appearance import RoundedMenu
    from PySide6.QtCore import QPoint
    menu = RoundedMenu()
    disabled = menu.addAction("不可用")
    disabled.setEnabled(False)
    action = menu.addAction("重命名")
    triggered = []
    action.triggered.connect(lambda: triggered.append(True))
    menu.popup(QPoint(20, 20))
    QTest.qWait(20)
    assert menu.grab().toImage().pixelColor(0, 0).alpha() == 0
    menu.setActiveAction(action)
    QTest.keyClick(menu, Qt.Key.Key_Return)
    assert triggered == [True]
    assert not menu.isVisible()
    menu.popup(QPoint(20, 20))
    QTest.keyClick(menu, Qt.Key.Key_Escape)
    assert triggered == [True]
    assert not menu.isVisible()


def test_navigation_focus_keeps_rounded_corners_and_keyboard_selection(app):
    window = MainWindow()
    window.show()
    navigation = window.navigation
    navigation.setFocus()
    navigation.setCurrentRow(0)
    QTest.keyClick(navigation, Qt.Key.Key_Down)
    assert navigation.currentRow() == 1
    QTest.qWait(20)
    rect = navigation.visualItemRect(navigation.currentItem())
    image = navigation.viewport().grab().toImage()
    dpr = image.devicePixelRatio()
    corner = image.pixelColor(int((rect.left()+1)*dpr), int((rect.top()+2)*dpr))
    assert corner.name().lower() not in ("#3567ce", "#e8f0ff")
    window.close()
