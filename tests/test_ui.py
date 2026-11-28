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
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(root / "01_基础账号_虚构.csv"), ""))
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


def test_vault_ui_create_save_reopen_backup_restore(app, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog, QInputDialog
    from lemme_recall.vault import VaultStore
    path = tmp_path / "保险库.lmr"
    password = "DEMO_UI_MASTER_2026"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), ""))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: (password, True))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window = MainWindow()
    window.create_vault()
    assert isinstance(window.store, VaultStore) and path.exists()
    window.demo.setChecked(True)

    def accept_review(dialog):
        dialog.buttons["add"].click()
        dialog.confirm.click()
        return dialog.result()

    monkeypatch.setattr(ReviewDialog, "exec", accept_review)
    window.start_review((validate(1, dict(name="虚构", url="https://example.test", username="demo", password="DEMO_UI_SECRET")),), "test")
    assert "已加密保存" in window.status.text()
    window.close()
    reopened = MainWindow()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(path), ""))
    reopened.open_vault()
    assert reopened.accounts.rowCount() == 1
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **kw: str(tmp_path / "手动备份"))
    reopened.backup_vault()
    backup = next((tmp_path / "手动备份").glob("*.lmr"))
    reopened.start_review((validate(1, dict(name="第二条", url="https://other.example", username="demo", password="DEMO_UI_2")),), "test")
    assert reopened.accounts.rowCount() == 2
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(backup), ""))
    reopened.restore_vault()
    assert reopened.accounts.rowCount() == 1
    reopened.lock_vault()
    assert reopened.accounts.rowCount() == 0 and not reopened.manual.isEnabled()
    target = tmp_path / "恢复新库.lmr"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    reopened.restore_vault()
    assert reopened.accounts.rowCount() == 1 and target.exists()
    reopened.close()


def test_lock_discards_late_parser_results(app, tmp_path):
    from lemme_recall.vault import VaultStore
    window = MainWindow()
    window.use_vault(VaultStore.create(tmp_path / "test.lmr", "DEMO_MASTER_2026"))
    window.parse_epoch = window.epoch
    window.lock_vault()
    window.loaded(parse_bytes(b"name\nDemo", "csv"))
    assert not window.store.entries and window.accounts.rowCount() == 0
    window.close()


def test_filtered_selection_edits_correct_id_and_resolves_pending(app, monkeypatch):
    from lemme_recall.edit_ui import EditDialog
    window = MainWindow()
    window.demo.setChecked(True)
    for name, user, source in [("第一个账号", "first", "来源 A"), ("待补全账号", "", "来源 B")]:
        plan = window.store.begin((validate(1, dict(name=name, url="https://demo.example", username=user, password="DEMO_ONLY")),), source)
        plan.decide("add")
        plan.commit(confirmed=True)
    first, second = tuple(window.store.entries)
    original = window.store.entries[first]
    window.refresh_accounts()
    window.search.setText("待补全")
    window.source_filter.setCurrentIndex(window.source_filter.findData("来源 B"))
    window.review_filter.setCurrentIndex(window.review_filter.findData(True))
    assert window.visible_ids == [second] and window.accounts.rowCount() == 1
    window.accounts.selectRow(0)
    assert window.edit_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    def edit_exec(dialog):
        assert dialog.edit.entry_id == second
        dialog.inputs["username"].setText("filled")
        dialog.preview_button.click()
        dialog.resolved.setChecked(True)
        dialog.save.click()
        return dialog.result()
    monkeypatch.setattr(EditDialog, "exec", edit_exec)
    window.edit_button.click()
    assert window.store.entries[first] == original
    assert not window.store.entries[second].needs_review
    assert window.accounts.rowCount() == 0 and not window.edit_button.isEnabled()
    window.review_filter.setCurrentIndex(0)
    assert window.visible_ids == [second]
    window.close()


def test_edit_preview_invalidates_and_preserves_untouched_multiline_fields(app, monkeypatch):
    from lemme_recall.edit_ui import EditDialog
    store = MemoryStore()
    values = dict(name="演示", url="https://demo.example", username="demo", password=" DEMO_SPACES ",
                  notes="第一行\r\n第二行", tags=["含;分号", "含\n换行"])
    plan = store.begin((validate(1, values),), "测试")
    plan.decide("add")
    plan.commit(confirmed=True)
    key = next(iter(store.entries))
    old = store.entries[key]
    dialog = EditDialog(store, key)
    dialog.inputs["name"].setText("新名称")
    dialog.preview_button.click()
    assert dialog.save.isEnabled()
    assert dialog.details.item(3, 1).text() == "已提供（隐藏）"
    dialog.inputs["name"].setText("再次修改")
    assert not dialog.save.isEnabled() and dialog.preview_values is None
    dialog.preview_button.click()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    dialog.save.click()
    assert store.entries[key] == old
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.save.click()
    new = store.entries[key].record
    assert new.name == "再次修改" and new.notes == values["notes"]
    assert new.tags == tuple(values["tags"]) and new.password == values["password"]
    dialog.clear_sensitive()


def test_edit_dialog_cancel_and_incomplete_state(app):
    from lemme_recall.edit_ui import EditDialog
    store = MemoryStore()
    plan = store.begin((validate(1, dict(name="待补全", password=None)),), "测试")
    plan.decide("add")
    plan.commit(confirmed=True)
    key = next(iter(store.entries))
    old = store.entries[key]
    dialog = EditDialog(store, key)
    dialog.inputs["notes"].setPlainText("补充说明\n新一行")
    dialog.preview_button.click()
    assert not dialog.resolved.isEnabled()
    assert dialog.preview_values["notes"] == "补充说明\n新一行"
    dialog.reject()
    dialog.clear_sensitive()
    assert store.entries[key] == old


def test_persistent_editor_saves_and_survives_reopen(app, tmp_path, monkeypatch):
    from lemme_recall.edit_ui import EditDialog
    from lemme_recall.vault import VaultStore
    password = "DEMO_MASTER_EDIT_UI"
    store = VaultStore.create(tmp_path / "编辑测试.lmr", password)
    plan = store.begin((validate(1, dict(name="演示", url="https://demo.example", username="", password="DEMO_ONLY")),), "测试")
    plan.decide("add")
    plan.commit(confirmed=True)
    key = next(iter(store.entries))
    dialog = EditDialog(store, key)
    dialog.inputs["username"].setText("fixed")
    dialog.preview_button.click()
    dialog.resolved.setChecked(True)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.save.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.clear_sensitive()
    store.lock()
    reopened = VaultStore.unlock(store.path, password)
    assert reopened.entries[key].record.username == "fixed" and not reopened.entries[key].needs_review
