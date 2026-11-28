import json
from pathlib import Path

import pytest

from lemme_recall.application import MemoryStore
from lemme_recall.domain import ImportProblem, validate
from lemme_recall.importers import MAX_BYTES, candidates, parse_bytes, parse_file


def row(index=1, **changes):
    values = dict(name="演示社区", url="https://study.example/login", username="demo", password="DEMO_OLD", notes="", tags=[])
    values.update(changes)
    return validate(index, values)


def test_batch_conflicts_counts_and_reimport():
    store = MemoryStore()
    rows = (row(), row(2), row(3, password="DEMO_NEW"), row(4, username="second"), row(5, name="", url=""))
    plan = store.begin(rows, "虚构测试")
    assert plan.current()[1].kind == "new"
    plan.decide("add")
    assert not store.entries  # 草稿不提前写入。
    assert plan.current()[1].kind == "duplicate"
    plan.decide("skip")
    assert plan.current()[1].kind == "conflict"
    target = plan.current()[1].matches[0]
    plan.decide("update", target)
    plan.decide("add")
    assert plan.current()[1].kind == "invalid"
    plan.decide("exclude")
    result = plan.commit(confirmed=True)
    assert (result.total, result.added, result.updated, result.skipped, result.excluded, result.changed_entries) == (5, 2, 1, 1, 1, 2)
    assert len(store.entries) == 2
    assert store.entries[target].history[0].password == "DEMO_OLD"
    assert plan.commit(confirmed=True) is result
    assert store.revision == 1
    again = store.begin((row(password="DEMO_NEW"),), "再次导入")
    assert again.current()[1].kind == "duplicate"


def test_cancel_unresolved_and_stale_preview_do_not_change_store():
    store = MemoryStore()
    cancelled = store.begin((row(),), "测试")
    cancelled.decide("add")
    cancelled.cancel()
    with pytest.raises(ImportProblem):
        cancelled.commit(confirmed=True)
    assert not store.entries
    stale = store.begin((row(),), "旧预览")
    fresh = store.begin((row(),), "新预览")
    with pytest.raises(ImportProblem):
        fresh.commit(confirmed=True)
    fresh.decide("add")
    with pytest.raises(ImportProblem):
        fresh.commit()
    assert not store.entries
    fresh.commit(confirmed=True)
    with pytest.raises(ImportProblem, match="资料已变化"):
        stale.decide("add")
    assert len(store.entries) == 1


@pytest.mark.parametrize("changes,kind", [
    ({"notes": "备注变化"}, "metadata"), ({"tags": ["学习"]}, "metadata"),
    ({"password": " DEMO_OLD "}, "conflict"), ({"username": "Demo"}, "new"),
    ({"url": "https://sub.study.example/login"}, "new"),
    ({"url": "https://study.example/other"}, "new"),
    ({"url": "https://study.example/login?q=1"}, "new"),
    ({"username": ""}, "incomplete"), ({"password": None}, "incomplete"),
    ({"password": ""}, "incomplete"), ({"url": ""}, "incomplete"),
])
def test_comparison_rules(changes, kind):
    store = MemoryStore()
    seed = store.begin((row(),), "原记录")
    seed.decide("add")
    seed.commit(confirmed=True)
    plan = store.begin((row(**changes),), "新记录")
    assert plan.current()[1].kind == kind
    plan.decide("skip")
    plan.commit(confirmed=True)
    assert next(iter(store.entries.values())).record.password == "DEMO_OLD"


def test_multiple_targets_require_explicit_target():
    store = MemoryStore()
    plan = store.begin((row(), row(2, password="DEMO_OTHER"), row(3, password="DEMO_THIRD")), "测试")
    plan.decide("add")
    plan.decide("add")
    assert len(plan.current()[1].matches) == 2
    with pytest.raises(ImportProblem):
        plan.decide("update", "unknown")
    assert plan.position == 2
    plan.decide("update", plan.current()[1].matches[1])
    plan.commit(confirmed=True)
    assert sorted(e.record.password for e in store.entries.values()) == ["DEMO_OLD", "DEMO_THIRD"]


def test_csv_bom_mapping_multiline_unicode_and_password_spaces():
    data = '\ufeff标题,地址,账号,口令,备注,分类,未知\r\n演示,https://demo.example,用户," DEMO,秘密 ","第一行\n第二行",学习|工具,不导入\r\n'
    source = parse_bytes(data.encode(), "csv")
    mapping = dict(zip(("name", "url", "username", "password", "notes", "tags"), source.headers))
    record = candidates(source, mapping, "|")[0].record
    assert record.password == " DEMO,秘密 "
    assert record.notes == "第一行\n第二行"
    assert record.tags == ("学习", "工具")
    assert record.username == "用户"
    assert "DEMO" not in repr(record)
    assert "DEMO" not in repr(source)


@pytest.mark.parametrize("payload", [
    b'{}', b'{"format_version":true,"entries":[]}', b'{"format_version":2,"entries":[]}',
    b'{"format_version":1,"entries":[],"entries":[]}',
    b'{"format_version":1,"entries":[{"name":"a","name":"b"}]}',
    b'{"format_version":1,"entries":NaN}', b'[' * 33 + b']' * 33,
    b'{broken DEMO_SECRET}', b'\xff', b'\x00',
])
def test_reject_malformed_json_without_echoing_secret(payload):
    with pytest.raises(ImportProblem) as exc:
        parse_bytes(payload, "json")
    assert "DEMO_SECRET" not in str(exc.value)


def test_limits_and_invalid_csv_and_mapping():
    with pytest.raises(ImportProblem):
        parse_bytes(b"x" * (MAX_BYTES + 1), "csv")
    for data in [b"name,name\na,b", b"name,password\na", b'name,password\na,"unterminated', b"name\n" + b"a\n" * 5001]:
        with pytest.raises(ImportProblem):
            parse_bytes(data, "csv")
    source = parse_bytes(b"name,password\na,b", "csv")
    with pytest.raises(ImportProblem):
        candidates(source, {"name": "name", "password": "name"})
    with pytest.raises(ImportProblem):
        candidates(source, {"password": "password"})


def test_json_types_missing_vs_empty_and_unknown_fields():
    obj = {"format_version": 1, "entries": [
        {"name": "演示", "unknown": "忽略"}, {"name": "演示", "password": ""},
        {"name": "演示", "password": 123}, {"name": "演示", "tags": "错误"}, "错误记录"]}
    rows = candidates(parse_bytes(json.dumps(obj).encode(), "json"))
    assert rows[0].record.password is None
    assert rows[1].record.password == ""
    assert all(r.errors for r in rows[2:])


def test_shipped_samples():
    root = Path(__file__).resolve().parents[1] / "示例" / "导入样本"
    store = MemoryStore()
    base = store.begin(candidates(parse_file(root / "01_基础账号_虚构.csv")), "基础样本")
    while not base.ready:
        base.decide("add")
    base.commit(confirmed=True)
    plan = store.begin(candidates(parse_file(root / "02_重复与冲突_虚构.json")), "冲突样本")
    kinds = []
    while not plan.ready:
        _, a = plan.current()
        kinds.append(a.kind)
        action = {"duplicate": "skip", "conflict": "update", "metadata": "skip", "invalid": "exclude"}.get(a.kind, "add")
        plan.decide(action, a.matches[0] if a.matches else None)
    result = plan.commit(confirmed=True)
    assert kinds == ["duplicate", "conflict", "new", "incomplete", "invalid", "metadata", "new", "duplicate"]
    assert (result.added, result.updated, result.skipped, result.excluded, len(store.entries)) == (3, 1, 3, 1, 5)
