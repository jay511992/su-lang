"""用 IDE 内置 LLVM-MinGW 构建随项目分发的易工程解包器。

上游源码固定在 ``third_party/e-packager``，只编译解包与窗体属性探测需要的文件，
入口是 ``tools/e_packager_unpack_entry.cpp``。产物写到 ``tools/vendor/e-packager``：

- ``e-packager.exe``：x64，负责 unpack 命令与调度；
- ``e-packager-x86.exe``：x86 工作进程，加载 32 位易语言支持库解析控件属性与事件名。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler.environment import tool_environment

SOURCE_ROOT = ROOT / "third_party" / "e-packager"
ENTRY = ROOT / "tools" / "e_packager_unpack_entry.cpp"
TOOLCHAIN_ROOT = ROOT / "tools" / "llvm"
BUILD_DIR = ROOT / "build" / "e-packager"
OUTPUT_DIR = ROOT / "tools" / "vendor" / "e-packager"

# 目标架构 → (平台名, 产物名)。上游主进程按架构启动工作进程，两者必须同名同目录。
TARGETS = (
    ("x64", "e-packager.exe"),
    ("Win32", "e-packager-x86.exe"),
)

# 解包链路所需的上游源文件；编译器、自更新、封包与编译检查不参与构建。
SOURCES = (
    "src/e2txt.cpp",
    "src/e2txt_restore.cpp",
    "src/EFolderCodec.cpp",
    "src/SourceTextCodec.cpp",
    "src/SourceIdentityCodec.cpp",
    "src/SourceCallBindingCodec.cpp",
    "src/SourceExpressionParser.cpp",
    "src/SourcePreflightValidator.cpp",
    "src/SourceSemanticValidator.cpp",
    "src/FormControlPropertyCodec.cpp",
    "src/FormControlPropertyBridge.cpp",
    "src/SimpleXmlDocument.cpp",
    "src/LongTextConstantCodec.cpp",
    "src/ConstantResourceOrder.cpp",
    "src/PathHelper.cpp",
    "src/RuntimeLogger.cpp",
    "src/ELanguageEnvironment.cpp",
    "src/SupportLibraryPublicInfo.cpp",
    "src/SupportLibraryRuntime.cpp",
    "src/ComWrapperLibrary.cpp",
    "src/WorkerMessagePipe.cpp",
    "src/ProjectSystemInfo.cpp",
    "src/BundlePathUtils.cpp",
    "src/WorkspaceProjectSupport.cpp",
    "src/DependencyDownloader.cpp",
)

COMPILE_FLAGS = ("-std=c++20", "-fms-extensions", "-O2", "-DNDEBUG", "-D_CONSOLE")
LINK_LIBRARIES = (
    "kernel32",
    "user32",
    "gdi32",
    "ole32",
    "oleaut32",
    "uuid",
    "advapi32",
    "shell32",
    "shlwapi",
    "version",
    "winhttp",
    "bcrypt",
    "comctl32",
    "ws2_32",
    "crypt32",
)


class BuildError(RuntimeError):
    """构建失败时携带命令输出。"""


def _source_files() -> list[Path]:
    missing = [name for name in SOURCES if not (SOURCE_ROOT / name).is_file()]
    if missing:
        raise BuildError("上游源码缺失：" + "、".join(missing))
    if not ENTRY.is_file():
        raise BuildError(f"缺少解包入口：{ENTRY}")
    return [SOURCE_ROOT / name for name in SOURCES] + [ENTRY]


def _is_up_to_date(sources: list[Path]) -> bool:
    for _, name in TARGETS:
        output = OUTPUT_DIR / name
        if not output.is_file():
            return False
        built = output.stat().st_mtime
        if any(path.stat().st_mtime > built for path in sources):
            return False
    return True


def _run(command: list[str], environment: dict[str, str]) -> None:
    started = time.monotonic()
    completed = subprocess.run(
        command,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        check=False,
    )
    if completed.returncode:
        detail = (completed.stdout or "").strip() + "\n" + (completed.stderr or "").strip()
        raise BuildError(f"命令失败（{completed.returncode}）：\n{detail.strip()}")
    print(f"  ok {time.monotonic() - started:.1f}s")


def _clean_build_dir() -> None:
    if not BUILD_DIR.exists():
        return
    for path in sorted(BUILD_DIR.rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()


def _compile_target(
    platform: str,
    output_name: str,
    sources: list[Path],
    include_flags: list[str],
    output_dir: Path,
) -> Path:
    environment = tool_environment(ROOT, dict(os.environ))
    triple = "x86_64" if platform == "x64" else "i686"
    compiler = TOOLCHAIN_ROOT / "bin" / f"{triple}-w64-mingw32-clang++.exe"
    if not compiler.is_file():
        raise BuildError(f"缺少 LLVM 编译器：{compiler}")

    tag = "x64" if platform == "x64" else "x86"
    object_dir = BUILD_DIR / f"obj-{tag}"
    object_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / output_name
    print(f"编译 {tag}（{len(sources)} 个源文件）…")
    objects = []
    for index, source in enumerate(sources):
        obj = object_dir / f"{index}.o"
        _run([str(compiler), *COMPILE_FLAGS, *include_flags, "-c", str(source), "-o", str(obj)], environment)
        objects.append(str(obj))
    print(f"链接 {tag}…")
    _run([str(compiler), "-static", "-municode", *objects, *("-l" + name for name in LINK_LIBRARIES),
          "-o", str(output)], environment)
    print(f"完成：{output}（{output.stat().st_size / 1024 / 1024:.2f} MiB）")
    return output


def build(*, force: bool = False, clean: bool = False) -> list[Path]:
    """编译并链接 x64 主程序与 x86 属性工作进程，返回产物路径。"""
    sources = _source_files()
    if clean:
        _clean_build_dir()
    if not force and _is_up_to_date(sources):
        print("已是最新：" + "、".join(str(OUTPUT_DIR / name) for _, name in TARGETS))
        return [OUTPUT_DIR / name for _, name in TARGETS]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    include_flags = [
        f"-I{SOURCE_ROOT / 'src'}",
        f"-I{SOURCE_ROOT / 'elib'}",
        f"-I{SOURCE_ROOT / 'thirdparty'}",
    ]
    # 两种架构均构建成功才发布，避免失败后留下跨工具链混用的半套产物。
    with tempfile.TemporaryDirectory(prefix=".sulang-packager-", dir=OUTPUT_DIR) as staging:
        staged = [
            _compile_target(platform, name, sources, include_flags, Path(staging))
            for platform, name in TARGETS
        ]
        outputs = []
        for source in staged:
            destination = OUTPUT_DIR / source.name
            source.replace(destination)
            outputs.append(destination)
        return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 SuLang 内置易工程解包器")
    parser.add_argument("--force", action="store_true", help="忽略时间戳强制重建")
    parser.add_argument("--clean", action="store_true", help="先清理中间产物")
    arguments = parser.parse_args(argv)
    try:
        build(force=arguments.force, clean=arguments.clean)
    except BuildError as error:
        print(f"构建失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
