"""Local heuristic checks. Results never contain passwords or password hashes."""
from collections import Counter
from dataclasses import dataclass
import re
from urllib.parse import urlsplit
from .domain import ImportProblem


@dataclass(frozen=True)
class HealthFinding:
    entry_id: str
    reasons: tuple[str, ...]


def password_health(store):
    if getattr(store, "locked", False):
        raise ImportProblem("请先解锁保险库")
    counts = Counter(e.record.password for e in store.entries.values() if e.record.password)
    findings = []
    common = {"password", "password123", "123456", "123456789", "qwerty", "admin", "letmein", "welcome", "iloveyou"}
    for entry in store.entries.values():
        password = entry.record.password
        reasons = []
        if not password:
            reasons.append("未设置密码")
        else:
            if counts[password] > 1:
                reasons.append(f"与其他 {counts[password] - 1} 个账号重复")
            if len(password) < 12:
                reasons.append("少于 12 个字符")
            lower = password.strip().casefold()
            if lower in common or re.fullmatch(r"(?:password|qwerty|admin|welcome)[0-9!@#$]*", lower):
                reasons.append("常见密码模式")
            elif len(set(password)) <= 2 or re.fullmatch(r"(.{1,4})\1+", password) or any(password in seq for seq in ("01234567890", "9876543210", "abcdefghijklmnopqrstuvwxyz", "qwertyuiop")):
                reasons.append("重复或连续字符")
        if reasons:
            findings.append(HealthFinding(entry.entry_id, tuple(reasons)))
    counts.clear()
    return tuple(findings)


def website_url(raw):
    """Open only explicit HTTP(S) URLs; never file, shell or embedded credentials."""
    from PySide6.QtCore import QUrl
    raw = raw.strip()
    try:
        parts = urlsplit(raw)
        _ = parts.port
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname or parts.username is not None or parts.password is not None:
            raise ValueError()
        if any(ch.isspace() or ord(ch) < 32 for ch in raw) or "\\" in raw:
            raise ValueError()
        url = QUrl(raw, QUrl.ParsingMode.StrictMode)
        if not url.isValid() or not url.host():
            raise ValueError()
        return url
    except ValueError:
        raise ImportProblem("网站地址需为有效的 http:// 或 https:// 地址，且不能包含用户名或密码") from None
