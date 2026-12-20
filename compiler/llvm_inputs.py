"""独立 LLVM 构建输入签名，供增量构建核对工具与源码变化。"""

import hashlib
from pathlib import Path

from compiler.environment import resolve_executable


def tool_environment_signature(environment: dict[str, str]) -> dict[str, object]:
    signatures: dict[str, object] = {}
    for name in ("clang++.exe", "ld.lld.exe", "llvm-ar.exe", "llvm-windres.exe"):
        resolved = resolve_executable(name, Path.cwd(), environment)
        if resolved:
            stat = Path(resolved).stat()
            signatures[name] = (resolved, stat.st_size, stat.st_mtime_ns)
    return signatures


def tree_signature(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() in {".cpp", ".c", ".h", ".hpp"}:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()
