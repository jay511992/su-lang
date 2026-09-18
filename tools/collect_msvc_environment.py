"""把本机已安装的 MSVC、MFC、Windows SDK 和 CDB 收集到 IDE tools。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from compiler.environment import ide_tools_root
from compiler.msvc_bundle import collect_msvc_bundle


def main() -> int:
    parser = argparse.ArgumentParser(description="收集 IDE 私有的 MSVC/MFC 构建与调试环境")
    parser.add_argument("--destination", type=Path, default=ide_tools_root() / "msvc")
    arguments = parser.parse_args()
    try:
        collect_msvc_bundle(arguments.destination, progress=print)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"MSVC/MFC 环境收集失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
