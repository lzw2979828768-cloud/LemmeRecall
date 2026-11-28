import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox, QFileDialog
from filelock import FileLock
from lemme_recall.catalog import VaultCatalog
from lemme_recall.domain import ImportProblem
from lemme_recall.vault import VaultStore
from lemme_recall.ui import MainWindow
from lemme_recall.vault_manager_ui import CreateVaultDialog, VaultManagerDialog


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_catalog_persists_aliases_discovers_old_vaults_excludes_backups(tmp_path):
    catalog = VaultCatalog(tmp_path)
    path = catalog.new_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b'FICTIONAL_TEST_FILE')
    backup = path.parent / '备份' / 'old.lmr'
    backup.parent.mkdir()
    backup.write_bytes(b'FICTIONAL_BACKUP')
    outside = tmp_path / '自选位置' / 'work.lmr'
    catalog.register(outside, '工作')
    assert len(catalog.entries()) == 2
    catalog.register(path, '个人')
    catalog.register(path)  # 再次打开不会覆盖别名。
    reopened = VaultCatalog(tmp_path)
    assert reopened.entries()[catalog.key(path)] == '个人'
    assert reopened.entries()[catalog.key(outside)] == '工作'
    assert catalog.key(backup) not in reopened.entries()
    with pytest.raises(ImportProblem):
        reopened.register(path, ' ')
    assert reopened.entries()[catalog.key(path)] == '个人'


def test_delete_only_selected_file_failure_and_concurrent_write(tmp_path):
    catalog = VaultCatalog(tmp_path)
    path = catalog.new_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b'FICTIONAL_TEST_FILE')
    backup = path.parent / '备份' / 'keep.lmr'
    backup.parent.mkdir()
    backup.write_bytes(b'FICTIONAL_BACKUP')
    catalog.register(path, '删除样本')
    with pytest.raises(ImportProblem, match='无法移入'):
        catalog.delete_file(path, lambda _: False)
    assert path.exists() and catalog.key(path) in catalog.entries()
    with FileLock(str(path) + '.lock'):
        with pytest.raises(ImportProblem):
            catalog.delete_file(path, lambda _: pytest.fail('写入锁存在时不得删除'))
    def trash(p):
        Path(p).rename(tmp_path / '模拟回收站.lmr')
        return True
    catalog.delete_file(path, trash)
    assert not path.exists() and backup.read_bytes() == b'FICTIONAL_BACKUP'
    assert catalog.key(path) not in catalog.entries()


def test_corrupt_catalog_does_not_overwrite(tmp_path):
    catalog = VaultCatalog(tmp_path)
    catalog.path.parent.mkdir(parents=True)
    catalog.path.write_text('broken', encoding='utf-8')
    with pytest.raises(ImportProblem):
        catalog.register(tmp_path / 'v.lmr', '测试')
    assert catalog.path.read_text() == 'broken'


def test_create_dialog_default_custom_and_validation(app, tmp_path, monkeypatch):
    catalog = VaultCatalog(tmp_path)
    default = catalog.new_path()
    dialog = CreateVaultDialog(default)
    assert dialog.path.text() == str(default)
    dialog.password.setText('DEMO_MASTER_2026')
    dialog.repeated.setText('mismatch')
    dialog.validate()
    assert dialog.result() != QDialog.DialogCode.Accepted
    target = tmp_path / 'custom.lmr'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(target), ''))
    dialog.choose_path()
    assert dialog.path.text() == str(target)
    dialog.repeated.setText('DEMO_MASTER_2026')
    dialog.validate()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_manager_create_search_rename_switch_and_delete(app, tmp_path, monkeypatch):
    catalog = VaultCatalog(tmp_path)
    window = MainWindow(catalog=catalog)
    def create_exec(dialog):
        dialog.name.setText('个人资料')
        dialog.password.setText('DEMO_MASTER_MANAGER')
        dialog.repeated.setText('DEMO_MASTER_MANAGER')
        dialog.validate()
        return dialog.result()
    monkeypatch.setattr(CreateVaultDialog, 'exec', create_exec)
    window.create_vault()
    first = window.store
    assert first.path.is_file() and first.path.is_relative_to(catalog.default_directory)
    assert VaultCatalog(tmp_path).entries()[catalog.key(first.path)] == '个人资料'
    second = VaultStore.create(tmp_path / 'custom' / 'work.lmr', 'DEMO_MASTER_MANAGER')
    window.use_vault(second)
    assert first.locked and window.store is second
    manager = VaultManagerDialog(window)
    manager.search.setText('个人资料')
    assert manager.rows.rowCount() == 1
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: ('生活', True))
    manager.rename()
    assert manager.rows.rowCount() == 0
    manager.search.setText('生活')
    assert manager.rows.rowCount() == 1
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: ('DEMO_MASTER_MANAGER', True))
    manager.open_selected()
    assert second.locked and not window.store.locked
    assert window.current_vault_name == '生活'
    manager.refresh()
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
    from lemme_recall import vault_manager_ui
    moved = []
    def fake_trash(p):
        moved.append(p)
        Path(p).rename(tmp_path / '模拟回收站.lmr')
        return True
    monkeypatch.setattr(vault_manager_ui.QFile, 'moveToTrash', fake_trash)
    def delete_exec(dialog):
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(vault_manager_ui.DeleteVaultDialog, 'exec', delete_exec)
    manager.delete()
    assert window.store.locked and moved == [catalog.key(first.path)]
    assert not first.path.exists() and second.path.exists()
    assert not window.detail_fields['password'].text()
    manager.close()
    window.close()

@pytest.mark.parametrize('confirm', [True, False])
def test_manager_optional_backup_cleanup_and_cancel(app, tmp_path, monkeypatch, confirm):
    from lemme_recall import vault_manager_ui
    catalog = VaultCatalog(tmp_path / 'catalog')
    window = MainWindow(catalog=catalog)
    store = VaultStore.create(tmp_path / 'main.lmr', 'DEMO_SYNC_MASTER')
    window.use_vault(store)
    backup = store.backup(tmp_path / 'manual')
    foreign = VaultStore.create(tmp_path / 'foreign.lmr', 'DEMO_SYNC_MASTER')
    foreign_backup = foreign.backup(tmp_path / '备份')
    manager = VaultManagerDialog(window)
    def delete_exec(dialog):
        dialog.with_backups.setChecked(True)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(vault_manager_ui.DeleteVaultDialog, 'exec', delete_exec)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k:
        QMessageBox.StandardButton.Yes if confirm else QMessageBox.StandardButton.No)
    moved = []
    def trash(path):
        target = tmp_path / ('trashed-' + str(len(moved)))
        Path(path).rename(target)
        moved.append(path)
        return True
    monkeypatch.setattr(vault_manager_ui.QFile, 'moveToTrash', trash)
    manager.delete()
    if confirm:
        assert set(moved) == {str(backup.resolve()), str(store.path.resolve())}
        assert window.store.locked and not store.path.exists()
    else:
        assert not moved and not window.store.locked and store.path.exists()
    assert foreign_backup.exists()
    manager.close()
    window.close()
