"""用独立 LLVM-MinGW 编译 DUI 设计宿主。"""

import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler.designer_scene import HOST_NAME
from compiler.environment import ide_tools_root
from compiler.llvm_mingw import build_commands, is_llvm_mingw
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "tools" / HOST_NAME


def build(compiler: Path | None = None, output: Path | None = None) -> None:
    cl = compiler.resolve() if compiler else ide_tools_root() / "llvm/bin/x86_64-w64-mingw32-clang++.exe"
    env = dict(os.environ)
    destination = output.resolve() if output else HOST
    if is_llvm_mingw(str(cl)):
        with TemporaryDirectory(dir=HOST.parent) as temporary:
            work = Path(temporary)
            program = create_project("window", "设计宿主")
            commands = build_commands(program, ROOT, BuildConfiguration(), str(cl), work,
                                      [ROOT / "compiler/dui_designer.cpp"], Path(HOST.name), [], ([], [], [], []))
            # 宿主协议入口是 main，而不是用户窗口项目的 wWinMain。
            commands[-1] = [item for item in commands[-1] if item not in {"-mwindows", "-municode"}]
            for command in commands:
                result = subprocess.run(command, cwd=work, env=env, capture_output=True, check=False)
                if result.returncode:
                    raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            (work / HOST.name).replace(destination)
        return
    raise ValueError("设计器仅支持独立 LLVM-MinGW 编译器")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="使用独立 LLVM-MinGW 构建设计器")
    parser.add_argument("--compiler", type=Path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    build(arguments.compiler, arguments.output)
