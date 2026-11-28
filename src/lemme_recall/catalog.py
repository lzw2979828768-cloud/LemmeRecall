"""本机保险库索引，仅记录显示名称和文件位置，不读取账号或密码。"""
import json
import os
import tempfile
import hashlib
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4
from filelock import FileLock
from .domain import ImportProblem
from .vault import data_root


class VaultCatalog:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else data_root()
        self.path = self.root / '设置' / 'vault-catalog.json'

    @property
    def default_directory(self):
        return self.root / '保险库'

    def new_path(self):
        return self.default_directory / str(uuid4()) / '保险库.lmr'

    @staticmethod
    def key(path):
        return str(Path(path).expanduser().resolve())

    def _read(self):
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in data.items()
            ):
                raise ValueError()
            return data
        except (OSError, ValueError):
            raise ImportProblem('无法读取保险库列表，请检查设置目录中的 vault-catalog.json；保险库文件未改变') from None

    def entries(self):
        entries = self._read()
        # 仅扫描默认位置的主库，不把备份误列成新的保险库。
        for pattern in ('*.lmr', '*/保险库.lmr'):
            for path in self.default_directory.glob(pattern):
                if path.parent.name == '备份':
                    continue
                entries.setdefault(self.key(path), '未命名保险库 · ' + path.parent.name[:8] if path.stem == '保险库' else path.stem)
        return entries

    def _update(self, callback):
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with FileLock(str(self.path) + '.lock', timeout=2):
                data = self._read()
                callback(data)
                fd, temp = tempfile.mkstemp(dir=self.path.parent, suffix='.tmp')
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    json.dump(data, stream, ensure_ascii=False, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, self.path)
                temp = None
        except (OSError, TimeoutError) as exc:
            raise ImportProblem('保险库列表未保存，请检查设置目录权限或稍后重试') from exc
        finally:
            if temp is not None:
                Path(temp).unlink(missing_ok=True)

    def register(self, path, name=None):
        key = self.key(path)
        if name is not None and not name.strip():
            raise ImportProblem('保险库名称不能为空')
        def update(data):
            data[key] = name.strip() if name is not None else data.get(key, Path(key).stem)
        self._update(update)

    def remove(self, path):
        self._update(lambda data: data.pop(self.key(path), None))

    def delete_file(self, path, trash, plan=None):
        """按核对过的文件清单移动；失败时保留主库，明确报告部分完成。"""
        key = self.key(path)
        if key not in self.entries():
            raise ImportProblem('保险库不在当前列表中，请刷新后重试')
        try:
            with ExitStack() as stack:
                stack.enter_context(FileLock(key + '.lock', timeout=0))
                if not Path(key).is_file():
                    raise ImportProblem('文件已不存在，可使用“从列表移除”清理记录')
                if plan is not None:
                    if plan.path != key:
                        raise ImportProblem('删除清单不属于所选保险库')
                    registered = set(self.entries()) - {key}
                    for backup, _ in plan.backups:
                        if backup in registered or backup == key:
                            raise ImportProblem('备份已登记为独立保险库，请重新核对')
                        stack.enter_context(FileLock(backup + '.lock', timeout=0))
                    for filename, digest in ((key, plan.fingerprint), *plan.backups):
                        if hashlib.sha256(Path(filename).read_bytes()).hexdigest() != digest:
                            raise ImportProblem('文件已变化，请重新核对删除范围；未删除任何文件')
                    moved = 0
                    for backup, _ in plan.backups:
                        if not trash(backup):
                            raise ImportProblem(f'已移入系统回收站 {moved} 份备份；后续备份删除失败，主库保留。请刷新后重试')
                        moved += 1
                if not trash(key):
                    raise ImportProblem('无法移入系统回收站，主库未删除；如选择了同步删除，部分备份可能已移入回收站')
                self.remove(key)
        except (OSError, TimeoutError) as exc:
            raise ImportProblem('删除未完成，文件可能正被其他程序使用；请刷新列表核实') from exc
