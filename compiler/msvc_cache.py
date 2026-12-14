"""MSVC 对象缓存：复用未变化的 DUI 基础库与逐文件编译结果。

缓存只保存编译产物，不改变源码生成和链接语义。任何输入变化都通过
内容哈希使缓存失效；缓存损坏时回到正常编译，不把过期对象带入产物。
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

VERSION = 1


def file_signature(path: Path) -> tuple[str, int, int] | None:
    """返回文件签名；缺失文件返回空值，使缓存失败而不是误命中。"""
    try:
        stat = path.stat()
    except OSError:
        return None
    return str(path.resolve()), stat.st_mtime_ns, stat.st_size


def content_digest(paths: list[Path]) -> str:
    """按路径顺序计算文件内容摘要，用于生成源码与头文件。"""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(str(path.resolve()).encode("utf-8", "surrogatepass"))
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"<missing>")
        digest.update(b"\0")
    return digest.hexdigest()


def tree_signature(root: Path, patterns: tuple[str, ...] = ("*.h", "*.hpp", "*.hh", "*.hxx", "*.c", "*.cpp")) -> str:
    """对源码树按内容和路径生成稳定摘要，避免构建目录时间戳导致误失效。"""
    files: list[Path] = []
    for pattern in patterns:
        files.extend(root.rglob(pattern))
    return content_digest(files)


class DuiBaseObjectCache:
    """缓存一次 /MP 批量编译得到的整套 duilib 对象文件。"""

    def __init__(self, cache_dir: Path, key: str, objects: list[Path]):
        self.cache_dir = cache_dir
        self.stamp_path = cache_dir / "stamp.json"
        self.key = key
        self.objects = objects
        self.reused = 0
        self.compiled = 0
        self.recorded = 0
        self.dependencies: dict[str, tuple] = {}
        self._pending = False

    def reusable(self) -> bool:
        """只有摘要一致且所有对象都存在时才整体复用。"""
        if not all(path.is_file() for path in self.objects):
            return False
        try:
            state = json.loads(self.stamp_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return state.get("version") == VERSION and state.get("key") == self.key

    def plan(self, *, rebuild: bool = False) -> bool:
        """返回是否跳过批量编译；调用方据此决定是否加入编译命令。"""
        if not rebuild and self.reusable():
            self.reused = len(self.objects)
            return True
        self.compiled = len(self.objects)
        self._pending = True
        return False

    @property
    def dependencies_complete(self) -> bool:
        # 基础库是整套对象一起命中的，没有可单独复用的依赖项。
        return True

    def record_success(self, command: list[str]) -> None:
        """批量编译成功后写入摘要；失败时不写，下一次仍会重编。"""
        if not self._pending:
            return
        if "/c" not in command:
            return
        output_args = [item[3:] for item in command if item.startswith("/Fo")]
        if not output_args:
            return
        try:
            output_dir = Path(output_args[-1].rstrip("\\/")).resolve()
        except (OSError, ValueError):
            return
        if output_dir != self.cache_dir.resolve():
            return
        if not all(path.is_file() for path in self.objects):
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            state = {"version": VERSION, "key": self.key}
            temporary = self.stamp_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.stamp_path)
        except OSError:
            # 缓存是可丢弃数据；写失败不应让已经成功的构建失败。
            return
        self.recorded = 1
        self._pending = False


class CompositeObjectCache:
    """把基础库批量缓存和逐文件缓存合并为一次构建的缓存入口。"""

    def __init__(self, *caches: object):
        self.caches = caches

    @property
    def reused(self) -> int:
        return sum(int(getattr(cache, "reused", 0)) for cache in self.caches)

    @property
    def compiled(self) -> int:
        return sum(int(getattr(cache, "compiled", 0)) for cache in self.caches)

    @property
    def recorded(self) -> int:
        return sum(int(getattr(cache, "recorded", 0)) for cache in self.caches)

    @property
    def dependencies(self) -> dict:
        return {}

    @property
    def dependencies_complete(self) -> bool:
        return all(bool(getattr(cache, "dependencies_complete", False)) for cache in self.caches)

    def record_success(self, command: list[str]) -> None:
        for cache in self.caches:
            record = getattr(cache, "record_success", None)
            if record is not None:
                record(command)


class MsvcObjectBuildCache:
    """按源文件缓存 MSVC /c 编译结果；链接始终由调用方执行。"""

    def __init__(
        self,
        cache_dir: Path,
        workspace: Path,
        path_mapping: dict[Path, Path],
        *,
        compiler: str,
        environment: dict[str, str],
        include_dirs: list[Path],
        header_files: list[Path],
    ):
        self.cache_dir = cache_dir
        self.workspace = workspace.resolve()
        self.path_mapping = {staged.resolve(): original.resolve() for staged, original in path_mapping.items()}
        self.compiler = compiler
        self.environment = environment
        self.include_dirs = [path.resolve() for path in include_dirs if path.is_dir()]
        self.header_digest = self._header_digest(header_files)
        self.pending: dict[str, tuple[str, str]] = {}
        self.reused = 0
        self.compiled = 0
        self.recorded = 0
        self.dependencies: dict[str, tuple] = {}

    @property
    def dependencies_complete(self) -> bool:
        # 本次编译成功的对象都已落盘时，构建状态可以整体复用。
        return self.recorded == self.compiled

    def _header_digest(self, header_files: list[Path]) -> str:
        files = list(header_files)
        for directory in self.include_dirs:
            for pattern in ("*.h", "*.hpp", "*.hh", "*.hxx"):
                files.extend(directory.rglob(pattern))
        return content_digest(files)

    def _key(self, command: list[str], source: Path, original: Path) -> str:
        source_index = command.index(self._source_argument(source))
        flags = [
            item for index, item in enumerate(command)
            if index != source_index and not item.startswith("/Fo")
        ]
        try:
            source_content = hashlib.sha256(source.read_bytes()).hexdigest()
        except OSError:
            source_content = "<missing>"
        payload = {
            "version": VERSION,
            "compiler": file_signature(Path(self.compiler)),
            "command": flags,
            "source": str(original),
            "source_content": source_content,
            "headers": self.header_digest,
            "include": self.environment.get("INCLUDE", ""),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _source_argument(self, source: Path) -> str:
        try:
            return source.resolve().relative_to(self.workspace).as_posix()
        except ValueError:
            return str(source)

    def plan(self, commands: list[list[str]], sources: list[Path], *, rebuild: bool) -> list[list[str]]:
        """过滤可复用的编译命令，并把缓存对象复制回本次构建工作区。"""
        remaining: list[list[str]] = []
        for command, source in zip(commands, sources, strict=True):
            object_arg = next((item[3:] for item in command if item.startswith("/Fo")), "")
            if not object_arg:
                remaining.append(command)
                continue
            try:
                original = self.path_mapping[source.resolve()]
            except KeyError:
                original = source.resolve()
            name = hashlib.sha256(str(original).encode("utf-8", "surrogatepass")).hexdigest()[:24]
            key = self._key(command, source, original)
            cached_object = self.cache_dir / f"{name}.obj"
            if not rebuild and self._restore(name, key, cached_object):
                target = self.workspace / object_arg
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(cached_object, target)
                except OSError:
                    # 复制失败按未命中处理，继续正常编译。
                    pass
                else:
                    self.reused += 1
                    continue
            self.pending[object_arg] = (name, key)
            self.compiled += 1
            remaining.append(command)
        return remaining

    def _restore(self, name: str, key: str, cached_object: Path) -> bool:
        try:
            state = json.loads((self.cache_dir / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if state.get("version") != VERSION or state.get("key") != key:
            return False
        signature = file_signature(cached_object)
        return signature is not None and state.get("object") == list(signature)

    def record_success(self, command: list[str]) -> None:
        """单个编译成功后立即落盘，链接失败也能复用已完成的编译。"""
        object_arg = next((item[3:] for item in command if item.startswith("/Fo")), "")
        pending = self.pending.pop(object_arg, None) if object_arg else None
        if pending is None:
            return
        name, key = pending
        source = self.workspace / object_arg
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            target = self.cache_dir / f"{name}.obj"
            shutil.copy2(source, target)
            state = {
                "version": VERSION,
                "key": key,
                "object": list(file_signature(target) or ()),
            }
            (self.cache_dir / f"{name}.json").write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8",
            )
        except OSError:
            return
        self.recorded += 1
