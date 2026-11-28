import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import asdict
from threading import Event
import pytest
from PySide6.QtCore import QObject, Signal, QMimeData, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox, QInputDialog

from lemme_recall.application import MemoryStore, TrashAction, EntryEdit, search_entries
from lemme_recall.domain import ImportProblem, validate
from lemme_recall.vault import VaultStore, _encode
from lemme_recall.session_ui import ClipboardGuard
from lemme_recall.ui import MainWindow, run_job, ReviewDialog
from lemme_recall.edit_ui import EditDialog
from lemme_recall.trash_ui import TrashDialog

OLD = "DEMO_MASTER_OLD_2026"
NEW = "DEMO_MASTER_NEW_2026"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def add(store, user="demo"):
    plan = store.begin((validate(1, dict(name="虚构账号", url="https://demo.example", username=user, password="DEMO_COPY_SECRET")),), "虚构来源")
    plan.decide("add")
    plan.commit(confirmed=True)
    return list(store.entries)[-1]


class FakeClipboard(QObject):
    dataChanged = Signal()
    def __init__(self):
        super().__init__()
        self.data = QMimeData()
    def mimeData(self):
        return self.data
    def setMimeData(self, data):
        self.data = data
        self.dataChanged.emit()
    def clear(self):
        self.setMimeData(QMimeData())
    def setText(self, text):
        data = QMimeData()
        data.setText(text)
        self.setMimeData(data)


def test_clipboard_only_clears_owned_latest_copy(app):
    clip, now = FakeClipboard(), [0]
    guard = ClipboardGuard(clip, clock=lambda: now[0])
    guard.copy("DEMO_FIRST")
    now[0] = 20
    guard.copy("DEMO_SECOND")
    now[0] = 30
    guard.expire()
    assert clip.mimeData().text() == "DEMO_SECOND"
    now[0] = 51
    guard.expire()
    assert not clip.mimeData().text() and guard.value is None
    for external in ("OTHER_TEXT", "DEMO_SECRET"):
        guard.copy("DEMO_SECRET")
        clip.setText(external)  # 即使文字一样，没有本次所有权标记也不清理。
        now[0] += 31
        guard.expire()
        assert clip.mimeData().text() == external
    guard.copy("DEMO_SECRET")
    guard.clear_owned()
    assert not clip.mimeData().text()


def test_trash_roundtrip_persistence_and_import_independence(tmp_path):
    store = VaultStore.create(tmp_path / "vault.lmr", OLD)
    key = add(store)
    original = store.entries[key]
    pending = EntryEdit(store, key)
    TrashAction(store, key).commit(confirmed=True)
    assert not store.entries and key in store.trash and not search_entries(store)
    with pytest.raises(ImportProblem):
        pending.commit(asdict(original.record), confirmed=True, resolve_review=True)
    second = add(store)  # 回收站条目不误判为在用重复，且不会被新导入丢弃。
    assert key in store.trash
    reopened = VaultStore.unlock(store.path, OLD)
    action = TrashAction(reopened, key, restore=True)
    assert action.conflicts().matches == (second,)
    with pytest.raises(ImportProblem):
        action.commit(confirmed=True)
    action.commit(confirmed=True, keep_independent=True)
    assert not reopened.trash and len(reopened.entries) == 2
    assert reopened.entries[key].needs_review and reopened.entries[key].record == original.record
    assert reopened.entries[key].entry_id == key
    assert len(VaultStore.unlock(store.path, OLD).entries) == 2


def test_trash_cancel_stale_and_failed_write(tmp_path, monkeypatch):
    store = VaultStore.create(tmp_path / "vault.lmr", OLD)
    key = add(store)
    original = store.path.read_bytes()
    action = TrashAction(store, key)
    with pytest.raises(ImportProblem):
        action.commit()
    with monkeypatch.context() as m:
        m.setattr(store, "_backup", lambda *a: (_ for _ in ()).throw(OSError()))
        with pytest.raises(ImportProblem):
            action.commit(confirmed=True)
    assert store.path.read_bytes() == original and key in store.entries and not store.trash
    action.commit(confirmed=True)
    stale = TrashAction(store, key, restore=True)
    add(store, "new")
    with pytest.raises(ImportProblem):
        stale.commit(confirmed=True)


def test_change_password_preserves_records_trash_and_old_backups(tmp_path):
    store = VaultStore.create(tmp_path / "vault.lmr", OLD)
    key = add(store)
    TrashAction(store, key).commit(confirmed=True)
    backup = store.backup()
    before, old_header = store.path.read_bytes(), store._header
    revision = store.revision
    pending_restore = store.inspect_backup(backup, OLD)
    store.change_password(OLD, NEW, confirmed=True)
    assert store.revision == revision + 1 and store._header != old_header
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, OLD)
    assert key in VaultStore.unlock(store.path, NEW).trash
    assert key in VaultStore.unlock(backup, OLD).trash
    assert any(p.read_bytes() == before for p in (store.path.parent / "备份").glob("*.lmr"))
    with pytest.raises(ImportProblem):
        store.restore(pending_restore, confirmed=True)
    preview = store.inspect_backup(backup, OLD)
    store.restore(preview, confirmed=True)
    assert key in VaultStore.unlock(store.path, NEW).trash
    with pytest.raises(ImportProblem):
        VaultStore.unlock(store.path, OLD)


@pytest.mark.parametrize("old,new,confirmed", [("wrong", NEW, True), (OLD, "short", True), (OLD, OLD, True), (OLD, NEW, False)])
def test_password_rejections_leave_original(tmp_path, old, new, confirmed):
    store = VaultStore.create(tmp_path / "v.lmr", OLD)
    before = store.path.read_bytes()
    with pytest.raises(ImportProblem):
        store.change_password(old, new, confirmed=confirmed)
    assert store.path.read_bytes() == before
    assert VaultStore.unlock(store.path, OLD).revision == 0


def test_password_failure_and_v1_migration(tmp_path, monkeypatch):
    store = VaultStore.create(tmp_path / "v.lmr", OLD)
    key = add(store)
    legacy = dict(store._state, schema_version=1, entries=[{k:v for k,v in e.items() if k != "deleted_at"} for e in store._state["entries"]])
    store.path.write_bytes(_encode(legacy, store._header, store._key))
    store = VaultStore.unlock(store.path, OLD)
    before, header = store.path.read_bytes(), store._header
    import lemme_recall.vault as module
    with monkeypatch.context() as m:
        m.setattr(module.os, "replace", lambda *a: (_ for _ in ()).throw(OSError()))
        with pytest.raises(ImportProblem):
            store.change_password(OLD, NEW, confirmed=True)
    assert store.path.read_bytes() == before and store._header == header
    assert key in VaultStore.unlock(store.path, OLD).entries
    TrashAction(store, key).commit(confirmed=True)
    assert store._state["schema_version"] == 2
    assert any(p.read_bytes() == before for p in (store.path.parent / "备份").glob("*.lmr"))


def test_idle_lock_closes_edit_and_clears_owned_clipboard(app, tmp_path):
    window = MainWindow()
    store = VaultStore.create(tmp_path / "v.lmr", OLD)
    key = add(store)
    window.use_vault(store)
    window.demo.setChecked(True)
    clip = FakeClipboard()
    window.clipboard_guard = ClipboardGuard(clip, window)
    window.copy_entry(key, "password")
    assert clip.mimeData().text() == "DEMO_COPY_SECRET"
    edit = EditDialog(store, key, window)
    edit.show()
    now = [0]
    window.idle_guard.clock = lambda: now[0]
    window.idle_guard.set_seconds(60)
    now[0] = 30
    window.idle_guard.touch()
    now[0] = 70
    window.idle_guard.check()
    assert not store.locked
    now[0] = 91
    window.idle_guard.check()
    assert store.locked and not edit.isVisible()
    assert edit.inputs["password"].text() == "" and edit.edit.cancelled
    assert not clip.mimeData().text() and not window.copy_password.isEnabled()
    assert window.accounts.rowCount() == 0
    window.close()


@pytest.mark.parametrize("inside_commit", [False, True])
def test_lock_during_job_hides_now_and_finishes_or_cancels_safely(app, tmp_path, monkeypatch, inside_commit):
    window = MainWindow()
    store = VaultStore.create(tmp_path / "v.lmr", OLD)
    window.use_vault(store)
    plan = store.begin((validate(1, dict(name="虚构", url="https://demo.example", username="demo", password="DEMO_ONLY")),), "测试")
    plan.decide("add")
    dialog = ReviewDialog(plan, window)
    dialog.show()
    started, proceed = Event(), Event()
    observations = []
    if inside_commit:
        original = store._backup
        def pause(*a):
            started.set()
            assert proceed.wait(3)
            return original(*a)
        monkeypatch.setattr(store, "_backup", pause)
    def save():
        if not inside_commit:
            started.set()
            assert proceed.wait(3)
        return plan.commit(confirmed=True)
    def lock_when_started():
        if not started.is_set():
            QTimer.singleShot(5, lock_when_started)
            return
        window.lock_vault()
        observations.append((window._lock_pending, not dialog.isVisible(), window.accounts.rowCount()))
        proceed.set()
    QTimer.singleShot(5, lock_when_started)
    with pytest.raises(ImportProblem, match="已锁定"):
        run_job(dialog, save)
    assert observations == [(True, True, 0)] and store.locked
    reopened = VaultStore.unlock(store.path, OLD)
    assert len(reopened.entries) == int(inside_commit)
    window.close()


def test_delete_restore_and_password_ui(app, tmp_path, monkeypatch):
    window = MainWindow()
    window.use_vault(VaultStore.create(tmp_path / "v.lmr", OLD))
    key = add(window.store)
    window.demo.setChecked(True)
    window.refresh_accounts()
    window.accounts.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    window.delete_button.click()
    assert key in window.store.trash and window.accounts.rowCount() == 0
    trash = TrashDialog(window.store, window)
    trash.rows.selectRow(0)
    trash.restore_button.click()
    assert key in window.store.entries and not window.store.trash
    answers = iter([OLD, NEW, NEW])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: (next(answers), True))
    window.change_password()
    assert window.store.locked and key in VaultStore.unlock(window.store.path, NEW).entries
    window.close()


def test_old_restore_preview_invalid_after_unlocking_new_session(tmp_path):
    path = tmp_path / "v.lmr"
    store = VaultStore.create(path, OLD)
    preview = store.inspect_backup(store.backup(), OLD)
    store.lock()
    reopened = VaultStore.unlock(path, OLD)
    with pytest.raises(ImportProblem, match="资料已变化"):
        reopened.restore(preview, confirmed=True)


def test_lock_closes_real_qt_file_picker_without_starting_import(app, tmp_path):
    window = MainWindow()
    window.use_vault(VaultStore.create(tmp_path / "v.lmr", OLD))
    imported = []
    window.load_file = imported.append
    QTimer.singleShot(20, window.lock_vault)
    window.choose_file()
    assert window.store.locked and not imported
    window.close()
