"""只读检查用户单独下载的 MSVC 工具链，不启动编译器或修改环境。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from compiler.environment import ide_tools_root
from compiler.msvc_bundle import inspect_msvc_bundle, portable_msvc_environment


def check_environment(root: Path) -> tuple[bool, list[str]]:
    """验证完整文件布局及两个目标平台的环境解析，不代表真实编译已通过。"""
    bundle = inspect_msvc_bundle(root)
    messages = [f"工具链目录：{bundle['root']}"]
    if not bundle["ready"]:
        messages.append("检查失败，缺少或无效：" + "、".join(bundle["missing"]))
        messages.append("请完整解压到 IDE 的 tools/msvc，避免出现 tools/msvc/msvc。")
        return False, messages
    messages.append("MSVC 版本：" + bundle["manifest"].get("msvc_version", "未记录"))
    messages.append("Windows SDK 版本：" + bundle["manifest"].get("windows_sdk_version", "未记录"))
    ready = True
    for platform in ("Win32", "x64"):
        _, error = portable_msvc_environment(root, platform, {})
        if error:
            ready = False
        messages.append(f"{platform}：{error or '目录与环境解析通过'}")
    messages.append("此检查不执行 EXE；仍需核对下载来源、SHA-256、许可，并在 IDE 中实际编译/调试。")
    return ready, messages


def main() -> int:
    parser = argparse.ArgumentParser(description="只读检查 Win32/x64 MSVC、MFC、SDK 和 CDB 目录")
    parser.add_argument("--root", type=Path, default=ide_tools_root() / "msvc", help="工具链 msvc 目录")
    arguments = parser.parse_args()
    try:
        ready, messages = check_environment(arguments.root)
    except OSError as error:
        print(f"无法读取工具链目录：{error}", file=sys.stderr)
        return 1
    print("\n".join(messages))
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
