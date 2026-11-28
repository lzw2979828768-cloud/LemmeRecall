from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
import pytest
from lemme_recall.application import MemoryStore, TrashAction
from lemme_recall.catalog import VaultCatalog
from lemme_recall.domain import Entry, Record, ImportProblem
from lemme_recall.vault import VaultStore, _encode, _decode

PASSWORD = 'DEMO_RETENTION_MASTER'


def records(count):
    return {str(uuid4()): Record(name=f'虚构账号{i}', url=f'https://demo{i}.example', username='demo',
        password=f'DEMO_SECRET_{i}') for i in range(count)}


def test_memory_trash_keeps_latest_30_and_restores():
    store = MemoryStore()
    entries = {key: Entry(key, record, ()) for key, record in records(35).items()}
    store.apply(entries, 0, str(uuid4()))
    keys = list(entries)
    for key in keys:
        TrashAction(store, key).commit(confirmed=True)
    assert set(store.trash) == set(keys[-30:])
    assert all(key not in store._entries for key in keys[:5])
    TrashAction(store, keys[-1], restore=True).commit(confirmed=True)
    assert keys[-1] in store.entries and len(store.trash) == 29


def test_old_vault_retention_persists_and_restore_is_limited(tmp_path):
    store = VaultStore.create(tmp_path / 'main.lmr', PASSWORD)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    entries = [Entry(key, r, (), history=(r,), deleted_at=(start + timedelta(seconds=i)).isoformat())
        for i, (key, r) in enumerate(records(35).items())]
    old_state = dict(store._state, entries=[asdict(e) for e in entries])
    old_blob = _encode(old_state, store._header, store._key)
    store.path.write_bytes(old_blob)
    old_backup = tmp_path / 'old-backup.lmr'
    old_backup.write_bytes(old_blob)
    store = VaultStore.unlock(store.path, PASSWORD)
    assert set(store.trash) == {e.entry_id for e in entries[-30:]}
    persisted, _, _ = _decode(store.path.read_bytes(), password=PASSWORD)
    assert len(persisted['entries']) == 30
    assert all(e['entry_id'] not in {item.entry_id for item in entries[:5]} for e in persisted['entries'])
    preview = store.inspect_backup(old_backup, PASSWORD)
    store.restore(preview, confirmed=True)
    assert len(VaultStore.unlock(store.path, PASSWORD).trash) == 30
    assert old_backup.read_bytes() == old_blob
    restored = VaultStore.recover(old_backup, PASSWORD, tmp_path / 'recovered.lmr')
    assert len(restored.trash) == 30 and old_backup.read_bytes() == old_blob
    checked = VaultStore.unlock(old_backup, PASSWORD, enforce_trash_limit=False)
    restored_copy = checked.recover_to(tmp_path / 'recovered-copy.lmr')
    assert len(restored_copy.trash) == 30 and old_backup.read_bytes() == old_blob


def test_retention_write_failure_preserves_original(tmp_path, monkeypatch):
    store = VaultStore.create(tmp_path / 'main.lmr', PASSWORD)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    entries = {key: Entry(key, r, (), deleted_at=(start + timedelta(seconds=i)).isoformat())
        for i, (key, r) in enumerate(records(30).items())}
    active_key, active_record = next(iter(records(1).items()))
    entries[active_key] = Entry(active_key, active_record, ())
    store.apply(entries, store.revision, str(uuid4()))
    original = store.path.read_bytes()
    monkeypatch.setattr(store, '_backup', lambda *a: (_ for _ in ()).throw(OSError()))
    with pytest.raises(ImportProblem):
        TrashAction(store, active_key).commit(confirmed=True)
    assert len(store.trash) == 30 and active_key in store.entries
    assert store.path.read_bytes() == original


def test_backup_plan_identifies_auto_manual_legacy_and_old_password(tmp_path):
    store = VaultStore.create(tmp_path / 'main.lmr', PASSWORD)
    auto = store.backup()
    manual = store.backup(tmp_path / 'manual')
    legacy = tmp_path / 'old-location' / 'copy.lmr'
    legacy.parent.mkdir()
    legacy.write_bytes(auto.read_bytes())
    foreign = VaultStore.create(tmp_path / 'other.lmr', PASSWORD)
    foreign_backup = foreign.backup(tmp_path / '备份')
    broken = tmp_path / '备份' / 'bad.lmr'
    broken.write_bytes(b'FICTIONAL_BROKEN_FILE')
    store.change_password(PASSWORD, 'DEMO_CHANGED_MASTER', confirmed=True)
    plan = store.deletion_plan((legacy.parent,))
    files = {p for p, _ in plan.backups}
    assert {str(p.resolve()) for p in (auto, manual, legacy)} <= files
    assert str(foreign_backup.resolve()) not in files and plan.unrecognized == 2
    locked_plan = VaultStore.inspect_deletion(store.path, 'DEMO_CHANGED_MASTER', (legacy.parent,))
    assert plan == locked_plan
    excluded = store.deletion_plan(excluded=(manual,))
    assert str(manual.resolve()) not in {p for p, _ in excluded.backups}


def test_sync_delete_preflight_and_partial_failure(tmp_path):
    catalog = VaultCatalog(tmp_path / 'catalog')
    store = VaultStore.create(tmp_path / 'main.lmr', PASSWORD)
    catalog.register(store.path, '虚构测试')
    store.backup()
    store.backup(tmp_path / 'manual')
    plan = store.deletion_plan()
    first = Path(plan.backups[0][0])
    original = first.read_bytes()
    first.write_bytes(b'FICTIONAL_CHANGED')
    with pytest.raises(ImportProblem, match='文件已变化'):
        catalog.delete_file(store.path, lambda _: pytest.fail('检查失败不能删除'), plan)
    first.write_bytes(original)
    removed = []
    def partial(path):
        if removed:
            return False
        Path(path).rename(tmp_path / '模拟回收站.lmr')
        removed.append(path)
        return True
    with pytest.raises(ImportProblem, match='主库保留'):
        catalog.delete_file(store.path, partial, plan)
    assert store.path.exists() and len(removed) == 1
    plan = store.deletion_plan()
    def trash(path):
        Path(path).rename(tmp_path / (str(uuid4()) + '.trashed'))
        return True
    catalog.delete_file(store.path, trash, plan)
    assert not store.path.exists() and not catalog.entries()
