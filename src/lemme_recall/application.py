"""逐行核对草稿；通过存储接口提交后才发布结果。"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import MappingProxyType
from uuid import uuid4

from .domain import Candidate, Entry, ImportProblem, assess


@dataclass(frozen=True)
class Result:
    batch_id: str
    total: int
    added: int
    updated: int
    skipped: int
    excluded: int
    changed_entries: int

    def summary(self):
        return (f"共 {self.total} 条输入：新增 {self.added}，更新 {self.updated}，"
                f"跳过 {self.skipped}，未导入 {self.excluded}。实际变更 {self.changed_entries} 个条目。")


class MemoryStore:
    def __init__(self):
        self._entries = {}
        self.revision = 0

    @property
    def entries(self):
        return MappingProxyType(self._entries)

    def begin(self, rows: tuple[Candidate, ...], source: str):
        return Review(self, rows, source)

    def apply(self, entries, expected_revision, batch_id):
        if self.revision != expected_revision:
            raise ImportProblem("资料已变化，请重新核对")
        self._entries = dict(entries)
        self.revision += 1


class Review:
    def __init__(self, store, rows, source):
        self.store = store
        self.rows = tuple(rows)
        self.base_revision = store.revision
        self._draft = dict(store.entries)
        self.position = 0
        self.batch_id = str(uuid4())
        self.source = source
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.counts = dict(add=0, update=0, skip=0, exclude=0)
        self.cancelled = False
        self.result = None

    @property
    def draft(self):
        return MappingProxyType(self._draft)

    @property
    def ready(self):
        return self.position == len(self.rows)

    def _active(self):
        if self.cancelled or self.result is not None:
            raise ImportProblem("此预览已结束，请重新导入")
        if self.base_revision != self.store.revision:
            raise ImportProblem("资料已变化，请取消后重新核对")

    def current(self):
        self._active()
        if self.ready:
            raise ImportProblem("所有记录已核对")
        row = self.rows[self.position]
        return row, assess(row, self._draft)

    def decide(self, action: str, target: str | None = None):
        row, assessment = self.current()
        allowed = {"invalid": {"exclude"}, "new": {"add", "skip"},
                   "duplicate": {"skip"}, "incomplete": {"add", "skip"},
                   "conflict": {"add", "update", "skip"}, "metadata": {"add", "update", "skip"}}
        if action not in allowed[assessment.kind]:
            raise ImportProblem("当前记录不支持此操作")
        provenance = f"{self.source} · 记录 {row.index} · {self.timestamp} · 批次 {self.batch_id}"
        if action == "update":
            if target not in assessment.matches:
                raise ImportProblem("请选择明确的替换目标")
            old = self._draft[target]
            self._draft[target] = replace(old, record=row.record, sources=old.sources + (provenance,),
                                          history=old.history + (old.record,), needs_review=False)
        elif action == "add":
            entry_id = str(uuid4())
            self._draft[entry_id] = Entry(entry_id, row.record, (provenance,),
                                         needs_review=assessment.kind in ("incomplete", "conflict", "metadata"))
        self.counts[action] += 1
        self.position += 1

    def summary(self):
        changed = sum(self.store.entries.get(k) != v for k, v in self._draft.items())
        return Result(self.batch_id, len(self.rows), self.counts["add"], self.counts["update"],
                      self.counts["skip"], self.counts["exclude"], changed)

    def commit(self, *, confirmed=False):
        if self.result is not None:
            return self.result  # 同一已消费计划重复点击无副作用。
        self._active()
        if not self.ready or not confirmed:
            raise ImportProblem("请完成所有记录核对并确认汇总")
        result = self.summary()
        self.store.apply(self._draft, self.base_revision, self.batch_id)
        self.result = result
        return result

    def cancel(self):
        self.cancelled = True
        self._draft.clear()
        self.rows = ()
