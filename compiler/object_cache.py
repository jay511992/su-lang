"""直接构建的目标文件缓存，依赖由编译器实际生成的依赖文件提供。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path


def file_signature(path: Path) -> tuple[str, int, int] | None:
    """文件变化或缺失时使缓存失效，不把缺失依赖当作有效输入。"""
    try:
        stat = path.stat()
    except OSError:
        return None
    return str(path.resolve()), stat.st_mtime_ns, stat.st_size


def dependencies_unchanged(dependencies: list, signature: Callable = file_signature) -> bool:
    return isinstance(dependencies, list) and bool(dependencies) and all(
        isinstance(item, (list, tuple)) and len(item) == 3
        and isinstance(item[0], str)
        and signature(Path(item[0])) == tuple(item)
        for item in dependencies
    )


def parse_dependencies(text: str) -> list[str]:
    """解析 GCC 的 Make 依赖格式，保留 Windows 盘符和带空格的路径。"""
    body = text.replace("\\\r\n", "").replace("\\\n", "").partition("__sulang_object__:")[2]
    # Make 只对空格、井号和反斜线转义；Windows 普通目录反斜线需原样保留。
    return [re.sub(r"\\([\s#\\])", r"\1", token).replace("$$", "$")
            for token in re.findall(r"(?:\\[\s#\\]|[^\s])+", body)]


class ObjectBuildCache:
    """按源文件缓存编译结果；链接仍在每次受影响的构建中执行。"""

    VERSION = 1

    def __init__(self, root: Path, workspace: Path, path_mapping: dict[Path, Path]):
        self.root = root
        self.workspace = workspace
        self.path_mapping = {staged.resolve(): original.resolve() for staged, original in path_mapping.items()}
        self.pending: dict[str, tuple[str, Path, Path]] = {}
        self.dependencies: dict[str, tuple[str, int, int]] = {}
        self.reused = 0
        self.compiled = 0
        self.recorded = 0
        self._signatures: dict[str, tuple[str, int, int] | None] = {}

    @property
    def dependencies_complete(self) -> bool:
        """仅全部新编译对象成功记录依赖后允许整项目无变化复用。"""
        return self.recorded == self.compiled

    def _signature(self, value: str | Path) -> tuple[str, int, int] | None:
        """同次构建中共享头文件只查询一次，避免每个源文件重复扫描 SDK。"""
        key = str(value)
        if key not in self._signatures:
            staged = (self.workspace / value).resolve()
            path = self.path_mapping.get(staged, staged)
            self._signatures[key] = file_signature(path)
        return self._signatures[key]

    def plan(self, command: list[str], sources: list[Path], environment: dict[str, str], *, rebuild: bool) -> list[list[str]]:
        """把 GNU 风格的编译链接命令拆为逐文件编译和一次链接。"""
        source_arguments = [path.relative_to(self.workspace).as_posix() for path in sources]
        output_index = command.index("-o")
        flags = [item for item in command[1:output_index] if item not in source_arguments]
        # 共享目标的链接选项无需传给单文件编译。
        flags = [item for item in flags if item != "-shared"]
        commands: list[list[str]] = []
        replacements: dict[str, str] = {}
        for source, argument in zip(sources, source_arguments, strict=True):
            original = self.path_mapping[source.resolve()]
            name = hashlib.sha256(str(original).encode("utf-8")).hexdigest()[:24]
            object_file = self.workspace / f"{name}.o"
            dependency_file = self.workspace / f"{name}.d"
            compile_command = [command[0], *flags, "-iquote", str(original.parent), "-c", argument, "-o", object_file.name,
                               "-MD", "-MF", dependency_file.name, "-MT", "__sulang_object__"]
            key = hashlib.sha256(json.dumps({
                "version": self.VERSION, "command": compile_command,
                "compiler": file_signature(Path(command[0])), "environment": environment,
            }, sort_keys=True).encode("utf-8")).hexdigest()
            replacements[argument] = object_file.name
            if not rebuild and self._restore(name, key, object_file):
                self.reused += 1
                continue
            self.pending[object_file.name] = key, original, dependency_file
            self.compiled += 1
            commands.append(compile_command)
        commands.append([replacements.get(item, item) for item in command])
        return commands

    def plan_commands(self, commands: list[list[str]], environment: dict[str, str], *, rebuild: bool) -> list[list[str]]:
        """复用已拆分的 LLVM 编译命令，资源与链接命令保持原顺序。"""
        planned = []
        for command in commands:
            if "-c" not in command or "-o" not in command:
                planned.append(command)
                continue
            argument = command[command.index("-c") + 1]
            staged = (self.workspace / argument).resolve()
            original = self.path_mapping.get(staged, staged)
            name = command[command.index("-o") + 1]
            dependency = self.workspace / Path(name).with_suffix(".d")
            compile_command = [*command, "-MD", "-MF", dependency.name, "-MT", "__sulang_object__"]
            key = hashlib.sha256(json.dumps({
                "version": self.VERSION, "command": compile_command,
                "compiler": file_signature(Path(command[0])), "environment": environment,
            }, sort_keys=True).encode("utf-8")).hexdigest()
            if not rebuild and self._restore(Path(name).stem, key, self.workspace / name):
                self.reused += 1
                continue
            self.pending[name] = key, original, dependency
            self.compiled += 1
            planned.append(compile_command)
        return planned

    def _restore(self, name: str, key: str, target: Path) -> bool:
        try:
            state = json.loads((self.root / f"{name}.json").read_text(encoding="utf-8"))
            dependencies = state.get("dependencies", [])
            if state.get("key") != key or not dependencies_unchanged(dependencies, self._signature):
                return False
            cached_object = self.root / f"{name}.o"
            if state.get("object") != list(file_signature(cached_object) or ()):
                return False
            shutil.copy2(cached_object, target)
        except (OSError, ValueError, TypeError, AttributeError):
            return False
        self.dependencies.update((item[0], tuple(item)) for item in dependencies)
        return True

    def record_success(self, command: list[str]) -> None:
        """编译成功后保存目标文件；链接失败仍可复用已完成的编译。"""
        if "-c" not in command or "-o" not in command:
            return
        name = command[command.index("-o") + 1]
        pending = self.pending.get(name)
        if pending is None:
            return
        key, original, dependency_file = pending
        try:
            paths = parse_dependencies(dependency_file.read_text(encoding="utf-8"))
            if not paths:
                return
            signatures: dict[str, tuple[str, int, int]] = {}
            for value in [str(original), *paths]:
                signature = self._signature(value)
                if signature is None:
                    return
                signatures[signature[0]] = signature
            self.root.mkdir(parents=True, exist_ok=True)
            target = self.root / name
            shutil.copy2(self.workspace / name, target)
            state = {"key": key, "object": file_signature(target), "dependencies": list(signatures.values())}
            target.with_suffix(".json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            self.dependencies.update(signatures)
            self.recorded += 1
        except (OSError, ValueError):
            # 缓存是可丢弃的加速数据，写入失败不改变实际编译结果。
            return
