"""使用随 IDE 分发的 LLVM 工具链生成内置原生设计宿主。"""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compiler.win32_generator import MANIFEST, native_program
from model.project_templates import create_project


def build():
    tools = ROOT / "tools"
    prefix = tools / "llvm/bin/x86_64-w64-mingw32"
    program = native_program(create_project("window_win32"))
    with TemporaryDirectory(dir=tools) as directory:
        work = Path(directory)
        (work / "host.xml").write_text(MANIFEST, encoding="utf-8")
        (work / "host.rc").write_text('1 24 "host.xml"\n', encoding="ascii")
        subprocess.run([f"{prefix}-windres.exe", "-i", "host.rc", "-o", "host.o"], cwd=work, check=True)
        output = work / "SuWin32Designer-v3.exe"
        command = [f"{prefix}-clang++.exe", "-std=c++20", "-static", "-O2", "-DNOMINMAX",
                   "-DUNICODE", "-D_UNICODE", str(ROOT / "compiler/win32_designer.cpp"), "host.o"]
        for ref in program.module_references:
            command.extend(f"-I{path}" for path in ref.include_dirs)
            command.extend(ref.sources)
        command.extend(f"-l{name}" for ref in program.module_references for name in ref.libraries)
        subprocess.run([*command, "-o", str(output)], cwd=work, check=True)
        output.replace(tools / output.name)


if __name__ == "__main__":
    build()
