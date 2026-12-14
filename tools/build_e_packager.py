"""用 IDE 内置 MSVC 构建随项目分发的易工程解包器。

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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler.msvc_bundle import inspect_msvc_bundle, portable_msvc_environment

SOURCE_ROOT = ROOT / "third_party" / "e-packager"
ENTRY = ROOT / "tools" / "e_packager_unpack_entry.cpp"
TOOLCHAIN_ROOT = ROOT / "tools" / "msvc"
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

COMPILE_FLAGS = (
    "/nologo",
    "/c",
    "/std:c++20",
    "/EHsc",
    "/MT",
    "/O2",
    "/DNDEBUG",
    "/D_CONSOLE",
    "/source-charset:utf-8",
    "/execution-charset:.936",
    "/W3",
    "/MP",
)
LINK_LIBRARIES = (
    "kernel32.lib",
    "user32.lib",
    "gdi32.lib",
    "ole32.lib",
    "oleaut32.lib",
    "uuid.lib",
    "advapi32.lib",
    "shell32.lib",
    "shlwapi.lib",
    "version.lib",
    "winhttp.lib",
    "bcrypt.lib",
    "comctl32.lib",
    "ws2_32.lib",
    "crypt32.lib",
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
    bundle: dict,
    include_flags: list[str],
) -> Path:
    environment, issue = portable_msvc_environment(TOOLCHAIN_ROOT, platform, dict(os.environ))
    if issue:
        raise BuildError(issue)
    compiler_key = "compiler" if platform == "x64" else "compiler_x86"
    linker_key = "linker" if platform == "x64" else "linker_x86"
    compiler = bundle["paths"][compiler_key]
    linker = bundle["paths"][linker_key]

    tag = "x64" if platform == "x64" else "x86"
    object_dir = BUILD_DIR / f"obj-{tag}"
    object_dir.mkdir(parents=True, exist_ok=True)
    output = OUTPUT_DIR / output_name
    print(f"编译 {tag}（{len(sources)} 个源文件）…")
    _run(
        [
            str(compiler),
            *COMPILE_FLAGS,
            *include_flags,
            f"/Fo{object_dir}{os.sep}",
            *[str(path) for path in sources],
        ],
        environment,
    )
    print(f"链接 {tag}…")
    _run(
        [
            str(linker),
            "/nologo",
            "/SUBSYSTEM:CONSOLE",
            "/OPT:REF",
            "/OPT:ICF",
            f"/OUT:{output}",
            *[str(path) for path in sorted(object_dir.glob("*.obj"))],
            *LINK_LIBRARIES,
        ],
        environment,
    )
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

    bundle = inspect_msvc_bundle(TOOLCHAIN_ROOT)
    if not bundle["ready"]:
        raise BuildError(
            "IDE 内置 MSVC/Windows SDK 不完整，缺少：" + "、".join(bundle["missing"])
        )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    include_flags = [
        f"/I{SOURCE_ROOT / 'src'}",
        f"/I{SOURCE_ROOT / 'elib'}",
        f"/I{SOURCE_ROOT / 'thirdparty'}",
    ]
    outputs = []
    for platform, name in TARGETS:
        outputs.append(_compile_target(platform, name, sources, bundle, include_flags))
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
