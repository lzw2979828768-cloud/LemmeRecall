from dataclasses import asdict

import pytest

from lemme_recall.application import EntryEdit, MemoryStore, search_entries, source_labels
from lemme_recall.domain import ImportProblem, validate
from lemme_recall.vault import VaultStore


def seed(store, name="演示学习", username="demo", password="DEMO_SECRET_SEARCH", source="来源 A", **extra):
    values = dict(name=name, url="https://study.example", username=username, password=password,
                  notes="PRIVATE_NOTES", tags=["PRIVATE_TAG"])
    values.update(extra)
    review = store.begin((validate(1, values),), source)
    review.decide("add")
    review.commit(confirmed=True)
    return list(store.entries)[-1]


def test_search_filters_do_not_search_or_return_secrets():
    store = MemoryStore()
    first = seed(store)
    second = seed(store, name="待补充", username="", source="来源 B")
    assert [e.entry_id for e in search_entries(store, "STUDY")] == [first, second]
    assert [e.entry_id for e in search_entries(store, "  DEMO ")] == [first]
    assert [e.entry_id for e in search_entries(store, "演示", "来源 A", False)] == [first]
    assert [e.entry_id for e in search_entries(store, source="来源 B", needs_review=True)] == [second]
    assert not search_entries(store, source="来源 A", needs_review=True)
    for text in ["DEMO_SECRET_SEARCH", "PRIVATE_NOTES", "PRIVATE_TAG", "不存在"]:
        assert not search_entries(store, text)
    summaries = search_entries(store)
    assert "DEMO_SECRET_SEARCH" not in repr(summaries)
    assert not hasattr(summaries[0], "password")
    assert source_labels(store.entries[first]) == ("来源 A",)


def test_resolve_incomplete_preserves_identity_source_and_history():
    store = MemoryStore()
    entry_id = seed(store, username="", password=None)
    old = store.entries[entry_id]
    edit = EntryEdit(store, entry_id)
    values = asdict(old.record)
    with pytest.raises(ImportProblem, match="不完整"):
        edit.commit(values, confirmed=True, resolve_review=True)
    values.update(username="filled", password=" DEMO_FILLED ")
    record, assessment, changes = edit.preview(values)
    assert assessment.kind == "new" and set(changes) == {"username", "password"}
    assert store.entries[entry_id] == old
    assert edit.commit(values, confirmed=True, resolve_review=True)
    updated = store.entries[entry_id]
    assert len(store.entries) == 1 and updated.entry_id == old.entry_id
    assert not updated.needs_review and updated.sources == old.sources
    assert updated.history == (old.record,)
    assert updated.record.password == " DEMO_FILLED "


@pytest.mark.parametrize("password,kind", [("DEMO_SECRET_SEARCH", "duplicate"), ("DEMO_CHANGED", "conflict")])
def test_edit_conflict_requires_independent_confirmation_and_never_updates_other(password, kind):
    store = MemoryStore()
    first = seed(store)
    second = seed(store, username="other")
    other_original = store.entries[first]
    edit = EntryEdit(store, second)
    values = asdict(other_original.record)
    values["password"] = password
    assert edit.preview(values)[1].kind == kind
    with pytest.raises(ImportProblem, match="独立账号"):
        edit.commit(values, confirmed=True, resolve_review=True)
    edit.commit(values, confirmed=True, resolve_review=True, keep_independent=True)
    assert store.entries[first] == other_original and len(store.entries) == 2
    assert store.entries[second].record.password == password


def test_edit_metadata_conflict_and_validation():
    store = MemoryStore()
    seed(store)
    second = seed(store, username="other")
    edit = EntryEdit(store, second)
    values = asdict(store.entries[second].record)
    values.update(username="demo", notes="different")
    assert edit.preview(values)[1].kind == "metadata"
    with pytest.raises(ImportProblem):
        edit.preview(dict(values, name="", url=""))
    with pytest.raises(ImportProblem):
        edit.commit(values)


def test_cancel_stale_and_noop():
    store = MemoryStore()
    key = seed(store)
    old = store.entries[key]
    cancelled = EntryEdit(store, key)
    cancelled.preview(dict(asdict(old.record), name="preview only"))
    cancelled.cancel()
    with pytest.raises(ImportProblem):
        cancelled.commit(asdict(old.record), confirmed=True)
    assert store.entries[key] == old
    noop = EntryEdit(store, key)
    revision = store.revision
    assert not noop.commit(asdict(old.record), confirmed=True, resolve_review=True)
    assert store.revision == revision and not store.entries[key].history
    stale = EntryEdit(store, key)
    seed(store, username="new")
    with pytest.raises(ImportProblem, match="资料已变化"):
        stale.commit(asdict(old.record), confirmed=True, resolve_review=True)


def test_edit_persistence_backup_failure_retry_and_lock(tmp_path, monkeypatch):
    password = "DEMO_MASTER_EDIT_2026"
    store = VaultStore.create(tmp_path / "保险库.lmr", password)
    key = seed(store, username="", password=None)
    old, blob = store.entries[key], store.path.read_bytes()
    edit = EntryEdit(store, key)
    values = dict(asdict(old.record), username="finished", password=" DEMO_SAVE ", notes="更改备注\n下一行")
    def fail(*a):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(store, "_backup", fail)
        with pytest.raises(ImportProblem):
            edit.commit(values, confirmed=True, resolve_review=True)
    assert store.path.read_bytes() == blob and store.entries[key] == old and not edit.saved
    edit.commit(values, confirmed=True, resolve_review=True)
    assert any(p.read_bytes() == blob for p in (store.path.parent / "备份").glob("*.lmr"))
    reopened = VaultStore.unlock(store.path, password)
    assert reopened.entries[key].record.password == " DEMO_SAVE "
    assert reopened.entries[key].record.notes == "更改备注\n下一行"
    assert not reopened.entries[key].needs_review
    assert reopened.entries[key].history[-1] == old.record
    pending = EntryEdit(reopened, key)
    reopened.lock()
    assert not search_entries(reopened)
    with pytest.raises(ImportProblem):
        pending.commit(values, confirmed=True, resolve_review=True)


def test_status_only_update_does_not_add_duplicate_history():
    store = MemoryStore()
    key = seed(store)
    old = store.entries[key]
    EntryEdit(store, key).commit(asdict(old.record), confirmed=True, resolve_review=False)
    assert store.entries[key].needs_review and not store.entries[key].history
    EntryEdit(store, key).commit(asdict(old.record), confirmed=True, resolve_review=True)
    assert not store.entries[key].needs_review and not store.entries[key].history
