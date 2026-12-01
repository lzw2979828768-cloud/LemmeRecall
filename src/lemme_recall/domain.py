"""纯数据与比较规则；不访问文件、网络或桌面界面。"""

from dataclasses import dataclass
from urllib.parse import urlsplit

FIELDS = ("name", "url", "username", "password", "notes", "tags")
LABELS = dict(zip(FIELDS, ("名称", "网址", "用户名", "密码", "备注", "标签")))


class ImportProblem(ValueError):
    """只携带可直接展示的安全消息，不包含输入值。"""


@dataclass(frozen=True, repr=False)
class Record:
    name: str = ""
    url: str = ""
    username: str = ""
    password: str | None = None
    notes: str = ""
    tags: tuple[str, ...] = ()

    @property
    def password_status(self):
        if self.password is None:
            return "未提供"
        return "空值" if self.password == "" else "已提供（隐藏）"


@dataclass(frozen=True, repr=False)
class Candidate:
    index: int
    record: Record | None
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, repr=False)
class Entry:
    entry_id: str
    record: Record
    sources: tuple[str, ...]
    history: tuple[Record, ...] = ()
    needs_review: bool = False
    deleted_at: str | None = None
    favorite: bool = False
    pinned: bool = False
    modified_at: str | None = None


def validate(index: int, values: dict) -> Candidate:
    errors = []
    for key in FIELDS[:-1]:
        value = values.get(key, None if key == "password" else "")
        if key == "password" and value is None:
            continue
        if not isinstance(value, str):
            errors.append(f"{LABELS[key]}必须为文本")
    tags = values.get("tags", [])
    if not isinstance(tags, (list, tuple)) or any(not isinstance(t, str) for t in tags):
        errors.append("标签必须为文本数组")
    if errors:
        return Candidate(index, None, tuple(errors))
    record = Record(**{k: values[k] for k in FIELDS if k in values and k != "tags"}, tags=tuple(tags))
    if not record.name.strip() and not record.url.strip():
        return Candidate(index, None, ("名称和网址至少填写一项",))
    return Candidate(index, record)


def url_key(raw: str) -> str:
    """只规范化协议与主机大小写；路径、查询和片段均保留。"""
    try:
        p = urlsplit(raw)
        if p.scheme.lower() not in ("http", "https") or not p.hostname or p.username is not None:
            return raw
        # 不使用 hostname 重建，保留端口、IPv6 括号和尾点。
        return p._replace(scheme=p.scheme.lower(), netloc=p.netloc.lower()).geturl()
    except ValueError:
        return raw


@dataclass(frozen=True)
class Assessment:
    kind: str
    message: str
    matches: tuple[str, ...] = ()
    differences: tuple[str, ...] = ()


def assess(candidate: Candidate, entries: dict[str, Entry]) -> Assessment:
    r = candidate.record
    if r is None or candidate.errors:
        return Assessment("invalid", "；".join(candidate.errors))
    exact = tuple(e.entry_id for e in entries.values() if e.record == r)
    if exact:
        return Assessment("duplicate", "全部受支持字段完全相同，建议跳过", exact)
    if not r.username.strip() or r.password in (None, "") or not r.url.strip():
        return Assessment("incomplete", "用户名、密码或网址不足；可明确另存为待核对")
    matches = [e for e in entries.values() if url_key(e.record.url) == url_key(r.url) and e.record.username == r.username]
    if matches:
        differences = tuple(k for k in FIELDS if any(getattr(e.record, k) != getattr(r, k) for e in matches))
        kind = "conflict" if "password" in differences else "metadata"
        return Assessment(kind, "同网址同用户名：" + ("密码冲突" if kind == "conflict" else "其他字段存在差异"),
                          tuple(e.entry_id for e in matches), differences)
    return Assessment("new", "新增独立账号；不同网址或不同用户名不自动合并")
