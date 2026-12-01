"""版本 1 加密容器、原子持久化及同库备份恢复。

固定 Argon2id 参数避免文件控制 KDF 资源；数据密钥独立随机生成。
所有磁盘临时文件和备份只包含认证密文。
"""
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from threading import RLock, Lock, Event
from functools import wraps

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from filelock import FileLock, Timeout

from .application import MemoryStore, trim_trash, TRASH_LIMIT, stamp_changes
from .domain import Entry, ImportProblem, validate

MAGIC = b"LMR\x00\x01\x00\x00\x00"
HEADER_SIZE = 84  # magic(8), salt(16), wrapping nonce(12), wrapped key(48)
MAX_FILE = 32 * 1024 * 1024


def data_root():
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "LemmeRecall"


def _derive(password, salt):
    if not isinstance(password, str) or not password or len(password.encode("utf-8")) > 1024:
        raise ImportProblem("主密码不能为空，且 UTF-8 长度不得超过 1024 字节")
    return hash_secret_raw(password.encode("utf-8"), salt, time_cost=3,
                           memory_cost=65536, parallelism=1, hash_len=32, type=Type.ID, version=19)


def _header(password, key=None):
    salt, nonce, key = os.urandom(16), os.urandom(12), key if key is not None else os.urandom(32)
    prefix = MAGIC + salt
    wrapped = AESGCM(_derive(password, salt)).encrypt(nonce, key, prefix)
    return prefix + nonce + wrapped, key


def _encode(state, header, key):
    raw = json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    nonce = os.urandom(12)
    blob = header + nonce + AESGCM(key).encrypt(nonce, raw, header)
    if len(blob) > MAX_FILE:
        raise ImportProblem("保险库超过当前版本的 32 MiB 上限")
    return blob


def _decode(blob, password=None, key=None):
    try:
        if len(blob) < HEADER_SIZE + 28 or len(blob) > MAX_FILE or blob[:8] != MAGIC:
            raise ValueError()
        header = blob[:HEADER_SIZE]
        if key is None:
            key = AESGCM(_derive(password, blob[8:24])).decrypt(blob[24:36], blob[36:84], blob[:24])
        raw = AESGCM(key).decrypt(blob[84:96], blob[96:], header)
        state = json.loads(raw)
        _validate_state(state)
        return state, header, key
    except (ValueError, TypeError, KeyError, AttributeError, InvalidTag, RecursionError, UnicodeError):
        raise ImportProblem("无法解锁：主密码不正确，或文件损坏／格式不受支持") from None


def _validate_state(state):
    if not isinstance(state, dict) or type(state.get("schema_version")) is not int or state["schema_version"] not in (1, 2, 3, 4):
        raise ValueError()
    categories = state.get("categories", [])
    if not isinstance(categories, list) or any(not isinstance(t, str) or not t for t in categories):
        raise ValueError()
    if type(state.get("backup_keep", 0)) is not int or state.get("backup_keep", 0) not in (0, 5, 10, 30):
        raise ValueError()
    UUID(state["vault_id"])
    if type(state["revision"]) is not int or state["revision"] < 0:
        raise ValueError()
    if not isinstance(state["entries"], list) or not isinstance(state["batches"], list):
        raise ValueError()
    for batch in state["batches"]:
        UUID(batch)
    seen = set()
    for e in state["entries"]:
        UUID(e["entry_id"])
        if e["entry_id"] in seen or type(e["needs_review"]) is not bool:
            raise ValueError()
        seen.add(e["entry_id"])
        if any(type(e.get(field, False)) is not bool for field in ("favorite", "pinned")):
            raise ValueError()
        modified = e.get("modified_at")
        if modified is not None and (not isinstance(modified, str) or datetime.fromisoformat(modified).tzinfo is None):
            raise ValueError()
        deleted = e.get("deleted_at")
        if deleted is not None:
            if state["schema_version"] < 2 or not isinstance(deleted, str) or datetime.fromisoformat(deleted).tzinfo is None:
                raise ValueError()
        if not isinstance(e["sources"], list) or any(not isinstance(s, str) for s in e["sources"]):
            raise ValueError()
        if not isinstance(e["history"], list):
            raise ValueError()
        for r in [e["record"], *e["history"]]:
            if not isinstance(r, dict) or validate(1, r).errors:
                raise ValueError()


def _entries(state):
    return {e["entry_id"]: Entry(e["entry_id"], validate(1, e["record"]).record,
                                tuple(e["sources"]), tuple(validate(1, r).record for r in e["history"]),
                                e["needs_review"], e.get("deleted_at"), e.get("favorite", False),
                                e.get("pinned", False), e.get("modified_at")) for e in state["entries"]}


def synchronized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._mutex:
            return method(self, *args, **kwargs)
    return wrapped


def _read(path):
    try:
        with Path(path).open("rb") as f:
            data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ImportProblem("文件超过 32 MiB 上限")
        return data
    except OSError:
        raise ImportProblem("无法读取保险库文件，请检查文件位置和权限") from None


def _atomic_write(path, blob, *, create=False):
    """同目录暂存、fsync、密文字节读回核验后替换；创建时不覆盖。"""
    path = Path(path)
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".lmr-", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        if _read(temp) != blob:
            raise OSError()
        if create:
            os.link(temp, path)  # 目标存在即失败，原子发布完整密文。
        else:
            os.replace(temp, path)
            temp = None
    finally:
        if temp is not None:
            try:
                Path(temp).unlink(missing_ok=True)
            except OSError:
                pass  # 至多留下密文，不能把成功保存误报为失败。


@dataclass(frozen=True, repr=False)
class RestorePreview:
    state: dict
    base_revision: int
    fingerprint: bytes
    session_id: str


@dataclass(frozen=True)
class DeletionPlan:
    path: str
    fingerprint: str
    backups: tuple[tuple[str, str], ...]
    unrecognized: int


class VaultStore(MemoryStore):
    persistent = True

    def __init__(self, path, state, header, key, blob):
        super().__init__()
        self._mutex = RLock()
        self._state_gate = Lock()
        self._lock_requested = Event()
        self.path = Path(path)
        self.vault_id = state["vault_id"]
        self.session_id = str(uuid4())
        self._state = state
        self._categories = tuple(state.get("categories", ()))
        self.backup_warning = ""
        self.backup_exclusions = None
        self._header, self._key = header, key
        self._entries = _entries(state)
        self.revision = state["revision"]
        self._fingerprint = hashlib.sha256(blob).digest()
        self.locked = False

    @classmethod
    def create(cls, path, password):
        if len(password) < 12:
            raise ImportProblem("请设置至少 12 个字符的主密码，建议使用较长且独有的口令")
        state = dict(schema_version=4, vault_id=str(uuid4()), revision=0, entries=[], batches=[])
        header, key = _header(password)
        blob = _encode(state, header, key)
        try:
            _atomic_write(Path(path), blob, create=True)
        except OSError:
            raise ImportProblem("创建失败：目标已存在或不可写；没有覆盖已有文件") from None
        return cls(path, state, header, key, blob)

    @classmethod
    def unlock(cls, path, password, *, enforce_trash_limit=True):
        blob = _read(path)
        state, header, key = _decode(blob, password=password)
        store = cls(path, state, header, key, blob)
        if enforce_trash_limit and len(store.trash) > TRASH_LIMIT:
            store.apply(dict(store.entries), store.revision, str(uuid4()))
        return store

    @classmethod
    def recover(cls, backup_path, password, new_path):
        """原库丢失／损坏时，将已验证的备份恢复到全新路径，永不覆盖。"""
        blob = _read(backup_path)
        state, header, key = _decode(blob, password=password)
        state = dict(state, entries=[asdict(e) for e in trim_trash(_entries(state)).values()])
        blob = _encode(state, header, key)
        try:
            _atomic_write(new_path, blob, create=True)
        except OSError:
            raise ImportProblem("恢复失败：请选择不存在的新文件，原文件和备份均未覆盖") from None
        return cls(new_path, state, header, key, blob)

    def recover_to(self, new_path):
        blob = self._disk()  # 确认后仍必须与刚刚检查的备份字节一致。
        state = dict(self._state, entries=[asdict(e) for e in trim_trash(self._entries).values()])
        blob = _encode(state, self._header, self._key)
        try:
            _atomic_write(new_path, blob, create=True)
        except OSError:
            raise ImportProblem("恢复失败：新文件已存在或不可写；原文件未覆盖") from None
        return type(self)(new_path, state, self._header, self._key, blob)

    def _check(self):
        if self.locked or self._lock_requested.is_set():
            raise ImportProblem("保险库已锁定，请重新解锁")

    def request_lock(self):
        # 不等待磁盘 I/O；阻止尚未进入原子提交临界段的工作。
        with self._state_gate:
            self._lock_requested.set()

    def begin(self, rows, source):
        self._check()
        return super().begin(rows, source)

    @synchronized
    def lock(self):
        self.request_lock()
        self.locked = True
        self._key = None
        self._state = None
        self._categories = ()
        self._entries.clear()
        self.revision += 1  # 使先前创建的预览失效。

    def _disk(self):
        self._check()
        blob = _read(self.path)
        if hashlib.sha256(blob).digest() != self._fingerprint:
            raise ImportProblem("磁盘资料已变化，请重新解锁后核对；未覆盖其他修改")
        return blob

    def _backup(self, blob, directory=None):
        manual = directory is not None
        directory = Path(directory) if directory else self.path.parent / "备份"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = directory / f"备份_{stamp}_{uuid4()}.lmr"
        _atomic_write(path, blob, create=True)
        if manual:
            manifest = Path(str(self.path) + '.backups.json')
            paths = self._registered_backups(self.path)
            paths.add(str(path.resolve()))
            _atomic_write(manifest, json.dumps(sorted(paths), ensure_ascii=False).encode('utf-8'))
        return path

    @staticmethod
    def _registered_backups(path):
        manifest = Path(str(path) + '.backups.json')
        if not manifest.exists():
            return set()
        try:
            values = json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(values, list) or not all(isinstance(p, str) and Path(p).is_absolute() for p in values):
                raise ValueError()
            return set(values)
        except (OSError, ValueError):
            raise ImportProblem('备份位置登记文件无法读取，请检查保险库旁的 .backups.json 文件') from None

    @classmethod
    def inspect_deletion(cls, path, password, extra_directories=(), excluded=()):
        blob = _read(path)
        state, _, key = _decode(blob, password=password)
        return cls._deletion_plan(path, blob, state['vault_id'], key, extra_directories, excluded)

    @synchronized
    def deletion_plan(self, extra_directories=(), excluded=()):
        return self._deletion_plan(self.path, self._disk(), self.vault_id, self._key, extra_directories, excluded)

    @classmethod
    def _deletion_plan(cls, path, blob, vault_id, key, extra_directories, excluded):
        target = str(Path(path).resolve())
        candidates = cls._registered_backups(path)
        try:
            for directory in (Path(path).parent / '备份', *map(Path, extra_directories)):
                candidates.update(str(p.resolve()) for p in directory.glob('*.lmr'))
        except OSError:
            raise ImportProblem('无法读取备份目录，请检查权限') from None
        blocked = {str(Path(p).resolve()) for p in excluded} | {target}
        backups, unrecognized = [], 0
        for candidate in sorted(candidates - blocked):
            if not Path(candidate).exists():
                continue
            try:
                data = _read(candidate)
                state, _, _ = _decode(data, key=key)
                if state['vault_id'] != vault_id:
                    unrecognized += 1
                    continue
                backups.append((candidate, hashlib.sha256(data).hexdigest()))
            except ImportProblem:
                unrecognized += 1
        return DeletionPlan(target, hashlib.sha256(blob).hexdigest(), tuple(backups), unrecognized)

    @synchronized
    def backup(self, directory=None):
        self._check()
        try:
            with FileLock(str(self.path) + ".lock", timeout=0):
                return self._backup(self._disk(), directory)
        except (OSError, Timeout):
            raise ImportProblem("备份失败：文件被占用或目标不可写；保险库未改变") from None

    @synchronized
    def _save(self, state, *, header=None):
        self._check()
        state = dict(state, schema_version=4,
                     entries=[asdict(e) for e in trim_trash(_entries(state)).values()])
        next_header = self._header if header is None else header
        blob = _encode(state, next_header, self._key)
        _decode(blob, key=self._key)  # 写入前认证解密及结构验证。
        entries = _entries(state)
        try:
            with FileLock(str(self.path) + ".lock", timeout=0):
                old = self._disk()
                with self._state_gate:
                    self._check()
                    # 此检查之后进入已确认的备份/替换临界段，锁定只遮蔽界面，等待其完成。
                self._backup(old)  # 失败必须中止，不允许无保护覆盖。
                _atomic_write(self.path, blob)
        except (OSError, Timeout):
            raise ImportProblem("保存失败：备份或写入未完成，原保险库保持不变") from None
        self._state, self._entries = state, entries
        self._categories = tuple(state.get("categories", ()))
        self._header = next_header
        self.revision = state["revision"]
        self._fingerprint = hashlib.sha256(blob).digest()
        self.backup_warning = ""
        try:
            self.prune_backups()
        except (ImportProblem, OSError):
            self.backup_warning = "资料已保存，但自动备份清理未完成；请在备份管理中检查。"

    @synchronized
    def apply(self, entries, expected_revision, batch_id, *, categories=None):
        self._check()
        if expected_revision != self.revision:
            raise ImportProblem("资料已变化，请重新核对")
        state = dict(self._state, revision=self.revision + 1,
                     entries=[asdict(e) for e in stamp_changes(self._entries, {**self.trash, **entries}).values()],
                     batches=self._state["batches"] + [batch_id])
        if categories is not None:
            state.update(schema_version=4, categories=list(categories))
        self._save(state)

    @synchronized
    def inspect_backup(self, path, password):
        self._check()
        state, _, _ = _decode(_read(path), password=password)
        if state["vault_id"] != self.vault_id:
            raise ImportProblem("此备份属于其他保险库；请作为独立保险库打开")
        return RestorePreview(state, self.revision, self._fingerprint, self.session_id)

    @synchronized
    def restore(self, preview, *, confirmed=False):
        self._check()
        if not confirmed:
            raise ImportProblem("请先核对备份内容并确认恢复")
        if preview.session_id != self.session_id or preview.base_revision != self.revision or preview.fingerprint != self._fingerprint:
            raise ImportProblem("资料已变化，请重新检查备份")
        if preview.state["vault_id"] != self.vault_id:
            raise ImportProblem("不能恢复其他保险库的备份")
        # 恢复内容但修订继续递增，当前主密码和密钥保持不变。
        state = dict(preview.state, revision=self.revision + 1)
        self._save(state)

    @synchronized
    def change_password(self, old_password, new_password, *, confirmed=False):
        self._check()
        if not confirmed:
            raise ImportProblem("请确认修改主密码，旧备份仍需旧主密码")
        if len(new_password) < 12:
            raise ImportProblem("新主密码至少需要 12 个字符")
        if old_password == new_password:
            raise ImportProblem("新主密码不能与旧主密码相同")
        _decode(self._disk(), password=old_password)
        header, _ = _header(new_password, self._key)
        self._save(dict(self._state, revision=self.revision + 1), header=header)


    @property
    def backup_keep(self):
        return self._state.get("backup_keep", 0) if self._state else 0

    @synchronized
    def set_backup_keep(self, keep, expected_revision):
        self._check()
        if type(keep) is not int or keep not in (0, 5, 10, 30) or expected_revision != self.revision:
            raise ImportProblem("设置已过期，请重新核对")
        self._save(dict(self._state, schema_version=4, backup_keep=keep, revision=self.revision + 1))

    def _excluded_backups(self):
        if self.backup_exclusions:
            return self.backup_exclusions()
        from .catalog import VaultCatalog
        return VaultCatalog().entries()

    @synchronized
    def list_backups(self):
        plan = self.deletion_plan(excluded=self._excluded_backups())
        automatic = (self.path.parent / "备份").resolve()
        manual = self._registered_backups(self.path)
        return sorted([(p, digest, Path(p).stat().st_mtime, Path(p).stat().st_size,
                        p not in manual and Path(p).parent.resolve() == automatic and Path(p).name.startswith("备份_"))
                       for p, digest in plan.backups], key=lambda row: (row[2], row[0]), reverse=True)

    @synchronized
    def remove_backups(self, rows, trash=None):
        from PySide6.QtCore import QFile
        trash = trash or QFile.moveToTrash
        self._disk()
        allowed = {p: digest for p, digest, *_ in self.list_backups()}
        if any(allowed.get(p) != digest for p, digest, *_ in rows):
            raise ImportProblem("备份已变化或已登记为保险库，请刷新后重试")
        moved = 0
        for p, digest, *_ in rows:
            try:
                with FileLock(p + ".lock", timeout=0):
                    self._check()
                    if hashlib.sha256(_read(p)).hexdigest() != digest:
                        raise ImportProblem("备份已变化，请刷新后重试")
                    result = trash(p)
                    if not (result[0] if isinstance(result, tuple) else result):
                        raise OSError()
                    moved += 1
            except (OSError, Timeout):
                raise ImportProblem(f"已移入系统回收站 {moved} 份；其余未完成，请刷新后重试") from None
        return moved

    @synchronized
    def prune_backups(self):
        if self.backup_keep:
            rows = [r for r in self.list_backups() if r[4]]
            self.remove_backups(rows[self.backup_keep:])

    @synchronized
    def export_encrypted(self, path):
        """Independent vault identity; encrypted key wrapping remains unchanged."""
        self._disk()
        # Retain the key wrapping header so no password needs to be retained in memory.
        # A new identity prevents restoring this export over its source by mistake.
        state = dict(self._state, vault_id=str(uuid4()), revision=0, batches=[], backup_keep=0)
        blob = _encode(state, self._header, self._key)
        try:
            with self._state_gate:
                self._check()
            _atomic_write(path, blob, create=True)
        except OSError:
            raise ImportProblem("导出失败：目标已存在或不可写；未覆盖任何文件") from None
