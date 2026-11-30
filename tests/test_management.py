"""Fictional data only: organization, retention and migration safety contracts."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
import pytest
from lemme_recall.application import MemoryStore, OrganizationEdit
from lemme_recall.domain import ImportProblem, Entry, Record
from lemme_recall.vault import VaultStore
from lemme_recall import vault
from lemme_recall.transfers import export_plain
from lemme_recall.importers import parse_file, candidates, parse_bytes, suggested_mapping

PASSWORD = "FICTIONAL_MASTER_2026"


def seed(store, count=2):
    entries = {str(uuid4()): Record(name=f"虚构账号{i}", url="https://example.invalid", username=str(i),
                password=" FICTIONAL_SECRET ", notes="中文,逗号\n换行", tags=("学习", "工作")) for i in range(count)}
    store.apply({k: Entry(k, r, ("虚构测试",)) for k, r in entries.items()}, store.revision, str(uuid4()))
    return list(entries)


@pytest.fixture
def store(tmp_path):
    result = VaultStore.create(tmp_path / "vault.lmr", PASSWORD)
    result.backup_exclusions = lambda: ()
    return result


def test_category_persistence_history_and_restore(store):
    ids = seed(store)
    OrganizationEdit(store).commit("create", target="空分类")
    OrganizationEdit(store).commit("rename", name="学习", target="阅读")
    assert store.entries[ids[0]].record.tags == ("阅读", "工作")
    assert store.entries[ids[0]].history[-1].tags == ("学习", "工作")
    OrganizationEdit(store).commit("remove", name="工作")
    assert len(store.entries) == 2 and "工作" not in store.categories
    reopened = VaultStore.unlock(store.path, PASSWORD)
    assert "空分类" in reopened.categories
    assert reopened._state["schema_version"] == 3
    assert "空分类".encode() not in store.path.read_bytes()
    store.lock()
    assert store.categories == ()


def test_batch_atomic_rollback_stale_and_trash_limit(store, monkeypatch):
    ids = seed(store, 35)
    stale = OrganizationEdit(store)
    before = dict(store.entries)
    disk = store.path.read_bytes()
    original = vault._atomic_write
    def failure(path, data, **kwargs):
        if Path(path) == store.path:
            raise OSError("test failure")
        return original(path, data, **kwargs)
    monkeypatch.setattr(vault, "_atomic_write", failure)
    with pytest.raises(ImportProblem):
        OrganizationEdit(store).commit("move", target="学习", ids=ids)
    assert dict(store.entries) == before and store.path.read_bytes() == disk
    monkeypatch.setattr(vault, "_atomic_write", original)
    OrganizationEdit(store).commit("move", target="学习", ids=ids)
    assert all(e.record.tags == ("学习",) and len(e.history) == 1 for e in store.entries.values())
    with pytest.raises(ImportProblem):
        stale.commit("trash", ids=ids)
    OrganizationEdit(store).commit("trash", ids=ids)
    assert not store.entries and len(store.trash) == 30


def test_category_validation_and_locked_operation(store):
    OrganizationEdit(store).commit("create", target="分类")
    for target in ("", "分类", "全部账号", "x\ny"):
        with pytest.raises(ImportProblem):
            OrganizationEdit(store).commit("create", target=target)
    action = OrganizationEdit(store)
    store.request_lock()
    with pytest.raises(ImportProblem):
        action.commit("create", target="其他")


def test_retention_protects_manual_other_vault_and_registered(store, tmp_path, monkeypatch):
    ids = seed(store)
    for i in range(8):
        store.backup()
    manual = store.backup(tmp_path / "manual")
    protected = store.backup()
    store.backup_exclusions = lambda: (protected,)
    other = VaultStore.create(store.path.parent / "备份" / "other.lmr", PASSWORD)
    moved = []
    def recycle(path):
        moved.append(path)
        Path(path).unlink()
        return True
    from PySide6.QtCore import QFile
    monkeypatch.setattr(QFile, "moveToTrash", recycle)
    store.set_backup_keep(5, store.revision)
    assert len([r for r in store.list_backups() if r[4]]) == 5
    assert manual.exists() and protected.exists() and other.path.exists()
    assert moved
    reopened = VaultStore.unlock(store.path, PASSWORD)
    assert reopened.backup_keep == 5
    OrganizationEdit(store).commit("move", target="学习", ids=ids)
    assert len([r for r in store.list_backups() if r[4]]) == 5


def test_backup_stale_digest_and_cleanup_failure(store, monkeypatch):
    seed(store)
    rows = store.list_backups()
    Path(rows[0][0]).write_bytes(b"changed")
    with pytest.raises(ImportProblem):
        store.remove_backups(rows, trash=lambda _: pytest.fail("must not delete"))
    for _ in range(7):
        store.backup()
    from PySide6.QtCore import QFile
    monkeypatch.setattr(QFile, "moveToTrash", lambda _: (False, ""))
    store.set_backup_keep(5, store.revision)
    assert store.backup_keep == 5 and store.backup_warning
    assert VaultStore.unlock(store.path, PASSWORD).backup_keep == 5


def test_encrypted_migration_complete_and_no_overwrite(store, tmp_path):
    ids = seed(store)
    OrganizationEdit(store).commit("create", target="空分类")
    OrganizationEdit(store).commit("move", target="学习", ids=ids)
    OrganizationEdit(store).commit("trash", ids=ids[:1])
    path = tmp_path / "migration.lmr"
    store.export_encrypted(path)
    exported = VaultStore.unlock(path, PASSWORD)
    assert exported.vault_id != store.vault_id
    assert dict(exported.entries) == dict(store.entries)
    assert dict(exported.trash) == dict(store.trash)
    assert exported.categories == store.categories
    assert b"FICTIONAL_SECRET" not in path.read_bytes()
    with pytest.raises(ImportProblem):
        store.inspect_backup(path, PASSWORD)
    with pytest.raises(ImportProblem):
        store.export_encrypted(store.path)
    store.request_lock()
    with pytest.raises(ImportProblem):
        store.export_encrypted(tmp_path / "locked.lmr")


@pytest.mark.parametrize("kind", ["json", "csv"])
def test_plain_export_roundtrip_and_confirmation(store, tmp_path, kind):
    seed(store)
    target = tmp_path / ("export." + kind)
    with pytest.raises(ImportProblem):
        export_plain(store, target, kind, expected_revision=store.revision)
    assert not target.exists()
    export_plain(store, target, kind, confirmed=True, expected_revision=store.revision)
    imported = candidates(parse_file(target))
    assert [r.record for r in imported] == [e.record for e in store.entries.values()]
    with pytest.raises(ImportProblem):
        export_plain(store, target, kind, confirmed=True, expected_revision=store.revision)
    with pytest.raises(ImportProblem):
        export_plain(store, tmp_path / "stale.json", "json", confirmed=True, expected_revision=-1)


def test_json_null_and_arbitrary_tags(tmp_path):
    store = MemoryStore()
    key = str(uuid4())
    record = Record(name="虚构", password=None, tags=("a;b", "中文"))
    store.apply({key: Entry(key, record, ())}, 0, str(uuid4()))
    export_plain(store, tmp_path / "out.json", "json", confirmed=True, expected_revision=1)
    assert candidates(parse_file(tmp_path / "out.json"))[0].record == record
    with pytest.raises(ImportProblem):
        export_plain(store, tmp_path / "out.csv", "csv", confirmed=True, expected_revision=1)


@pytest.mark.parametrize("header", ["name,url,username,password,note", "name,url,username,password,notes", "name,origin,username,password,notes"])
def test_browser_column_presets_fictional(header):
    source = parse_bytes((header + '\nDemo,https://example.invalid,user," demo,secret ",note\n').encode(), "csv")
    row = candidates(source, suggested_mapping(source))[0]
    assert row.record.password == " demo,secret " and row.record.notes == "note"


def test_management_ui_and_multiselect(qt_application_lifetime, tmp_path):
    from PySide6.QtWidgets import QAbstractItemView, QLineEdit
    from lemme_recall.ui import MainWindow
    from lemme_recall.management_ui import CategoriesDialog, BatchDialog, ExportDialog
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    assert window.accounts.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    categories = CategoriesDialog(window)
    categories.name.setText("空分类")
    categories.change("create")
    assert "空分类" in window.store.categories
    batch = BatchDialog(window, ids)
    assert batch.target.findData("空分类") >= 0
    export = ExportDialog(window)
    assert export.kind.findData("json") >= 0
    for dialog in (categories, batch, export):
        dialog.reject()
        dialog.deleteLater()
    window.store = MemoryStore()
    window.close()
    window.deleteLater()



def test_restore_retains_categories_and_manual_backup_inside_auto_folder(store, tmp_path):
    seed(store)
    OrganizationEdit(store).commit("create", target="空分类")
    manual = store.backup(store.path.parent / "备份")
    assert not next(r for r in store.list_backups() if r[0] == str(manual.resolve()))[4]
    preview = store.inspect_backup(manual, PASSWORD)
    OrganizationEdit(store).commit("remove", name="空分类")
    with pytest.raises(ImportProblem):
        store.restore(preview, confirmed=True)
    store.restore(store.inspect_backup(manual, PASSWORD), confirmed=True)
    assert "空分类" in store.categories


@pytest.mark.parametrize("field,value", [("categories", [1]), ("categories", "bad"), ("backup_keep", True), ("backup_keep", -1)])
def test_metadata_validation(store, field, value):
    state = dict(store._state, schema_version=3)
    state[field] = value
    with pytest.raises(ValueError):
        vault._validate_state(state)


def test_management_windows_clear_immediately_on_lock(store, qt_application_lifetime):
    from lemme_recall.ui import MainWindow
    from lemme_recall.management_ui import CategoriesDialog, BatchDialog, BackupsDialog, ExportDialog
    from PySide6.QtWidgets import QLineEdit
    ids = seed(store)
    window = MainWindow()
    window.use_vault(store)
    dialogs = [CategoriesDialog(window), BatchDialog(window, ids), BackupsDialog(window), ExportDialog(window)]
    for dialog in dialogs:
        dialog.show()
    window.lock_vault()
    assert all(not d.isVisible() for d in dialogs)
    assert not dialogs[0].rows.count() and not dialogs[0].name.text()
    assert not dialogs[1].target.count() and not dialogs[2].rows.rowCount()
    assert not dialogs[3].kind.count() and not window.categories_button.isEnabled()
    window.close()
    for dialog in dialogs:
        dialog.deleteLater()
    window.deleteLater()
