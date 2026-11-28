import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from filelock import FileLock

from lemme_recall import vault
from lemme_recall.domain import ImportProblem, validate
from lemme_recall.vault import VaultStore

PASSWORD = "DEMO_MASTER_ONLY_2026"
SECRET = "DEMO_ACCOUNT_SECRET_NEVER_PLAINTEXT"


def add(store, username="demo"):
    row = validate(1, dict(name="演示测试", url="https://vault.example", username=username, password=SECRET))
    plan = store.begin((row,), "虚构测试")
    plan.decide("add")
    return plan


@pytest.fixture
def store(tmp_path):
    return VaultStore.create(tmp_path / "中文目录" / "保险库.lmr", PASSWORD)


def test_create_save_lock_reopen_and_ciphertext_only(store):
    before = store.path.read_bytes()
    result = add(store).commit(confirmed=True)
    assert result.added == 1
    assert store.path.read_bytes() != before
    assert len(list((store.path.parent / "备份").glob("*.lmr"))) == 1
    store.lock()
    assert not store.entries and store._key is None
    with pytest.raises(ImportProblem):
        store.begin((), "test")
    reopened = VaultStore.unlock(store.path, PASSWORD)
    assert next(iter(reopened.entries.values())).record.password == SECRET
    assert reopened.revision == 1
    assert result.batch_id in reopened._state["batches"]
    for path in store.path.parent.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for marker in [SECRET.encode(), PASSWORD.encode(), "演示测试".encode(), b"vault.example"]:
                assert marker not in data


def test_wrong_password_no_overwrite_existing_and_short_password(store):
    before = store.path.read_bytes()
    with pytest.raises(ImportProblem, match="无法解锁"):
        VaultStore.unlock(store.path, "wrong-password")
    with pytest.raises(ImportProblem, match="创建失败"):
        VaultStore.create(store.path, "ANOTHER_DEMO_PASSWORD")
    with pytest.raises(ImportProblem, match="至少 12"):
        VaultStore.create(store.path.parent / "短密码.lmr", "short")
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("offset", [0, 8, 24, 36, 83, 84, 96, -1])
def test_tamper_every_container_region(store, offset):
    data = bytearray(store.path.read_bytes())
    data[offset] ^= 1
    store.path.write_bytes(data)
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, PASSWORD)


@pytest.mark.parametrize("size", [0, 7, 84, 96, 112])
def test_truncated_file(store, size):
    store.path.write_bytes(store.path.read_bytes()[:size])
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, PASSWORD)


def test_restore_preserves_current_backup_and_monotonic_revision(store, tmp_path):
    add(store).commit(confirmed=True)
    backup = store.backup(tmp_path / "手动备份")
    add(store, "second").commit(confirmed=True)
    old = store.path.read_bytes()
    preview = store.inspect_backup(backup, PASSWORD)
    assert len(preview.state["entries"]) == 1 and len(store.entries) == 2
    with pytest.raises(ImportProblem):
        store.restore(preview)
    assert store.path.read_bytes() == old
    store.restore(preview, confirmed=True)
    assert store.revision == 3 and len(store.entries) == 1
    assert any(p.read_bytes() == old for p in (store.path.parent / "备份").glob("*.lmr"))
    assert len(VaultStore.unlock(store.path, PASSWORD).entries) == 1
    with pytest.raises(ImportProblem):
        store.restore(preview, confirmed=True)


def test_wrong_backup_password_corrupt_and_foreign_backup(store, tmp_path):
    backup = store.backup()
    old = store.path.read_bytes()
    with pytest.raises(ImportProblem):
        store.inspect_backup(backup, "wrong")
    foreign = VaultStore.create(tmp_path / "其他.lmr", PASSWORD)
    with pytest.raises(ImportProblem, match="其他保险库"):
        store.inspect_backup(foreign.path, PASSWORD)
    backup.write_bytes(b"broken")
    with pytest.raises(ImportProblem):
        store.inspect_backup(backup, PASSWORD)
    assert store.path.read_bytes() == old


@pytest.mark.parametrize("failure", ["backup", "fsync", "replace"])
def test_failure_keeps_disk_memory_and_plan_retryable(store, monkeypatch, failure):
    old = store.path.read_bytes()
    plan = add(store)
    def fail(*args, **kwargs):
        raise OSError("DEMO_SECRET_ERROR_NOT_TO_SHOW")
    with monkeypatch.context() as m:
        if failure == "backup":
            m.setattr(store, "_backup", fail)
        else:
            m.setattr(vault.os, failure, fail)
        with pytest.raises(ImportProblem) as exc:
            plan.commit(confirmed=True)
        assert "DEMO_SECRET" not in str(exc.value)
        assert not store.entries and store.revision == 0 and plan.result is None
        assert store.path.read_bytes() == old
        assert not list(store.path.parent.glob(".lmr-*.tmp"))
    plan.commit(confirmed=True)
    assert len(VaultStore.unlock(store.path, PASSWORD).entries) == 1


def test_concurrent_writer_and_file_lock(store):
    other = VaultStore.unlock(store.path, PASSWORD)
    pending = add(other, "other")
    with FileLock(str(store.path) + ".lock"):
        with pytest.raises(ImportProblem):
            add(store).commit(confirmed=True)
    add(store).commit(confirmed=True)
    with pytest.raises(ImportProblem, match="磁盘资料已变化"):
        pending.commit(confirmed=True)
    assert len(VaultStore.unlock(store.path, PASSWORD).entries) == 1


def test_lock_invalidates_pending_review_and_restore(store):
    plan = add(store)
    preview = store.inspect_backup(store.backup(), PASSWORD)
    store.lock()
    with pytest.raises(ImportProblem):
        plan.commit(confirmed=True)
    with pytest.raises(ImportProblem):
        store.restore(preview, confirmed=True)


@pytest.mark.parametrize("after_replace", [False, True])
def test_process_interruption_before_or_after_replace_is_readable(store, after_replace):
    script = '''
import os,sys
from lemme_recall.vault import VaultStore
from lemme_recall.domain import validate
import lemme_recall.vault as v
s=VaultStore.unlock(sys.argv[1], "DEMO_MASTER_ONLY_2026")
p=s.begin((validate(1,dict(name="Demo",url="https://demo.example",username="demo",password="DEMO_CRASH_SECRET")),),"test")
p.decide("add")
original=v.os.replace
def crash(a,b):
    if sys.argv[2]=='after': original(a,b)
    os._exit(73)
v.os.replace=crash
p.commit(confirmed=True)
'''
    result = subprocess.run([sys.executable, "-c", script, str(store.path), "after" if after_replace else "before"], timeout=20)
    assert result.returncode == 73
    reopened = VaultStore.unlock(store.path, PASSWORD)
    assert len(reopened.entries) == int(after_replace)
    for path in store.path.parent.rglob("*"):
        if path.is_file():
            assert b"DEMO_CRASH_SECRET" not in path.read_bytes()


def test_bad_schema_and_future_version_rejected(store):
    state = dict(store._state, schema_version=99)
    store.path.write_bytes(vault._encode(state, store._header, store._key))
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, PASSWORD)


def test_nonce_changes_and_cancel_does_not_write(store):
    first = store.path.read_bytes()
    plan = add(store)
    plan.cancel()
    assert store.path.read_bytes() == first
    add(store).commit(confirmed=True)
    second = store.path.read_bytes()
    add(store, "next").commit(confirmed=True)
    third = store.path.read_bytes()
    assert first[84:96] != second[84:96] != third[84:96]


def test_recover_when_original_is_corrupt(store, tmp_path):
    add(store).commit(confirmed=True)
    backup = store.backup()
    saved = backup.read_bytes()
    store.path.write_bytes(b"damaged original")
    recovered = VaultStore.recover(backup, PASSWORD, tmp_path / "恢复.lmr")
    assert len(recovered.entries) == 1
    assert store.path.read_bytes() == b"damaged original" and backup.read_bytes() == saved
    with pytest.raises(ImportProblem):
        VaultStore.recover(backup, PASSWORD, store.path)
    assert store.path.read_bytes() == b"damaged original"


def test_backup_changes_after_inspection_cannot_be_recovered(store, tmp_path):
    backup = store.backup()
    checked = VaultStore.unlock(backup, PASSWORD)
    backup.write_bytes(b"changed")
    with pytest.raises(ImportProblem, match="磁盘资料已变化"):
        checked.recover_to(tmp_path / "new.lmr")
    assert not (tmp_path / "new.lmr").exists()


def test_oversize_file_and_malicious_schema(store, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(vault, "MAX_FILE", 8)
        with pytest.raises(ImportProblem):
            VaultStore.unlock(store.path, PASSWORD)
    malformed = dict(store._state, vault_id=123)
    store.path.write_bytes(vault._encode(malformed, store._header, store._key))
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, PASSWORD)
