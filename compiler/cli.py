"""无界面项目编译入口，安装后使用 suc 或 python -m compiler.cli。"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from compiler.build_manager import BuildManager, BuildResult
from model import project_metadata
from project_formats import is_project_path
from services.build_service import BuildService
from services.project_service import ProjectService


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="suc", description="编译 SuLang 项目，不启动 IDE。", allow_abbrev=False)
    parser.add_argument("project", type=Path, help=".suproj 项目文件")
    mode = parser.add_mutually_exclusive_group()
    for flag, name in (("--debug", "Debug"), ("--release", "Release")):
        mode.add_argument(flag, dest="mode", action="store_const", const=name, help=f"使用 {name} 配置")
    arch = parser.add_mutually_exclusive_group()
    arch.add_argument("--x64", dest="platform", action="store_const", const="x64", help="生成 64 位程序")
    arch.add_argument("--x86", "--win32", dest="platform", action="store_const", const="Win32", help="生成 32 位程序")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("-o", "--output", type=Path, help="导出主产物到指定文件")
    output.add_argument("--output-dir", type=Path, help="导出到指定目录，保留产物名称")
    parser.add_argument("--rebuild", action="store_true", help="强制重新编译")
    return parser


def _export(result: BuildResult, source: Path, destination: Path) -> None:
    """保留运行库相对路径，使用构建层的整组发布和回滚机制。"""
    files = []
    for item in result.published_files or (source,):
        relative = item.relative_to(source.parent)
        if item == source:
            target = destination
        elif item in (source.with_suffix(".pdb"), source.with_suffix(".lib")):
            target = destination.with_suffix(item.suffix)
        else:
            target = destination.parent / relative
        if not target.resolve().is_relative_to(destination.parent) or target.is_dir():
            raise ValueError(f"导出目标无效：{target}")
        if item != target:
            if target in result.published_files:
                raise ValueError(f"导出目标与构建依赖冲突：{target}")
            files.append((item, target))
    BuildManager.publish_build_outputs(files)


def main(argv: list[str] | None = None) -> int:
    # 管道和日志统一使用 UTF-8，交互终端保留原生控制台编码。
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = _parser()
    args = parser.parse_args(argv)
    if not is_project_path(args.project):
        parser.error("请输入 .suproj 项目文件")
    try:
        path = args.project.expanduser().resolve()
        document = ProjectService().open(path)
        if document.load_diagnostics:
            raise ValueError("\n".join(document.load_diagnostics))
        program = document.program
        config = project_metadata.build_configuration(program.metadata)
        config = replace(config, name=args.mode or config.name, platform=args.platform or config.platform)
        kind = project_metadata.target_kind(program.metadata)
        if args.output:
            suffix = {"static": ".lib", "shared": ".dll", "module": ".dll"}.get(kind, ".exe")
            if args.output.suffix.casefold() != suffix or args.output.expanduser().is_dir():
                parser.error(f"该项目的 -o 参数应为 {suffix} 文件，指定目录请使用 --output-dir")
            if kind in {"shared", "module"}:
                parser.error("DLL 导入库引用固定文件名，请使用 --output-dir 导出")
        print(f"[编译] {path} · {config.name} · {config.platform}", flush=True)
        result = BuildService().build(program, path.parent, config, operation="rebuild" if args.rebuild else "build")
        if not result.success or result.output_path is None:
            raise ValueError(result.output or "编译失败，未生成目标文件")
        if result.output:
            print(result.output)
        source = result.output_path
        target = source
        if args.output:
            file = args.output.expanduser()
            target = file.parent.resolve() / file.name
        elif args.output_dir:
            target = args.output_dir.expanduser().resolve() / source.name
        if target != source:
            _export(result, source, target)
        print(f"[成功] {target}")
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"[失败] {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
