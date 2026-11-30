"""Explicit plaintext exports; JSON preserves null passwords and arbitrary tags."""
import csv
import io
import json
from dataclasses import asdict
from .domain import FIELDS, ImportProblem
from .importers import MAX_BYTES, MAX_ROWS, parse_bytes, candidates
from .vault import _atomic_write, VaultStore


def export_plain(store, path, kind, *, confirmed=False, expected_revision=None):
    if not confirmed:
        raise ImportProblem("请确认导出文件包含明文密码")
    if isinstance(store, VaultStore):
        with store._mutex:
            return _export(store, path, kind, expected_revision)
    return _export(store, path, kind, expected_revision)


def _export(store, path, kind, revision):
    if getattr(store, "locked", False) or revision != store.revision:
        raise ImportProblem("资料已变化或已锁定，请重新核对导出范围")
    if isinstance(store, VaultStore):
        store._disk()
    entries = [asdict(e.record) for e in store.entries.values()]
    if len(entries) > MAX_ROWS:
        raise ImportProblem("超过明文导出上限，请使用加密迁移")
    if kind == "json":
        data = json.dumps(dict(format_version=1, entries=entries), ensure_ascii=False, indent=2).encode("utf-8")
    elif kind == "csv":
        if any(";" in tag for e in entries for tag in e["tags"]):
            raise ImportProblem("分类名称包含分号，请使用 JSON 保留完整分类")
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for entry in entries:
            writer.writerow(dict(entry, tags=";".join(entry["tags"])))
        data = stream.getvalue().encode("utf-8-sig")
    else:
        raise ImportProblem("不支持的导出格式")
    if len(data) > MAX_BYTES:
        raise ImportProblem("超过明文导出上限，请使用加密迁移")
    # Ensure files produced here are accepted by our own bounded import pipeline.
    if any(r.errors for r in candidates(parse_bytes(data, kind))):
        raise ImportProblem("部分字段无法无损导出，请使用加密迁移")
    try:
        if isinstance(store, VaultStore):
            with store._state_gate:
                store._check()
            _atomic_write(path, data, create=True)
        else:
            _atomic_write(path, data, create=True)
    except OSError:
        raise ImportProblem("导出失败：目标已存在或不可写；未覆盖已有文件") from None
