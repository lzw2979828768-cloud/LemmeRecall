import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from PySide6.QtTest import QTest
from pathlib import Path
import time

from lemme_recall.application import MemoryStore
from lemme_recall.domain import validate
from lemme_recall.importers import parse_bytes
from lemme_recall.ui import MainWindow, ManualDialog, MappingDialog, ReviewDialog


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_manual_mapping_review_and_confirmation(app, monkeypatch):
    manual = ManualDialog()
    for key, value in {"name": "演示", "url": "https://example.test", "username": "demo", "password": " DEMO_ONLY "}.items():
        manual.inputs[key].setText(value)
    manual.preview()
    assert manual.result() == QDialog.DialogCode.Accepted
    assert manual.row.record.password == " DEMO_ONLY "
    source = parse_bytes(b"name,url,username,password\nDemo,https://example.test,demo,DEMO_OTHER", "csv")
    mapping = MappingDialog(source)
    mapping.preview()
    assert len(mapping.rows) == 1
    store = MemoryStore()
    dialog = ReviewDialog(store.begin((manual.row,) + mapping.rows, "虚构测试"))
    dialog.show()
    app.processEvents()
    assert not dialog.confirm.isEnabled()
    dialog.buttons["add"].click()
    assert dialog.buttons["update"].isEnabled()
    assert dialog.details.item(3, 1).text() == "已提供（隐藏）"
    dialog.reveal.setChecked(True)
    assert dialog.details.item(3, 1).text() == " DEMO_ONLY "
    dialog.buttons["update"].click()
    assert not dialog.reveal.isChecked()
    assert dialog.confirm.isEnabled()
    assert not store.entries
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.confirm.click()
    assert len(store.entries) == 1
    assert next(iter(store.entries.values())).record.password == "DEMO_OTHER"


def test_cancel_discards_draft_and_gate(app):
    window = MainWindow()
    assert not window.manual.isEnabled()
    window.demo.setChecked(True)
    assert window.manual.isEnabled()
    row = validate(1, {"name": "虚构", "password": "DEMO"})
    review = window.store.begin((row,), "测试")
    dialog = ReviewDialog(review)
    dialog.buttons["add"].click()
    dialog.reject()
    assert review.cancelled and not window.store.entries
    window.close()


def test_background_file_to_mapping_review_and_home(app, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    root = Path(__file__).resolve().parents[1] / "示例" / "导入样本"
    window = MainWindow()
    window.demo.setChecked(True)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(root / "01_基础账号_虚构.csv"), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    def map_exec(dialog):
        dialog.preview()
        return dialog.result()

    def review_exec(dialog):
        while not dialog.review.ready:
            dialog.buttons["add"].click()
        dialog.confirm.click()
        return dialog.result()

    monkeypatch.setattr(MappingDialog, "exec", map_exec)
    monkeypatch.setattr(ReviewDialog, "exec", review_exec)
    window.file.click()
    deadline = time.monotonic() + 5
    while (window.worker.isRunning() or window.accounts.rowCount() != 2) and time.monotonic() < deadline:
        QTest.qWait(10)
    assert window.accounts.rowCount() == 2
    assert "新增 2" in window.status.text()
    assert "DEMO_ONLY" not in " ".join(window.accounts.item(i, j).text() for i in range(2) for j in range(6))
    assert window.file.isEnabled()
    window.close()
