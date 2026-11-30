"""Fictional data only: persistence, generator, per-entry history and OS lock."""
from dataclasses import asdict
import json
import pytest
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox

from lemme_recall.application import EntryEdit, MemoryStore
from lemme_recall.domain import ImportProblem, validate
from lemme_recall.generator_ui import GeneratorDialog, generate_password, GROUPS
from lemme_recall.history_ui import HistoryDialog
from lemme_recall.preferences import Preferences
from lemme_recall.system_lock import SystemLockMonitor
from lemme_recall.ui import MainWindow, ManualDialog
from lemme_recall.vault import VaultStore


def seed(store, username="demo"):
    review = store.begin((validate(1, dict(name="虚构账号", url="https://demo.example", username=username,
        password="FICTIONAL_OLD", notes="旧备注", tags=["学习"])),), "虚构测试")
    review.decide("add")
    review.commit(confirmed=True)
    return list(store.entries)[-1]


def change(store, key):
    edit = EntryEdit(store, key)
    edit.commit(dict(asdict(edit.original.record), password="FICTIONAL_NEW", notes="新备注"),
                confirmed=True, resolve_review=True)


def test_preferences_roundtrip_allowlist_and_atomic_failure(tmp_path, monkeypatch):
    path = tmp_path / "preferences.json"
    prefs = Preferences(path)
    prefs.update(idle_seconds=900, reduce_motion=True, window_size=[1100, 750],
                 splitter_sizes=[320, 500], password="FICTIONAL_NOT_TO_SAVE")
    assert Preferences(path).values == prefs.values
    assert "password" not in json.loads(path.read_text())
    previous = path.read_bytes()
    def fail(*args):
        raise OSError("simulated failure")
    monkeypatch.setattr("lemme_recall.preferences.os.replace", fail)
    with pytest.raises(ImportProblem):
        prefs.update(idle_seconds=60)
    assert path.read_bytes() == previous
    assert prefs.values["idle_seconds"] == 900
    assert not list(tmp_path.glob("*.tmp"))


def test_invalid_preferences_preserve_file(tmp_path):
    path = tmp_path / "preferences.json"
    path.write_text("broken")
    prefs = Preferences(path)
    assert prefs.error and not prefs.values
    with pytest.raises(ImportProblem):
        prefs.update(idle_seconds=60)
    assert path.read_text() == "broken"


def test_window_preferences_survive_restart(tmp_path, qt_application_lifetime):
    path = tmp_path / "preferences.json"
    window = MainWindow(preferences=Preferences(path))
    window.idle_choice.setCurrentIndex(3)
    window.reduce_motion.setChecked(True)
    window.resize(1120, 760)
    window.close()
    reopened = MainWindow(preferences=Preferences(path))
    assert reopened.idle_guard.seconds == 900
    assert reopened.reduce_motion.isChecked()
    assert Preferences(path).values["window_size"] == [1120, 760]
    assert reopened.width() == max(reopened.minimumWidth(), min(1120, reopened.screen().availableGeometry().width()))
    reopened.close()
    from lemme_recall.appearance import set_reduced_motion
    set_reduced_motion(False)


@pytest.mark.parametrize("length", [12, 20, 128])
def test_generator_selected_classes_and_exclusion(length):
    for _ in range(12):
        password = generate_password(length)
        assert len(password) == length and not set(password) & set("Il1O0o")
        assert all(set(password) & set(pool) for pool in GROUPS.values())
    assert set(generate_password(length, ["数字"], False)) <= set(GROUPS["数字"])
    with pytest.raises(ImportProblem):
        generate_password(length, [])


def test_generator_cancel_and_apply_do_not_commit(qt_application_lifetime, monkeypatch):
    manual = ManualDialog()
    manual.inputs["password"].setText("FICTIONAL_EXISTING")
    from lemme_recall.appearance import Button
    generate = next(b for b in manual.findChildren(Button) if b.text() == "生成密码")
    monkeypatch.setattr(GeneratorDialog, "exec", lambda d: QDialog.DialogCode.Rejected)
    generate.click()
    assert manual.inputs["password"].text() == "FICTIONAL_EXISTING"
    def accept(dialog):
        dialog.preview.setText("FICTIONAL_GENERATED")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(GeneratorDialog, "exec", accept)
    manual.missing.setChecked(True)
    generate.click()
    assert manual.inputs["password"].text() == "FICTIONAL_GENERATED"
    assert not manual.missing.isChecked() and manual.row is None
    assert manual.inputs["password"].echoMode() == QLineEdit.EchoMode.Password
    generator = GeneratorDialog()
    generator.length.setText("1,2")
    assert not generator.preview.text() and not generator.use.isEnabled()
    generator.length.setText("1")
    assert not generator.preview.text() and not generator.use.isEnabled()
    generator.length.setText("32")
    assert len(generator.preview.text()) == 32
    generator.length.stepUp()
    assert len(generator.preview.text()) == 33
    for box in generator.groups.values():
        box.setChecked(False)
    assert not generator.preview.text() and not generator.use.isEnabled()
    generator.reject()
    manual.reject()


def test_history_restore_only_selected_preserves_current_and_encryption(tmp_path, qt_application_lifetime, monkeypatch):
    store = VaultStore.create(tmp_path / "fictional.lmr", "FICTIONAL_MASTER_2026")
    key = seed(store)
    other = seed(store, "other")
    original = store.entries[key]
    unchanged = store.entries[other]
    change(store, key)
    before_restore = store.entries[key].record
    dialog = HistoryDialog(store, key)
    assert "FICTIONAL" not in dialog.comparison.item(3, 1).text()
    assert dialog.comparison.item(3, 3).text() == "已变化"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.restore_version()
    assert dialog.changed
    assert store.entries[key].record == original.record
    assert store.entries[key].history[-1] == before_restore
    assert store.entries[key].entry_id == key and store.entries[other] == unchanged
    dialog.clear_sensitive()
    reopened = VaultStore.unlock(store.path, "FICTIONAL_MASTER_2026")
    assert reopened.entries[key].record == original.record
    assert b"FICTIONAL_OLD" not in store.path.read_bytes()
    assert list((tmp_path / "备份").glob("*.lmr"))
    reopened.lock()
    store.lock()


def test_history_cancel_stale_and_conflict(qt_application_lifetime, monkeypatch):
    store = MemoryStore()
    key = seed(store)
    change(store, key)
    dialog = HistoryDialog(store, key)
    revision = store.revision
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    dialog.restore_version()
    assert store.revision == revision
    other = seed(store)
    dialog.restore_version()
    assert "资料已变化" in dialog.error.text()
    dialog.reject()
    assert not dialog.versions and dialog.edit.original is None
    conflict = HistoryDialog(store, key)
    other_record = store.entries[other]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    conflict.restore_version()
    assert conflict.changed and store.entries[other] == other_record
    conflict.clear_sensitive()


def test_history_failure_keeps_original_and_can_retry(qt_application_lifetime, monkeypatch):
    store = MemoryStore()
    key = seed(store)
    change(store, key)
    old = store.entries[key]
    dialog = HistoryDialog(store, key)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    real_apply = store.apply
    def fail(*args):
        raise ImportProblem("模拟写入失败")
    monkeypatch.setattr(store, "apply", fail)
    dialog.restore_version()
    assert dialog.error.text() == "模拟写入失败"
    assert store.entries[key] == old and not dialog.changed
    monkeypatch.setattr(store, "apply", real_apply)
    dialog.restore_version()
    assert dialog.changed and store.entries[key].history[-1] == old.record
    dialog.clear_sensitive()


@pytest.mark.parametrize("message,parameter", [(0x2B1, 7), (0x2B1, 4), (0x218, 4), (0x218, 18)])
def test_system_event_locks_and_clears_new_dialogs(tmp_path, qt_application_lifetime, message, parameter):
    window = MainWindow()
    store = VaultStore.create(tmp_path / "fictional.lmr", "FICTIONAL_MASTER_2026")
    key = seed(store)
    change(store, key)
    window.use_vault(store)
    history = HistoryDialog(store, key, window)
    history.reveal.setChecked(True)
    generator = GeneratorDialog(window)
    window.clipboard_guard.copy("FICTIONAL_COPY")
    monitor = SystemLockMonitor(window)
    assert not monitor.handle_message(0x2B1, 8)  # Unlock never unlocks the vault automatically.
    assert monitor.handle_message(message, parameter)
    assert store.locked and window._locked_view
    assert not generator.preview.text() and not history.versions
    assert history.edit.original is None and history.comparison.rowCount() == 0
    assert not window.detail_fields["password"].text()
    assert not window.clipboard_guard.owns()
    window.close()


def test_history_rounded_popup_keyboard_selection_and_cleanup(qt_application_lifetime):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    store = MemoryStore()
    key = seed(store)
    change(store, key)
    edit = EntryEdit(store, key)
    edit.commit(dict(asdict(edit.original.record), notes="第三版"), confirmed=True, resolve_review=True)
    dialog = HistoryDialog(store, key)
    dialog.show()
    dialog.reveal.setChecked(True)
    dialog.choice.showPopup()
    menu = dialog.choice.popup_menu
    QTest.qWait(30)
    assert menu.grab().toImage().pixelColor(0, 0).alpha() == 0
    QTest.keyClick(menu, Qt.Key.Key_Down)
    QTest.keyClick(menu, Qt.Key.Key_Return)
    assert dialog.choice.currentData() == 0
    assert not dialog.reveal.isChecked()
    assert "FICTIONAL" not in dialog.comparison.item(3, 2).text()
    dialog.choice.showPopup()
    QTest.keyClick(menu, Qt.Key.Key_Escape)
    assert dialog.isVisible() and dialog.choice.currentData() == 0
    dialog.choice.showPopup()
    dialog.reject()
    assert not menu.isVisible() and not dialog.versions
