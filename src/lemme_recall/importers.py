"""有界 CSV/JSON 解析。未知字段忽略，错误消息不包含原始行。"""

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from .domain import Candidate, FIELDS, ImportProblem, validate

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_DEPTH = 32


@dataclass(frozen=True, repr=False)
class Source:
    kind: str
    headers: tuple[str, ...]
    rows: tuple[dict, ...] = field(repr=False)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ImportProblem("JSON 存在重复键，请修正文件")
        result[key] = value
    return result


def _check_depth(text):
    depth, quoted, escaped = 0, False, False
    for ch in text:
        if quoted:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise ImportProblem("JSON 嵌套超过 32 层")
        elif ch in "]}":
            depth -= 1


def parse_file(path: str | Path) -> Source:
    path = Path(path)
    if path.suffix.lower() not in (".csv", ".json"):
        raise ImportProblem("仅支持 CSV 和标准 JSON 文件")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except OSError:
        raise ImportProblem("无法读取文件，请检查文件权限和位置") from None
    return parse_bytes(data, path.suffix.lower()[1:])


def parse_bytes(data: bytes, kind: str) -> Source:
    if len(data) > MAX_BYTES:
        raise ImportProblem("原型限制：文件不得超过 2 MiB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportProblem("请使用 UTF-8 或带 BOM 的 UTF-8 文件") from None
    if "\x00" in text:
        raise ImportProblem("文件包含不支持的空字符")
    if kind == "csv":
        try:
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            headers = next(reader, [])
            if not headers or any(not h.strip() for h in headers) or len({h.strip().casefold() for h in headers}) != len(headers):
                raise ImportProblem("CSV 表头不能为空或重复")
            rows = []
            for cells in reader:
                if len(rows) >= MAX_ROWS:
                    raise ImportProblem("原型限制：最多 5000 条记录")
                if len(cells) != len(headers):
                    raise ImportProblem(f"第 {len(rows) + 1} 条记录列数与表头不一致")
                rows.append(dict(zip(headers, cells)))
        except csv.Error:
            raise ImportProblem("CSV 格式不正确或单个字段过长") from None
        return Source(kind, tuple(headers), tuple(rows))
    if kind != "json":
        raise ImportProblem("不支持的文件格式")
    _check_depth(text)
    try:
        obj = json.loads(text, object_pairs_hook=_unique,
                         parse_constant=lambda _: (_ for _ in ()).throw(ImportProblem("JSON 不支持非有限数值")))
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, ImportProblem):
            raise
        raise ImportProblem("JSON 格式不正确") from None
    if not isinstance(obj, dict) or type(obj.get("format_version")) is not int or obj["format_version"] != 1:
        raise ImportProblem("仅支持 format_version 为整数 1 的标准 JSON")
    rows = obj.get("entries")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ImportProblem("entries 必须为数组，且最多 5000 条记录")
    # 非对象记录交给逐行校验，让用户能明确排除错误行。
    return Source(kind, FIELDS, tuple(rows))


def candidates(source: Source, mapping: dict[str, str] | None = None, tag_separator: str = ";") -> tuple[Candidate, ...]:
    if source.kind == "csv":
        mapping = mapping if mapping is not None else suggested_mapping(source)
        if any(k not in FIELDS or v not in source.headers for k, v in mapping.items()):
            raise ImportProblem("字段映射无效，请重新选择")
        if len(set(mapping.values())) != len(mapping):
            raise ImportProblem("一个来源列不能映射到多个字段")
        if not (mapping.get("name") or mapping.get("url")):
            raise ImportProblem("至少映射名称或网址")
        if tag_separator not in (";", ",", "|", "不拆分"):
            raise ImportProblem("请选择支持的标签分隔方式")
    result = []
    for index, row in enumerate(source.rows, 1):
        if not isinstance(row, dict):
            result.append(Candidate(index, None, ("记录必须为对象",)))
            continue
        if source.kind == "csv":
            values = {k: row[v] for k, v in mapping.items()}
            tags = values.pop("tags", "")
            values["tags"] = ([tags] if tag_separator == "不拆分" else tags.split(tag_separator)) if tags else []
            if browser_format(source) == "Firefox":
                headers = {h.strip().casefold(): h for h in source.headers}
                extras = [f"Firefox {field}: {row[headers[field.casefold()]]}"
                          for field in ("httpRealm", "formActionOrigin")
                          if field.casefold() in headers and row[headers[field.casefold()]]]
                if extras:
                    values["notes"] = "\n".join(filter(None, (values.get("notes", ""), *extras)))
        else:
            values = {k: row[k] for k in FIELDS if k in row}
        result.append(validate(index, values))
    return tuple(result)



def suggested_mapping(source):
    """Chromium/Edge standard columns and Firefox login CSV column names."""
    aliases = {"name": ("name", "名称"), "url": ("url", "网址", "origin", "hostname"),
               "username": ("username", "用户名"), "password": ("password", "密码"),
               "notes": ("notes", "note", "备注"), "tags": ("tags", "分类", "标签")}
    headers = {h.strip().casefold(): h for h in source.headers}
    return {key: next(headers[a] for a in names if a in headers)
            for key, names in aliases.items() if any(a in headers for a in names)}



def browser_format(source):
    headers = {h.strip().casefold() for h in source.headers}
    if {"username", "password"} <= headers and headers & {"url", "origin", "hostname"}:
        if headers & {"httprealm", "formactionorigin"}:
            return "Firefox"
        if "name" in headers:
            return "Chrome / Edge 通用列"
    return "通用 CSV"
