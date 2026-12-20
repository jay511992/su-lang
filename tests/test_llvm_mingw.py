"""LLVM-MinGW 独立构建定向验证。"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.llvm_mingw import build_commands, is_llvm_mingw
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.compatibility import detect_toolchain
from modules.manifest import ModuleManifest


def test_llvm_mingw_abi_is_separate():
    compiler = "x86_64-w64-mingw32-clang++.exe"
    assert is_llvm_mingw(compiler)
    assert detect_toolchain(compiler, uses_dui=True) == "llvm-mingw"
    assert not is_llvm_mingw("clang-cl.exe")


def test_independent_commands(tmp_path):
    commands = build_commands(create_project("console", "验证"), tmp_path, BuildConfiguration(),
                              "x86_64-w64-mingw32-clang++.exe", tmp_path, [Path("main.cpp")],
                              Path("test.exe"), [], ([], [], [], []))
    assert "-static" in commands[-1]
    assert not any("/MT" in command or "/link" in command for command in commands)


@pytest.mark.skipif(not os.environ.get("SULANG_TEST_LLVM_MINGW"), reason="需要独立 LLVM-MinGW")
@pytest.mark.parametrize("arch,platform", [("x86_64", "x64"), ("i686", "Win32")])
@pytest.mark.parametrize("template", ["console", "static_library", "dynamic_library", "window"])
def test_real_build(tmp_path, arch, platform, template):
    compiler = Path(os.environ["SULANG_TEST_LLVM_MINGW"]) / "bin" / f"{arch}-w64-mingw32-clang++.exe"
    config = BuildConfiguration(compiler=str(compiler.resolve()), platform=platform, auto_toolchain=False)
    program = create_project(template, "独立LLVM验证")
    result = BuildManager().build(program, tmp_path, config)
    assert result.success, "\n".join(line for line in result.output.splitlines() if "error:" in line or "undefined symbol" in line)
    if template == "console":
        assert subprocess.run([result.output_path], capture_output=True, timeout=15, check=False).returncode == 0


@pytest.mark.skipif(not os.environ.get("SULANG_TEST_LLVM_MINGW"), reason="需要独立 LLVM-MinGW")
@pytest.mark.parametrize("arch,platform", [("x86_64", "x64"), ("i686", "Win32")])
def test_library_abi_and_debugger(tmp_path, arch, platform):
    from debug.session import MiDebuggerSession

    root = Path(__file__).resolve().parents[1]
    tools = Path(os.environ["SULANG_TEST_LLVM_MINGW"])
    compiler = tools / "bin" / f"{arch}-w64-mingw32-clang++.exe"
    source = tmp_path / "probe.cpp"
    source.write_text('''#include "text.h"
#include "ext_support_1_text.h"
#include "testlib.h"
#include "ext_support_1_class_internal.h"
extern "C" __attribute__((noinline)) int probe_sum(int a,int b) { int sum=a+b; return sum; }
int main() {
 int value=7, copy=0;
 if(!ext_support_1::ReadPointerValue(reinterpret_cast<intptr_t>(&value), &copy)||copy!=7) return 4;
 if(ext_support_1::ReadPointerValue(1, &copy)) return 5;
 return probe_sum(2,3)==5 && SuTestAdd(2,3)==5 && CoreTextLength("中文abc")==5
 && ExtSupport1TextLengthEx("中文abc")==5 ? 0 : 1;
}
''', encoding="utf-8")
    command = [str(compiler), "-std=c++20", "-g", "-O0", "-static", "-DNOMINMAX", str(source)]
    libraries = []
    for name in ("testlib", "core_support", "ext_support_1"):
        base = root / "lib" / name
        manifest = ModuleManifest.load(base / (name + ".sulib"))
        command += ["-I" + str(base / "include"), str(base / "lib/llvm-mingw" / platform / ("lib" + name + ".a"))]
        libraries += ["-l" + item for item in manifest.libraries if item != name]
    executable = tmp_path / "probe.exe"
    completed = subprocess.run([*command, *dict.fromkeys(libraries), "-o", str(executable)], capture_output=True, check=False)
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")
    assert subprocess.run([executable], capture_output=True, timeout=15, check=False).returncode == 0
    imports = subprocess.run([str(tools / "bin/llvm-readobj.exe"), "--coff-imports", executable], capture_output=True, check=True).stdout.lower()
    assert b"vcruntime" not in imports and b"msvcp" not in imports
    debugger = tools / ("debuggers/x86/lldb-mi.exe" if platform == "Win32" else "bin/lldb-mi.exe")
    session = MiDebuggerSession(str(debugger))
    try:
        session.start(executable, [], tmp_path, dict(os.environ), [(str(source), 10)])
        assert session.process is not None
        deadline = time.monotonic() + 10
        stopped = False
        while time.monotonic() < deadline:
            if any(event.kind == "stopped" for event in session.poll_events()):
                frames = session.list_frames()
                if any(frame.get("func") == "main" for frame in frames):
                    stopped = True
                    break
                # WOW64 加载器可能先报告系统断点，不能误当作源码断点通过。
                session.continue_execution()
            time.sleep(0.02)
        assert stopped, "LLDB 未命中源码断点"
        assert session.evaluate("value") == "7", (session.list_frames(), session.list_variables())
    finally:
        session.close()
