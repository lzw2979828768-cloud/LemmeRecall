"""Windows session/power messages; no hooks into keyboard or user input."""
import ctypes
import sys
from ctypes import wintypes
from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication


class SystemLockMonitor(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.handle = None
        self.wts = None
        self.installed = False

    def start(self):
        if sys.platform != "win32":
            return False
        self.handle = int(self.owner.winId())
        self.wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
        self.wts.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.wts.WTSRegisterSessionNotification.restype = wintypes.BOOL
        self.wts.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
        self.wts.WTSUnRegisterSessionNotification.restype = wintypes.BOOL
        registered = bool(self.wts.WTSRegisterSessionNotification(self.handle, 0))
        QApplication.instance().installNativeEventFilter(self)
        self.installed = True
        return registered

    def handle_message(self, message, parameter):
        # Lock, logoff, console/remote disconnect; suspend and resume (defence in depth).
        if ((message == 0x02B1 and parameter in (2, 4, 6, 7)) or
                (message == 0x0218 and parameter in (4, 7, 18))):
            self.owner.lock_vault()
            return True
        return False

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if int(msg.hWnd or 0) == self.handle:
                self.handle_message(msg.message, msg.wParam)
        return False, 0

    def stop(self):
        if self.installed:
            QApplication.instance().removeNativeEventFilter(self)
            self.installed = False
        if self.wts is not None and self.handle is not None:
            self.wts.WTSUnRegisterSessionNotification(self.handle)
            self.handle = None
