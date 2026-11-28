"""Keep QApplication alive until every test window has been destroyed."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session", autouse=True)
def qt_application_lifetime():
    app = QApplication.instance() or QApplication([])
    yield app
    # close() only hides widgets; callbacks can keep Python wrappers alive.
    # Destroy native popups and windows while QApplication still exists.
    for widget in app.topLevelWidgets():
        widget.hide()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
