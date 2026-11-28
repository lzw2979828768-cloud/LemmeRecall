"""剪贴板所有权检查与应用内闲置计时。"""
import time
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, QMimeData, QEvent
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

TOKEN = "application/x-lemmerecall-copy-id"


class ClipboardGuard(QObject):
    def __init__(self, clipboard, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.clipboard, self.clock = clipboard, clock
        self.token = None
        self.value = None
        self.deadline = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.expire)
        clipboard.dataChanged.connect(self.changed)

    def owns(self):
        data = self.clipboard.mimeData()
        return bool(self.token and data and bytes(data.data(TOKEN)) == self.token and data.text() == self.value)

    def copy(self, value, seconds=30):
        self.timer.stop()
        token = str(uuid4()).encode()
        data = QMimeData()
        data.setText(value)
        data.setData(TOKEN, token)
        self.token, self.value = token, value
        self.deadline = self.clock() + seconds
        self.clipboard.setMimeData(data)
        if self.owns():
            self.timer.start(max(1, int(seconds * 1000)))

    def changed(self):
        if self.token and not self.owns():
            self.forget()

    def forget(self):
        self.timer.stop()
        self.token, self.value = None, None

    def clear_owned(self):
        owned = self.owns()
        self.forget()
        if owned:
            self.clipboard.clear()

    def expire(self):
        remaining = self.deadline - self.clock()
        if self.token and remaining > 0:
            self.timer.start(max(1, int(remaining * 1000)))
            return
        self.clear_owned()


class IdleGuard(QObject):
    def __init__(self, owner, callback, enabled, clock=time.monotonic):
        super().__init__(owner)
        self.owner, self.callback, self.enabled, self.clock = owner, callback, enabled, clock
        self.seconds = 300
        self.last_activity = clock()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.check)
        QApplication.instance().installEventFilter(self)
        self.timer.start()

    def touch(self):
        self.last_activity = self.clock()

    def set_seconds(self, seconds):
        self.seconds = seconds
        self.touch()

    def check(self):
        if self.enabled() and self.clock() - self.last_activity >= self.seconds:
            self.callback()

    def eventFilter(self, obj, event):
        if not isValid(self.owner):
            return False
        if isinstance(obj, QWidget) and (obj is self.owner or self.owner.isAncestorOf(obj)):
            if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove,
                                QEvent.Type.Wheel, QEvent.Type.TouchBegin):
                # 唤醒后先检查超时，不能让第一次点击悄悄续期旧会话。
                expired = self.enabled() and self.clock() - self.last_activity >= self.seconds
                if expired:
                    self.callback()
                    return True
                self.touch()
        return False
