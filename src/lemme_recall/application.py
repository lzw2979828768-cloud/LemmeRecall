"""逐行核对草稿；通过存储接口提交后才发布结果。"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import MappingProxyType
from uuid import uuid4

from .domain import Candidate, Entry, ImportProblem, assess, validate, FIELDS


def source_labels(entry):
    """兼容既有来源字符串，不将批次、序号或时间当作来源分类。"""
    return tuple(dict.fromkeys(s.partition(" · 记录 ")[0] for s in entry.sources))


@dataclass(frozen=True)
class EntrySummary:
    entry_id: str
    name: str
    url: str
    username: str
    password_status: str
    needs_review: bool
    sources: tuple[str, ...]


def search_entries(store, query="", source=None, needs_review=None):
    """只检索名称、网址和用户名，返回不携带秘密的摘要。"""
    if getattr(store, "locked", False):
        return ()
    needle = query.strip().casefold()
    result = []
    for entry in store.entries.values():
        r = entry.record
        if needle and not any(needle in value.casefold() for value in (r.name, r.url, r.username)):
            continue
        if source is not None and source not in source_labels(entry):
            continue
        if needs_review is not None and entry.needs_review != needs_review:
            continue
        result.append(EntrySummary(entry.entry_id, r.name, r.url, r.username, r.password_status,
                                   entry.needs_review, source_labels(entry)))
    return tuple(result)


def incomplete(record):
    return not record.url.strip() or not record.username.strip() or record.password in (None, "")


class EntryEdit:
    """绑定开始编辑时的修订号；所有决定均只修改所选条目。"""
    def __init__(self, store, entry_id):
        if getattr(store, "locked", False) or entry_id not in store.entries:
            raise ImportProblem("账号不可用，请重新解锁或选择")
        self.store, self.entry_id = store, entry_id
        self.base_revision = store.revision
        self.original = store.entries[entry_id]
        self.cancelled = False
        self.saved = False
        self.batch_id = str(uuid4())

    def _active(self):
        if self.cancelled or self.saved:
            raise ImportProblem("编辑已结束，请重新打开账号")
        if getattr(self.store, "locked", False) or self.store.revision != self.base_revision:
            raise ImportProblem("资料已变化或保险库已锁定，请重新打开账号核对")

    def preview(self, values):
        self._active()
        candidate = validate(1, values)
        if candidate.errors:
            raise ImportProblem("；".join(candidate.errors))
        others = {k: e for k, e in self.store.entries.items() if k != self.entry_id}
        assessment = assess(candidate, others)
        changes = tuple(k for k in FIELDS if getattr(candidate.record, k) != getattr(self.original.record, k))
        return candidate.record, assessment, changes

    def commit(self, values, *, confirmed=False, resolve_review=False, keep_independent=False):
        record, assessment, _ = self.preview(values)
        if not confirmed:
            raise ImportProblem("请先核对字段差异并确认保存")
        if assessment.matches and not keep_independent:
            raise ImportProblem("与其他账号重复或冲突，请明确确认作为独立账号保留")
        if resolve_review and incomplete(record):
            raise ImportProblem("网址、用户名或密码仍不完整，不能标记为已核对")
        pending = incomplete(record) or not resolve_review
        old = self.original
        if record == old.record and pending == old.needs_review:
            self.saved = True
            return False
        # 来源记录保留；单纯调整核对状态不重复保存相同内容历史。
        entry = replace(old, record=record, needs_review=pending,
                        history=old.history + ((old.record,) if record != old.record else ()))
        draft = dict(self.store.entries)
        draft[self.entry_id] = entry
        self.store.apply(draft, self.base_revision, self.batch_id)
        self.saved = True
        return True

    def cancel(self):
        self.cancelled = True
        self.original = None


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


TRASH_LIMIT = 30


def trim_trash(entries):
    """按删除时间保留最近 30 条；连同淘汰条目的历史一起移除。"""
    deleted = [(datetime.fromisoformat(e.deleted_at), i, key)
               for i, (key, e) in enumerate(entries.items()) if e.deleted_at is not None]
    keep = {key for _, _, key in sorted(deleted, reverse=True)[:TRASH_LIMIT]}
    return {key: e for key, e in entries.items() if e.deleted_at is None or key in keep}


def stamp_changes(old, entries):
    now = datetime.now(timezone.utc).isoformat()
    return {key: replace(entry, modified_at=now) if key not in old or entry.record != old[key].record else entry
            for key, entry in entries.items()}


def set_entry_flag(store, entry_id, field, value, revision):
    if field not in ("favorite", "pinned") or type(value) is not bool:
        raise ImportProblem("不支持的账号标记")
    if getattr(store, "locked", False) or store.revision != revision or entry_id not in store.entries:
        raise ImportProblem("账号已变化或保险库已锁定，请重新选择")
    old = store.entries[entry_id]
    if getattr(old, field) == value:
        return
    draft = dict(store.entries)
    draft[entry_id] = replace(old, **{field: value})
    store.apply(draft, revision, str(uuid4()))


def order_summaries(rows, entries, mode="name_asc", favorites_only=False):
    rows = [r for r in rows if not favorites_only or entries[r.entry_id].favorite]
    if mode == "modified":
        rows.sort(key=lambda r: (entries[r.entry_id].modified_at is not None,
            datetime.fromisoformat(entries[r.entry_id].modified_at).timestamp() if entries[r.entry_id].modified_at else float("-inf"), r.entry_id), reverse=True)
    else:
        rows.sort(key=lambda r: ((r.name or r.url).casefold(), r.entry_id), reverse=mode == "name_desc")
    rows.sort(key=lambda r: not entries[r.entry_id].pinned)
    return rows


class MemoryStore:
    def __init__(self):
        self._entries = {}
        self._categories = ()
        self.revision = 0

    @property
    def categories(self):
        return tuple(sorted(set(self._categories) | {t for e in self.entries.values() for t in e.record.tags if t}))

    @property
    def entries(self):
        return MappingProxyType({k: e for k, e in self._entries.items() if e.deleted_at is None})

    @property
    def trash(self):
        return MappingProxyType({k: e for k, e in self._entries.items() if e.deleted_at is not None})

    def begin(self, rows: tuple[Candidate, ...], source: str):
        return Review(self, rows, source)

    def apply(self, entries, expected_revision, batch_id, *, categories=None):
        if self.revision != expected_revision:
            raise ImportProblem("资料已变化，请重新核对")
        self._entries = trim_trash(stamp_changes(self._entries, {**self.trash, **entries}))
        if categories is not None:
            self._categories = tuple(categories)
        self.revision += 1


class TrashAction:
    """删除和恢复均绑定原修订；不自动覆盖身份相同的其他账号。"""
    def __init__(self, store, entry_id, *, restore=False):
        self.store, self.entry_id, self.restore = store, entry_id, restore
        self.revision = store.revision
        self.done = False
        self._check()

    def _check(self):
        if self.done or getattr(self.store, "locked", False) or self.store.revision != self.revision:
            raise ImportProblem("操作已过期或保险库已锁定，请重新核对")
        entries = self.store.trash if self.restore else self.store.entries
        if self.entry_id not in entries:
            raise ImportProblem("账号已变化，请重新选择")
        return entries[self.entry_id]

    def conflicts(self):
        entry = self._check()
        return assess(Candidate(1, entry.record), dict(self.store.entries)) if self.restore else None

    def commit(self, *, confirmed=False, keep_independent=False):
        old = self._check()
        if not confirmed:
            raise ImportProblem("请先确认删除或恢复")
        assessment = self.conflicts()
        if assessment and assessment.matches and not keep_independent:
            raise ImportProblem("恢复账号与当前账号重复或冲突，请明确确认独立保留")
        draft = dict(self.store.entries)
        draft[self.entry_id] = replace(old, deleted_at=None if self.restore else datetime.now(timezone.utc).isoformat(),
            needs_review=(old.needs_review or bool(assessment and assessment.matches)) if self.restore else old.needs_review)
        self.store.apply(draft, self.revision, str(uuid4()))
        self.done = True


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


class OrganizationEdit:
    """One revision-bound transaction for category and batch operations."""
    def __init__(self, store):
        self.store = store
        self.revision = store.revision

    def commit(self, action, *, name="", target="", ids=()):
        store = self.store
        if getattr(store, "locked", False) or store.revision != self.revision:
            raise ImportProblem("资料已变化或保险库已锁定，请重新核对")
        categories = set(store.categories)
        draft = dict(store.entries)
        target = target.strip()
        if action in ("create", "rename"):
            if not target or len(target) > 80 or any(c in target for c in "\n\r\x00"):
                raise ImportProblem("分类名称需为 1–80 个字符，不能包含换行")
            if target in categories or target in ("全部账号", "默认分组"):
                raise ImportProblem("分类名称已存在或为系统保留名称")
        if action in ("rename", "remove") and name not in categories:
            raise ImportProblem("分类已变化，请重新选择")
        if action in ("move", "trash"):
            ids = set(ids)
            if not ids or not ids <= draft.keys():
                raise ImportProblem("请重新选择需要处理的账号")
            if action == "move" and target and target not in categories:
                raise ImportProblem("目标分类不存在")
        elif action in ("rename", "remove"):
            ids = {k for k, e in draft.items() if name in e.record.tags}
        elif action != "create":
            raise ImportProblem("不支持的分类操作")
        for key in ids:
            old = draft[key]
            if action == "trash":
                draft[key] = replace(old, deleted_at=datetime.now(timezone.utc).isoformat())
            else:
                tags = ((target,) if target else ()) if action == "move" else tuple(
                    target if t == name else t for t in old.record.tags if t != name or action == "rename")
                record = replace(old.record, tags=tuple(dict.fromkeys(tags)))
                if record != old.record:
                    draft[key] = replace(old, record=record, history=old.history + (old.record,))
        if action in ("rename", "remove"):
            categories.remove(name)
        if action in ("create", "rename"):
            categories.add(target)
        store.apply(draft, self.revision, str(uuid4()), categories=sorted(categories))


class CategoryAssignment:
    """Apply only explicitly changed memberships, preserving mixed selections."""
    def __init__(self, store, ids):
        self.store, self.ids = store, tuple(dict.fromkeys(ids))
        self.revision = store.revision

    def commit(self, *, add=(), remove=()):
        store = self.store
        if getattr(store, "locked", False) or store.revision != self.revision:
            raise ImportProblem("资料已变化或保险库已锁定，请重新选择账号")
        if not self.ids or any(key not in store.entries for key in self.ids):
            raise ImportProblem("账号已变化，请重新选择")
        add, remove = set(add), set(remove)
        if add & remove or not (add | remove) <= set(store.categories):
            raise ImportProblem("分类已变化，请重新打开分类面板")
        draft = dict(store.entries)
        changed = False
        for key in self.ids:
            old = draft[key]
            tags = tuple(t for t in old.record.tags if t not in remove)
            tags += tuple(sorted(add - set(tags)))
            if tags != old.record.tags:
                draft[key] = replace(old, record=replace(old.record, tags=tags), history=old.history + (old.record,))
                changed = True
        if changed:
            store.apply(draft, self.revision, str(uuid4()), categories=store.categories)
        return changed
