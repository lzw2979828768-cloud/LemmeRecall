"""Allowlisted non-secret preferences, atomically replaced on disk."""
import json
import os
import tempfile
from pathlib import Path

from .domain import ImportProblem


def clean(values):
    result = {}
    if not isinstance(values, dict):
        return result
    if type(values.get("idle_seconds")) is int and values["idle_seconds"] in (60, 300, 600, 900):
        result["idle_seconds"] = values["idle_seconds"]
    if type(values.get("reduce_motion")) is bool:
        result["reduce_motion"] = values["reduce_motion"]
    if values.get("sort_order") in ("name_asc", "name_desc", "modified"):
        result["sort_order"] = values["sort_order"]
    for key, lower, upper in (("window_size", 400, 8000), ("splitter_sizes", 100, 8000)):
        value = values.get(key)
        if isinstance(value, list) and len(value) == 2 and all(type(n) is int and lower <= n <= upper for n in value):
            result[key] = value
    return result


class Preferences:
    def __init__(self, path):
        self.path = Path(path)
        self.values = {}
        self.error = ""
        try:
            if self.path.exists():
                if self.path.stat().st_size > 16384:
                    raise ValueError()
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError()
                self.values = clean(raw)
        except (OSError, ValueError, UnicodeError):
            self.error = "偏好设置无法读取，已使用默认值；原文件保留，请检查设置文件。"

    def update(self, **values):
        if self.error:
            raise ImportProblem(self.error)
        updated = {**self.values, **clean(values)}
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix="preferences-", suffix=".tmp", delete=False) as file:
                temporary = file.name
                json.dump(updated, file, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
            self.values = updated
        except OSError:
            raise ImportProblem("偏好设置未保存，请检查设置目录权限和磁盘空间；本次选择仍然有效。") from None
        finally:
            if temporary and os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
