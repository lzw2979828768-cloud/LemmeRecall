"""Fictional data: persistence, safety and native UI contracts for daily tools."""
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import pytest
from PySide6.QtCore import Qt, QMimeData, QPointF
from lemme_recall.application import MemoryStore, CategoryAssignment, OrganizationEdit, set_entry_flag, order_summaries, search_entries
from lemme_recall.domain import Entry, Record, ImportProblem
from lemme_recall.vault import VaultStore, _encode
from lemme_recall.health import password_health, website_url
from lemme_recall.ui import MainWindow, MappingDialog
from lemme_recall.management_ui import HealthDialog
from lemme_recall.importers import parse_file, parse_bytes, candidates, suggested_mapping, browser_format

PASSWORD = "FICTIONAL_MASTER_ONLY"


def seed(store):
    ids = [str(uuid4()) for _ in range(3)]
    records = [Record(name="Zulu", url="https://example.invalid", username="demo-a", password="FICTIONAL_REUSED_123", tags=("工作",)),
               Record(name="Alpha", url="https://example.invalid", username="demo-b", password="FICTIONAL_REUSED_123", tags=("学习",)),
               Record(name="Beta", url="https://b.example.invalid", username="demo-c", password="password123")]
    store.apply({key: Entry(key, record, ("虚构",)) for key, record in zip(ids, records)}, store.revision, str(uuid4()))
    return ids


def test_flags_persist_without_changing_content_history_or_time(tmp_path):
    store = VaultStore.create(tmp_path / "demo.lmr", PASSWORD)
    ids = seed(store)
    original = store.entries[ids[0]]
    set_entry_flag(store, ids[0], "favorite", True, store.revision)
    set_entry_flag(store, ids[0], "pinned", True, store.revision)
    reopened = VaultStore.unlock(store.path, PASSWORD)
    entry = reopened.entries[ids[0]]
    assert entry.favorite and entry.pinned
    assert entry.history == original.history and entry.modified_at == original.modified_at
    assert reopened._state["schema_version"] == 4
    revision = store.revision
    set_entry_flag(store, ids[0], "pinned", True, revision)
    assert store.revision == revision
    with pytest.raises(ImportProblem):
        set_entry_flag(store, ids[0], "favorite", False, revision - 1)
    store.lock()
    with pytest.raises(ImportProblem):
        set_entry_flag(store, ids[0], "favorite", False, store.revision)


def test_legacy_unknown_time_and_metadata_failure_rollback(tmp_path, monkeypatch):
    from lemme_recall import vault
    store = VaultStore.create(tmp_path / "demo.lmr", PASSWORD)
    ids = seed(store)
    legacy = dict(store._state, schema_version=3,
        entries=[{k:v for k,v in entry.items() if k not in ("favorite", "pinned", "modified_at")} for entry in store._state["entries"]])
    store.path.write_bytes(_encode(legacy, store._header, store._key))
    store = VaultStore.unlock(store.path, PASSWORD)
    assert all(e.modified_at is None for e in store.entries.values())
    before = store.path.read_bytes()
    original = vault._atomic_write
    def fail(path, blob, **kwargs):
        if Path(path) == store.path:
            raise OSError("fictional failure")
        return original(path, blob, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(vault, "_atomic_write", fail)
        with pytest.raises(ImportProblem):
            set_entry_flag(store, ids[0], "favorite", True, store.revision)
    assert store.path.read_bytes() == before and not store.entries[ids[0]].favorite
    set_entry_flag(store, ids[0], "favorite", True, store.revision)
    assert store.entries[ids[0]].modified_at is None
    OrganizationEdit(store).commit("create", target="其他")
    CategoryAssignment(store, ids[:1]).commit(add=("其他",))
    assert store.entries[ids[0]].modified_at and store.entries[ids[1]].modified_at is None
    assert store.entries[ids[0]].history[-1].tags == ("工作",)


def test_sort_pinned_first_favorites_and_timezone_order():
    store = MemoryStore()
    ids = seed(store)
    set_entry_flag(store, ids[0], "pinned", True, store.revision)
    set_entry_flag(store, ids[1], "favorite", True, store.revision)
    rows = search_entries(store)
    assert [r.entry_id for r in order_summaries(rows, store.entries, "name_asc")] == [ids[0], ids[1], ids[2]]
    assert [r.entry_id for r in order_summaries(rows, store.entries, "name_desc")] == [ids[0], ids[2], ids[1]]
    assert [r.entry_id for r in order_summaries(rows, store.entries, "name_asc", True)] == [ids[1]]
    store._entries[ids[0]] = replace(store._entries[ids[0]], pinned=False, modified_at=None)
    store._entries[ids[1]] = replace(store._entries[ids[1]], modified_at="2026-12-01T12:00:00+08:00")
    store._entries[ids[2]] = replace(store._entries[ids[2]], modified_at="2026-12-01T06:00:00+00:00")
    assert [r.entry_id for r in order_summaries(rows, store.entries, "modified")] == [ids[2], ids[1], ids[0]]


def test_health_findings_do_not_expose_passwords_and_exclude_trash():
    store = MemoryStore()
    ids = seed(store)
    findings = {f.entry_id: f.reasons for f in password_health(store)}
    assert any("重复" in reason for reason in findings[ids[0]])
    assert "少于 12 个字符" in findings[ids[2]] and "常见密码模式" in findings[ids[2]]
    assert "FICTIONAL_REUSED_123" not in repr(findings)
    OrganizationEdit(store).commit("trash", ids=ids[:1])
    assert ids[0] not in {f.entry_id for f in password_health(store)}
    assert ids[1] not in {f.entry_id for f in password_health(store)}


@pytest.mark.parametrize("url", ["file:///C:/Windows", "javascript:alert(1)", "https://user:pass@example.invalid", "https://example.invalid:99999", "https://exa mple.invalid", "https://example.invalid\\file", "https://", "example.invalid"])
def test_website_rejects_nonweb_or_invalid_targets(url):
    with pytest.raises(ImportProblem):
        website_url(url)


def test_http_url_and_unicode_host():
    assert website_url("https://例子.测试/path?q=demo").scheme() == "https"
    assert website_url("http://localhost:8080/demo").port() == 8080


def test_firefox_official_export_fixture_roundtrip_and_auth_scope():
    source = parse_file(Path(__file__).parent / "fixtures/browser/firefox_official_export_fictional.csv")
    assert browser_format(source) == "Firefox"
    rows = candidates(source)
    assert len(rows) == 3 and not any(r.errors for r in rows)
    assert rows[0].record.password == ' DEMO,"PASS"\nonly '
    assert "演示范围一" in rows[0].record.notes and "演示范围二" in rows[1].record.notes
    store = MemoryStore()
    review = store.begin(rows, "Firefox 虚构样本")
    review.decide("add")
    assert review.current()[1].kind == "metadata"  # Distinct authentication realms must not silently deduplicate.
    review.decide("add")
    review.decide("add")
    review.commit(confirmed=True)
    assert len(store.entries) == 3


@pytest.mark.parametrize("notes", ["note", "notes"])
def test_chromium_columns_quote_newline_bom_unknown_column(notes):
    text = f'name,url,username,password,{notes},unknown\r\n"虚构,站点",https://example.invalid,user," pass,""word"" ","line1\nline2",ignored\r\n'
    source = parse_bytes(text.encode("utf-8-sig"), "csv")
    assert browser_format(source) == "Chrome / Edge 通用列"
    row = candidates(source)[0]
    assert not row.errors and row.record.password == ' pass,"word" '
    assert row.record.notes == "line1\nline2"


def test_ambiguous_headers_rejected_and_mapping_explained(qt_application_lifetime):
    with pytest.raises(ImportProblem):
        parse_bytes(b"name,Name\na,b", "csv")
    source = parse_file(Path(__file__).parent / "fixtures/browser/firefox_official_export_fictional.csv")
    dialog = MappingDialog(source)
    assert dialog.boxes["url"].currentData() == "url"
    assert "guid" in dialog.mapping_hint.text() and "登录范围" in dialog.mapping_hint.text()
    dialog.close()
    dialog.deleteLater()


class DropEvent:
    def __init__(self, source, position):
        self._source, self._position = source, QPointF(position)
        self.accepted = False
        self.data = QMimeData()
        self.data.setData("application/x-lemmerecall-category-assignment", b"internal-selection")
    def source(self): return self._source
    def mimeData(self): return self.data
    def position(self): return self._position
    def setDropAction(self, action): self.action = action
    def accept(self): self.accepted = True
    def ignore(self): self.accepted = False


def test_drag_handlers_add_without_replacing_and_reject_external_stale(qt_application_lifetime):
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    window.show()
    target = next(window.navigation.item(i) for i in range(window.navigation.count()) if window.navigation.item(i).text() == "学习")
    position = window.navigation.visualItemRect(target).center()
    plan = CategoryAssignment(window.store, ids[:1])
    window.accounts.drag_assignment = plan
    external = DropEvent(None, position)
    window.navigation.dropEvent(external)
    assert not external.accepted
    event = DropEvent(window.accounts, position)
    window.navigation.dragMoveEvent(event)
    assert event.accepted
    window.navigation.dropEvent(event)
    assert event.accepted and window.store.entries[ids[0]].record.tags == ("工作", "学习")
    window.navigation.dropEvent(DropEvent(window.accounts, position))  # Expired revision is rejected.
    assert not window.drop_into_category(plan, "学习")
    window.accounts.drag_assignment = None
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


def test_ui_flags_health_website_and_locked_cleanup(tmp_path, qt_application_lifetime, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    window = MainWindow()
    store = VaultStore.create(tmp_path / "demo.lmr", PASSWORD)
    ids = seed(store)
    window.use_vault(store)
    window.accounts.selectRow(window.visible_ids.index(ids[0]))
    window.toggle_entry_flag("favorite")
    assert store.entries[ids[0]].favorite and window.favorite_button.text() == "取消收藏"
    window.favorites_only.setChecked(True)
    assert window.visible_ids == [ids[0]]
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    window.open_website()
    assert opened == ["https://example.invalid"]
    dialog = HealthDialog(window)
    assert dialog.rows.rowCount() == 3
    dialog.show()
    window.lock_vault()
    assert not dialog.isVisible() and dialog.rows.rowCount() == 0
    window.open_website()
    assert len(opened) == 1 and not window.health_button.isEnabled()
    dialog.deleteLater()
    window.close()
    window.deleteLater()


def test_shortcuts_do_not_copy_from_modal_dialog(qt_application_lifetime, monkeypatch):
    from PySide6.QtWidgets import QApplication
    window = MainWindow()
    seed(window.store)
    window.refresh_accounts()
    copied = []
    window.copy_password.clicked.disconnect()
    window.copy_password.clicked.connect(lambda: copied.append(True))
    shortcut = next(s for s in window.shortcuts if s.key().toString() == "Ctrl+Shift+P")
    with monkeypatch.context() as m:
        m.setattr(QApplication, "activeModalWidget", lambda: object())
        shortcut.activated.emit()
    assert not copied
    shortcut.activated.emit()
    assert copied == [True]
    window.store = MemoryStore()
    window.close()
    window.deleteLater()



def test_encrypted_export_restore_preserve_management_metadata(tmp_path):
    store = VaultStore.create(tmp_path / "source.lmr", PASSWORD)
    ids = seed(store)
    set_entry_flag(store, ids[0], "favorite", True, store.revision)
    set_entry_flag(store, ids[0], "pinned", True, store.revision)
    snapshot = dict(store.entries)
    backup = store.backup(tmp_path / "manual")
    target = tmp_path / "migration.lmr"
    store.export_encrypted(target)
    assert dict(VaultStore.unlock(target, PASSWORD).entries) == snapshot
    set_entry_flag(store, ids[0], "favorite", False, store.revision)
    store.restore(store.inspect_backup(backup, PASSWORD), confirmed=True)
    assert dict(store.entries) == snapshot


@pytest.mark.parametrize("field,value", [("favorite", 1), ("pinned", "true"), ("modified_at", "2026-12-01"), ("modified_at", "bad")])
def test_invalid_metadata_rejected(tmp_path, field, value):
    from lemme_recall.vault import _validate_state
    store = VaultStore.create(tmp_path / "demo.lmr", PASSWORD)
    seed(store)
    state = dict(store._state, entries=[dict(e) for e in store._state["entries"]])
    state["entries"][0][field] = value
    with pytest.raises(ValueError):
        _validate_state(state)


def test_context_menu_rename_and_confirmed_delete(qt_application_lifetime, monkeypatch):
    from lemme_recall.appearance import RoundedMenu
    import lemme_recall.management_ui as management
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    window.show()
    item = next(window.navigation.item(i) for i in range(window.navigation.count()) if window.navigation.item(i).text() == "工作")
    position = window.navigation.visualItemRect(item).center()
    calls = []
    monkeypatch.setattr(window, "management_dialog", lambda *args: calls.append(args))
    monkeypatch.setattr(RoundedMenu, "exec", lambda menu, pos: menu.actions()[0])
    window.category_menu(position)
    assert calls == [("RenameCategoryDialog", "工作")]
    monkeypatch.setattr(RoundedMenu, "exec", lambda menu, pos: menu.actions()[1])
    monkeypatch.setattr(management, "confirmed", lambda *args: False)
    window.category_menu(position)
    assert "工作" in window.store.categories
    monkeypatch.setattr(management, "confirmed", lambda *args: True)
    window.category_menu(position)
    assert "工作" not in window.store.categories and len(window.store.entries) == 3
    assert window.store.entries[ids[0]].history[-1].tags == ("工作",)
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


def test_health_edit_refreshes_results(qt_application_lifetime, monkeypatch):
    window = MainWindow()
    ids = seed(window.store)
    window.refresh_accounts()
    dialog = HealthDialog(window)
    dialog.rows.selectRow(dialog.ids.index(ids[2]))
    def edit(entry_id):
        old = window.store.entries[entry_id]
        draft = dict(window.store.entries)
        draft[entry_id] = replace(old, record=replace(old.record, password="FICTIONAL_Changed_Unique_42!"))
        window.store.apply(draft, window.store.revision, str(uuid4()))
    monkeypatch.setattr(window, "edit_entry", edit)
    dialog.edit_selected()
    assert ids[2] not in dialog.ids and dialog.rows.rowCount() == 2
    assert dialog.rows.currentRow() == -1
    dialog.deleteLater()
    window.store = MemoryStore()
    window.close()
    window.deleteLater()


def test_chrome_common_fixture():
    source = parse_file(Path(__file__).parent / "fixtures/browser/chrome_edge_common_fictional.csv")
    row = candidates(source)[0]
    assert row.record.username == "fictional@example.invalid"
    assert row.record.password == "FICTIONAL_ONLY_PASSWORD"


def test_sort_preference_persists_and_invalid_value_is_ignored(tmp_path):
    from lemme_recall.preferences import Preferences
    prefs = Preferences(tmp_path / "prefs.json")
    prefs.update(sort_order="modified")
    assert Preferences(prefs.path).values["sort_order"] == "modified"
    prefs.update(sort_order="not-supported")
    assert prefs.values["sort_order"] == "modified"
