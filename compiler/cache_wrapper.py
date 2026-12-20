"""跨项目编译缓存包装层：sccache 集成 + 优雅降级。

sccache 是 Mozilla 维护的 Rust 写的编译缓存，对 C/C++ 编译器透明：
``sccache clang++ -c foo.cpp -o foo.o`` 会自动把结果放到全局缓存，
下次任何项目用相同 flags 编译相同源码都能命中。

本模块只做三件事：
1. ``detect()`` 检查 sccache 是否可用（存在 + 返回版本号）
2. ``wrap_commands()`` 给编译命令套 sccache 前缀（链接/归档命令不动）
3. 在环境里注入 ``SCCACHE_DIR`` 和 ``SCCACHE_SLOPPINESS`` 等调优项

缓存目录默认 ``~/.cache/sccache``（跨项目共享）；构建指纹里不含 sccache，
因此 wrapper 是否开启不影响上层 ``ObjectBuildCache`` 的 key。
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path


def detect_sccache() -> Path | None:
    """返回可用的 sccache.exe 路径，找不到或不可执行返回 None。

    优先顺序：PATH 里的 sccache → 项目 .venv 里的 sccache → tools/ 目录下的 sccache。
    返回值做过 ``--version`` 验证，确保启动不报错。
    """
    candidates: list[Path] = []

    # 1. PATH 里找（用户 scoop / winget / 系统安装的）
    try:
        result = subprocess.run(
            ["where.exe", "sccache"], capture_output=True, text=True, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode == 0:
            candidates.extend(Path(line.strip()) for line in result.stdout.splitlines() if line.strip())
    except (FileNotFoundError, OSError):
        pass

    # 2. 项目 .venv 里找（pip 安装的）
    root = Path(__file__).resolve().parents[1]
    candidates.append(root / ".venv" / "Scripts" / "sccache.exe")
    candidates.append(root / ".venv" / "bin" / "sccache.exe")

    # 3. 项目 tools/ 目录（用户放进去的便携版）
    candidates.append(root / "tools" / "sccache" / "sccache.exe")
    candidates.append(root / "tools" / "sccache.exe")

    seen: set[str] = set()
    for candidate in candidates:
        try:
            if not candidate.is_file():
                continue
            key = str(candidate.resolve()).casefold()
            if key in seen:
                continue
            seen.add(key)
            result = subprocess.run(
                [str(candidate), "--version"], capture_output=True, text=True, check=False, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if result.returncode == 0:
                return candidate
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


def _is_compile_command(command: list[str]) -> bool:
    """判断一条命令是否可被 sccache 包装的编译命令。

    规则：
    - ``-c`` 是独立 C/C++ 编译器调用（clang++ -c foo.cpp -o foo.o）→ 包装
    - 但 windres 资源编译**不包装**——sccache 只支持 C/C++ 编译器（clang/gcc/msvc），
      它识别不了 windres 的输出格式，会报 "Compiler not supported: Missing output file"。
    - 链接命令（clang++ -static foo.o bar.o -o app.exe，无 -c）→ 不包装
    - llvm-ar 归档 → 不包装（sccache 不支持 ar）
    """
    if not command:
        return False
    exe = Path(command[0]).name.casefold()
    # 这些绝对不能包
    if exe.endswith(("llvm-ar.exe", "-windres.exe", "windres.exe")):
        return False
    # 有独立 "-c" 元素就是 C/C++ 编译
    return "-c" in command


def wrap_commands(commands: Iterable[list[str]], sccache: Path | None) -> list[list[str]]:
    """批量给编译命令套 sccache wrapper，不匹配的原样返回。

    Args:
        commands: 要执行的命令列表。
        sccache: sccache.exe 路径；为 None 时直接返回原列表的副本。

    Returns:
        新的命令列表（浅复制），编译命令前面插入 ``[sccache]``。
        链接/归档命令保持不变，确保链接阶段串行且不被 wrapper 介入。
    """
    if sccache is None:
        return [list(cmd) for cmd in commands]
    result: list[list[str]] = []
    for cmd in commands:
        if _is_compile_command(cmd):
            result.append([str(sccache), *cmd])
        else:
            result.append(list(cmd))
    return result


def sccache_environment(base: dict[str, str], *, cache_dir: Path | None = None) -> dict[str, str]:
    """为子进程注入 sccache 调优环境变量。

    Args:
        base: 已有的环境变量字典（不修改传入对象）。
        cache_dir: sccache 缓存目录；默认使用系统位置 ``~/.cache/sccache``。

    Returns:
        合并后的新环境字典，额外包含：
        - ``SCCACHE_DIR``: 缓存位置（跨项目共享）
        - ``SCCACHE_COMPILERCHECK=content``: 按编译器二进制内容哈希，避免版本字符串漂移
        - ``SCCACHE_SLOPPINESS=time_macros``: 忽略 __DATE__/__TIME__ 宏导致的伪不命中
    """
    env = dict(base)
    if cache_dir is not None:
        env["SCCACHE_DIR"] = str(cache_dir)
    env.setdefault("SCCACHE_COMPILERCHECK", "content")
    env.setdefault("SCCACHE_SLOPPINESS", "time_macros")
    return env


def format_stats() -> str:
    """返回 sccache 当前统计信息字符串（用于 IDE 状态显示 / 日志）。"""
    sccache = detect_sccache()
    if sccache is None:
        return "sccache 未安装"
    try:
        result = subprocess.run(
            [str(sccache), "--show-stats"], capture_output=True, text=True, check=False, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode != 0:
            return f"sccache {sccache.name}: stats 不可用"
        lines = [ln for ln in result.stdout.splitlines() if ln.strip()][:6]
        return f"sccache {sccache.name}: " + " | ".join(lines)
    except (OSError, subprocess.TimeoutExpired):
        return f"sccache {sccache.name}: 统计获取超时"
