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
    assert dialog.review.position == 1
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


def test_cancel_discards_draft_and_add_available(app):
    window = MainWindow()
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
    assert "DEMO_ONLY" not in " ".join(window.accounts.item(i, j).text() for i in range(2) for j in range(window.accounts.columnCount()))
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
    from lemme_recall.vault_manager_ui import CreateVaultDialog
    def create_exec(dialog):
        dialog.path.setText(str(path))
        dialog.password.setText(password)
        dialog.repeated.setText(password)
        dialog.validate()
        return dialog.result()
    monkeypatch.setattr(CreateVaultDialog, "exec", create_exec)
    window = MainWindow()
    window.create_vault()
    assert isinstance(window.store, VaultStore) and path.exists()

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
    reopened.add_existing_vault()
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
    for name, user, source in [("第一个账号", "first", "来源 A"), ("待补全账号", "", "来源 B")]:
        plan = window.store.begin((validate(1, dict(name=name, url="https://demo.example", username=user, password="DEMO_ONLY")),), source)
        plan.decide("add")
        plan.commit(confirmed=True)
    first, second = tuple(window.store.entries)
    original = window.store.entries[first]
    window.refresh_accounts()
    window.search.setText("待补全")
    assert window.visible_ids == [second] and window.accounts.rowCount() == 1
    window.accounts.selectRow(0)
    assert window.edit_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    def edit_exec(dialog):
        assert dialog.edit.entry_id == second
        dialog.inputs["username"].setText("filled")
        dialog.save.click()
        return dialog.result()
    monkeypatch.setattr(EditDialog, "exec", edit_exec)
    window.edit_button.click()
    assert window.store.entries[first] == original
    assert not window.store.entries[second].needs_review
    assert window.visible_ids == [second]
    window.close()


def test_direct_edit_preserves_untouched_multiline_fields(app, monkeypatch):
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
    assert dialog.save.isEnabled()
    dialog.inputs["name"].setText("再次修改")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("普通编辑不应二次确认"))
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
    assert dialog.values()["notes"] == "补充说明\n新一行"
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
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.save.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.clear_sensitive()
    store.lock()
    reopened = VaultStore.unlock(store.path, password)
    assert reopened.entries[key].record.username == "fixed" and not reopened.entries[key].needs_review

def test_categories_search_details_and_lock(app, tmp_path):
    from lemme_recall.vault import VaultStore
    from PySide6.QtWidgets import QLineEdit
    store = VaultStore.create(tmp_path / 'categories.lmr', 'DEMO_MASTER_CATEGORY')
    for name, tags in [('工作账号', ['工作', '开发']), ('学习账号', ['学习']), ('其他账号', [])]:
        review = store.begin((validate(1, dict(name=name, url='https://demo.example', username=name,
            password='DEMO_CATEGORY_SECRET', tags=tags)),), '虚构分类样本')
        review.decide('add')
        review.commit(confirmed=True)
    window = MainWindow()
    window.use_vault(store)
    labels = [window.navigation.item(i).text() for i in range(window.navigation.count())]
    window.navigation.setCurrentRow(labels.index('工作'))
    assert window.accounts.rowCount() == 1
    assert window.detail_title.text() == '工作账号'
    window.reveal.click()
    assert window.detail_fields['password'].echoMode() == QLineEdit.EchoMode.Normal
    window.search.setText('不存在')
    assert window.accounts.rowCount() == 0 and not window.detail_fields['password'].text()
    window.search.clear()
    assert window.detail_fields['password'].echoMode() == QLineEdit.EchoMode.Password
    window.lock_vault()
    assert not any(field.text() for field in window.detail_fields.values())
    assert window.navigation.count() == 2
    # 设置是长期存在的窗口；锁定不得清空按钮和锁定间隔选项。
    assert window.idle_choice.count() == 4
    window.use_vault(VaultStore.unlock(store.path, 'DEMO_MASTER_CATEGORY'))
    assert '工作' in [window.navigation.item(i).text() for i in range(window.navigation.count())]
    window.close()


def test_manual_add_saves_without_import_review(app, monkeypatch):
    window = MainWindow()
    def manual_exec(dialog):
        for key, value in dict(name='手动账号', url='https://manual.example', username='demo',
            password=' DEMO_ONLY ', tags='工作;开发').items():
            dialog.inputs[key].setText(value)
        dialog.preview()
        return dialog.result()
    monkeypatch.setattr(ManualDialog, 'exec', manual_exec)
    monkeypatch.setattr(ReviewDialog, 'exec', lambda *a: pytest.fail('普通新增不应打开导入核对'))
    window.add_manual()
    entry = next(iter(window.store.entries.values()))
    assert entry.record.password == ' DEMO_ONLY ' and entry.record.tags == ('工作', '开发')
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.close()


def test_edit_conflict_requires_decision(app, monkeypatch):
    from lemme_recall.edit_ui import EditDialog
    store = MemoryStore()
    for user in ('first', 'second'):
        review = store.begin((validate(1, dict(name=user, url='https://same.example', username=user,
            password='DEMO_ONLY')),), '虚构样本')
        review.decide('add')
        review.commit(confirmed=True)
    first, second = tuple(store.entries)
    original = dict(store.entries)
    dialog = EditDialog(store, second)
    dialog.inputs['username'].setText('first')
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.No)
    dialog.save.click()
    assert dict(store.entries) == original
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.save.click()
    assert store.entries[first] == original[first]
    assert store.entries[second].record.username == 'first'
    dialog.clear_sensitive()


def test_import_auto_new_and_duplicate_stays_draft_until_confirmed(app):
    row = validate(1, dict(name='演示', url='https://demo.example', username='demo', password='DEMO_ONLY'))
    store = MemoryStore()
    dialog = ReviewDialog(store.begin((row, row), '虚构样本'))
    assert dialog.confirm.isEnabled()
    assert dialog.review.summary().added == 1 and dialog.review.summary().skipped == 1
    assert not store.entries
    dialog.confirm.click()
    assert len(store.entries) == 1

@pytest.mark.parametrize('confirm', [False, True])
def test_bulk_add_csv_incomplete_conflict_duplicate_and_invalid(app, confirm):
    store = MemoryStore()
    existing = validate(1, dict(name='已有账号', url='https://same.example', username='demo', password='DEMO_OLD'))
    seed = store.begin((existing,), '虚构样本')
    seed.decide('add')
    seed.commit(confirmed=True)
    original = dict(store.entries)
    source = parse_bytes(('name,url,username,password\n'
        '缺少用户名,https://missing.example,,DEMO_ONLY\n'
        '冲突账号,https://same.example,demo,DEMO_NEW\n'
        '冲突账号,https://same.example,demo,DEMO_NEW\n'
        ',,demo,DEMO_INVALID\n'
        '普通账号,https://new.example,demo,DEMO_ONLY\n').encode(), 'csv')
    mapping = MappingDialog(source)
    mapping.preview()
    dialog = ReviewDialog(store.begin(mapping.rows, '虚构 CSV'))
    assert dialog.bulk_add.isEnabled() and not dialog.confirm.isEnabled()
    dialog.bulk_add.click()
    result = dialog.review.summary()
    assert (result.added, result.updated, result.skipped, result.excluded) == (3, 0, 1, 1)
    assert dict(store.entries) == original
    assert dialog.confirm.isEnabled() and not dialog.bulk_add.isEnabled()
    if confirm:
        dialog.confirm.click()
        assert len(store.entries) == 4
        assert all(store.entries[key] == entry for key, entry in original.items())
    else:
        dialog.reject()
        assert dict(store.entries) == original
